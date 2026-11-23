# -*- coding: utf-8 -*-
"""Database-backed generation queue.

The ``generation_tasks`` table is both the task store and the queue. No Redis
or broker is involved: workers claim rows atomically, hold a per-type
``execution_slot`` (unique index) and renew a lease while running.

All timestamps use ``timeutil.now_str()`` so string comparison matches time
order on both MySQL and SQLite.
"""
import hashlib
import json
import os
from datetime import timedelta

from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from .. import config
from ..models import AppSetting, GenerationTask, Word
from ..timeutil import now, now_str
from . import audio, llm_settings
from .examples import PROMPT_VERSION as EXAMPLES_VERSION
from .roots import PROMPT_VERSION as ROOTS_VERSION
from .word_merge import norm_key

PENDING = "pending"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
SKIPPED = "skipped"
CANCELLED = "cancelled"
TERMINAL = (SUCCEEDED, FAILED, SKIPPED, CANCELLED)

TYPE_INFO = {
    "roots": {"version": ROOTS_VERSION, "timeout": None, "label": "词根"},
    "examples": {"version": EXAMPLES_VERSION, "timeout": None, "label": "例句"},
    "audio": {"version": "audio-v1", "timeout": None, "label": "读音"},
}

# 读音批量任务全局单活：所有 audio 父任务共用同一个 active_key，
# 由唯一索引保证同一时间最多只有一个未完成的读音批次。
AUDIO_ACTIVE_KEY = "batch|audio|single"

MAX_ATTEMPTS = 2
BACKOFF_SECONDS = (5, 30)
# Only infrastructure failures trip the per-type circuit. A single word with a
# malformed answer must not pause every other generation task for two minutes.
CIRCUIT_CODES = {"timeout", "unreachable", "model_unavailable", "http_error"}
# Format-only failures are cheap to retry; do not make the user wait 5 seconds.
FORMAT_CODES = {"invalid_json", "invalid_schema", "truncated", "empty_result"}


def _stamp(dt) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _shift(seconds: int) -> str:
    return _stamp(now() + timedelta(seconds=seconds))


def _loads(value, default=None):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False) if value is not None else ""


def task_timeout(task_type: str) -> int:
    if task_type == "roots":
        return config.GENERATION_ROOTS_TIMEOUT
    if task_type == "audio":
        return config.GENERATION_AUDIO_TIMEOUT
    return config.GENERATION_EXAMPLES_TIMEOUT


def type_concurrency(task_type: str) -> int:
    if task_type == "roots":
        count = config.GENERATION_TYPE_CONCURRENCY_ROOTS
    elif task_type == "examples":
        count = config.GENERATION_TYPE_CONCURRENCY_EXAMPLES
    elif task_type == "audio":
        count = config.GENERATION_TYPE_CONCURRENCY_AUDIO
    else:
        count = 1
    if not config.GENERATION_ALLOW_MULTI:
        count = 1
    return max(1, count)


def prompt_version(task_type: str) -> str:
    return (TYPE_INFO.get(task_type) or {}).get("version", "v1")


# ---------------------------------------------------------------- idempotency


def _cache_key(task_type: str, provider: str, subject: str) -> str:
    return f"{task_type}|{prompt_version(task_type)}|{provider}|{subject}"


def _batch_cache_key(task_type: str, provider: str, scope: str, payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    return f"batch|{task_type}|{prompt_version(task_type)}|{provider}|{scope}|{digest}"


def _subject(word: str | None, word_id: int | None) -> tuple[str, str, int | None]:
    if word_id:
        return "word", f"word:{word_id}", word_id
    return "text", f"text:{norm_key(word or '')}", None


def _word_has_content(word: Word | None, task_type: str) -> bool:
    if not word:
        return False
    if task_type == "audio":
        return audio.has_audio_fast(word.word)
    if task_type == "roots":
        data = _loads(word.roots_data, {}) or {}
        return bool((data or {}).get("parts")) or (data or {}).get("decomposable") is False
    return bool((word.example_en or "").strip())


def _word_result(word: Word, task_type: str) -> dict:
    if task_type == "audio":
        path = audio.audio_path(word.word)
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        return {"word": word.word, "audio": os.path.basename(path), "bytes": size}
    if task_type == "roots":
        return _loads(word.roots_data, {}) or {}
    return {
        "en": word.example_en or "",
        "zh": word.example_zh or "",
        "source": "word",
    }


def _active_task(db: Session, cache_key: str) -> GenerationTask | None:
    return (
        db.query(GenerationTask)
        .filter(
            GenerationTask.cache_key == cache_key,
            GenerationTask.status.in_((PENDING, RUNNING)),
        )
        .order_by(GenerationTask.id)
        .first()
    )


def _active_audio_batch(db: Session) -> GenerationTask | None:
    """读音批次全局单活：任意未完成的 audio 父任务。"""
    return (
        db.query(GenerationTask)
        .filter(
            GenerationTask.task_type == "audio",
            GenerationTask.subject_type == "batch",
            GenerationTask.status.in_((PENDING, RUNNING)),
        )
        .order_by(GenerationTask.id)
        .first()
    )


def _latest_succeeded(db: Session, cache_key: str) -> GenerationTask | None:
    return (
        db.query(GenerationTask)
        .filter(
            GenerationTask.cache_key == cache_key,
            GenerationTask.status == SUCCEEDED,
        )
        .order_by(GenerationTask.id.desc())
        .first()
    )


# ---------------------------------------------------------------- enqueue


def enqueue_single(
    db: Session,
    *,
    task_type: str,
    word: str | None = None,
    word_id: int | None = None,
    provider: str = "auto",
    force: bool = False,
    created_by: int = 0,
    parent_id: int | None = None,
    priority: int = 100,
) -> dict:
    """Create (or reuse) one task for a word.

    Returns ``{"task": GenerationTask|None, "reused": bool, "instant": bool,
    "result": dict|None}``. ``instant`` means the answer is already known and
    no polling is needed.
    """
    word_row = db.get(Word, word_id) if word_id else None
    if word_id and (not word_row or word_row.deleted_at):
        raise ValueError("word_missing")
    text = (word or (word_row.word if word_row else "") or "").strip()
    if not text:
        raise ValueError("invalid_payload")

    subject_type, subject_key, subject_id = _subject(text, word_id)
    cache_key = _cache_key(task_type, provider, subject_key)

    active = _active_task(db, cache_key)
    if active:
        return {"task": active, "reused": True, "instant": False, "result": None}

    if not force:
        if word_row and _word_has_content(word_row, task_type):
            return {
                "task": None,
                "reused": True,
                "instant": True,
                "result": _word_result(word_row, task_type),
            }
        done = _latest_succeeded(db, cache_key)
        if done:
            result = _loads(done.result_json, None)
            if result:
                return {
                    "task": None,
                    "reused": True,
                    "instant": True,
                    "result": result,
                }

    timestamp = now_str()
    task = GenerationTask(
        task_type=task_type,
        status=PENDING,
        parent_id=parent_id,
        priority=priority,
        subject_type=subject_type,
        subject_id=subject_id,
        subject_key=subject_key,
        cache_key=cache_key,
        active_key=cache_key,
        provider=provider,
        prompt_version=prompt_version(task_type),
        input_json=_dumps({"word": text, "word_id": word_id, "force": bool(force)}),
        progress_total=0,
        progress_done=0,
        attempts=0,
        max_attempts=MAX_ATTEMPTS,
        next_run_at=timestamp,
        created_by=created_by,
        created_at=timestamp,
        updated_at=timestamp,
    )
    db.add(task)
    try:
        db.commit()
    except IntegrityError:
        # Another request inserted the same active key; reuse that row.
        db.rollback()
        active = _active_task(db, cache_key)
        if active:
            return {"task": active, "reused": True, "instant": False, "result": None}
        raise
    db.refresh(task)
    return {"task": task, "reused": False, "instant": False, "result": None}


def _resolve_missing_audio(db: Session, payload: dict, limit: int) -> list[Word]:
    """按筛选范围收集缺少读音音频的单词，分页扫描避免整表加载。"""
    from .. import crud

    index = audio.audio_index()
    ids = payload.get("ids") or []
    if ids:
        words = crud.words_by_ids(db, ids, limit * 3)
        return [w for w in words if not audio.has_audio_fast(w.word, index)][:limit]

    search = payload.get("search") or None
    sources = payload.get("sources") or None
    letter = payload.get("letter") or None
    picked: list[Word] = []
    after_id = 0
    while len(picked) < limit:
        page = crud.words_by_filters(db, search, sources, letter, after_id, 1000)
        if not page:
            break
        after_id = page[-1].id
        for word in page:
            if audio.has_audio_fast(word.word, index):
                continue
            picked.append(word)
            if len(picked) >= limit:
                break
    return picked


def _resolve_batch_words(
    db: Session, task_type: str, scope: str, payload: dict, limit: int
) -> tuple[list[Word], int]:
    from .. import crud

    if task_type == "audio":
        # 读音批次只处理缺读音的词；scope=all 与 missing 的区别由外层过滤条件决定。
        return _resolve_missing_audio(db, payload, limit), 0

    ids = payload.get("ids") or []
    search = payload.get("search") or None
    sources = payload.get("sources") or None
    letter = payload.get("letter") or None

    if ids:
        return crud.words_by_ids(db, ids, limit), 0
    if scope == "all":
        words = crud.words_by_filters(db, search, sources, letter, 0, limit * 3)
        return words, 0
    if task_type == "roots":
        return crud.words_missing_roots(db, search, sources, letter, 0, limit), 0
    return crud.words_missing_examples(db, None, search, sources, letter, limit), 0


def enqueue_batch(
    db: Session,
    *,
    task_type: str,
    scope: str,
    ids: list[int] | None = None,
    search: str = "",
    sources: list[str] | None = None,
    letter: str = "",
    limit: int = 200,
    provider: str = "auto",
    force: bool = False,
    created_by: int = 0,
) -> dict:
    """Expand a batch into a parent task plus one child per word."""
    limit = max(1, min(int(limit or 1), config.GENERATION_BATCH_LIMIT))
    scope = scope if scope in ("ids", "filters", "missing", "all") else "missing"
    if ids:
        scope = "ids"

    is_audio = task_type == "audio"
    if is_audio:
        # 全局单活优先：已有读音批次在排队/执行时直接复用，不再新建。
        active = _active_audio_batch(db)
        if active:
            return {"task": active, "reused": True}
        # 读音只补缺失项，不接受覆盖式重生成。
        force = False

    open_batches = (
        db.query(func.count(GenerationTask.id))
        .filter(
            GenerationTask.subject_type == "batch",
            GenerationTask.created_by == created_by,
            GenerationTask.status.in_((PENDING, RUNNING)),
        )
        .scalar()
        or 0
    )
    if open_batches >= config.GENERATION_MAX_BATCHES_PER_ADMIN:
        raise ValueError("too_many_batches")

    payload = {
        "ids": sorted(ids or []),
        "search": search or "",
        "sources": sorted(sources or []),
        "letter": letter or "",
        "limit": limit,
        "force": bool(force),
    }
    cache_key = _batch_cache_key(task_type, provider, scope, payload)
    if not is_audio:
        active = _active_task(db, cache_key)
        if active:
            return {"task": active, "reused": True}

    words, skipped_existing = _resolve_batch_words(db, task_type, scope, payload, limit)
    if not force:
        kept = []
        for word in words:
            if _word_has_content(word, task_type):
                skipped_existing += 1
            else:
                kept.append(word)
        words = kept
    words = words[:limit]

    timestamp = now_str()
    parent = GenerationTask(
        task_type=task_type,
        status=PENDING,
        parent_id=None,
        priority=100,
        subject_type="batch",
        subject_id=None,
        subject_key=scope,
        cache_key=cache_key,
        active_key=AUDIO_ACTIVE_KEY if is_audio else cache_key,
        provider=provider,
        prompt_version=prompt_version(task_type),
        input_json=_dumps(payload),
        result_json=_dumps(
            {"total": 0, "succeeded": 0, "failed": 0, "skipped_existing": skipped_existing}
        ),
        progress_total=0,
        progress_done=0,
        attempts=0,
        max_attempts=MAX_ATTEMPTS,
        next_run_at=timestamp,
        created_by=created_by,
        created_at=timestamp,
        updated_at=timestamp,
    )
    db.add(parent)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        active = _active_audio_batch(db) if is_audio else _active_task(db, cache_key)
        if active:
            return {"task": active, "reused": True}
        raise

    created = 0
    for word in words:
        _, subject_key, subject_id = _subject(word.word, word.id)
        child_key = _cache_key(task_type, provider, subject_key)
        existing = _active_task(db, child_key)
        if existing:
            continue
        db.add(
            GenerationTask(
                task_type=task_type,
                status=PENDING,
                parent_id=parent.id,
                priority=50,
                subject_type="word",
                subject_id=subject_id,
                subject_key=subject_key,
                cache_key=child_key,
                active_key=child_key,
                provider=provider,
                prompt_version=prompt_version(task_type),
                input_json=_dumps({"word": word.word, "word_id": word.id}),
                progress_total=0,
                progress_done=0,
                attempts=0,
                max_attempts=MAX_ATTEMPTS,
                next_run_at=timestamp,
                created_by=created_by,
                created_at=timestamp,
                updated_at=timestamp,
            )
        )
        created += 1

    parent.progress_total = created
    if created == 0:
        parent.status = SKIPPED
        parent.active_key = None
        parent.finished_at = timestamp
        parent.result_json = _dumps(
            {
                "total": 0,
                "succeeded": 0,
                "failed": 0,
                "skipped_existing": skipped_existing,
                "no_work": True,
            }
        )
    db.commit()
    db.refresh(parent)
    return {"task": parent, "reused": False}


# ---------------------------------------------------------------- circuit


def _circuit_key(task_type: str) -> str:
    return f"generation.circuit.{task_type}"


def _circuit_state(db: Session, task_type: str) -> dict:
    row = db.get(AppSetting, _circuit_key(task_type))
    if not row:
        return {"failures": 0, "until": ""}
    data = _loads(row.setting_value, {}) or {}
    return {"failures": int(data.get("failures") or 0), "until": str(data.get("until") or "")}


def _circuit_open(db: Session, task_type: str) -> bool:
    return bool(_circuit_state(db, task_type)["until"] > now_str())


def _circuit_fail(db: Session, task_type: str) -> None:
    state = _circuit_state(db, task_type)
    failures = state["failures"] + 1
    until = state["until"]
    if failures >= config.GENERATION_CIRCUIT_FAILURES:
        failures = 0
        until = _shift(config.GENERATION_CIRCUIT_COOLDOWN)
    row = db.get(AppSetting, _circuit_key(task_type))
    value = _dumps({"failures": failures, "until": until})
    stamp = now_str()
    if row:
        row.setting_value = value
        row.updated_at = stamp
    else:
        db.add(
            AppSetting(
                setting_key=_circuit_key(task_type),
                setting_value=value,
                updated_by=0,
                updated_at=stamp,
            )
        )


def _circuit_success(db: Session, task_type: str) -> None:
    row = db.get(AppSetting, _circuit_key(task_type))
    if not row:
        return
    row.setting_value = _dumps({"failures": 0, "until": ""})
    row.updated_at = now_str()


# ---------------------------------------------------------------- claim


def _free_slot(db: Session, task_type: str) -> str | None:
    used = {
        row[0]
        for row in db.query(GenerationTask.execution_slot)
        .filter(
            GenerationTask.task_type == task_type,
            GenerationTask.status == RUNNING,
            GenerationTask.execution_slot.isnot(None),
        )
        .all()
    }
    for index in range(1, type_concurrency(task_type) + 1):
        slot = f"{task_type}#{index}"
        if slot not in used:
            return slot
    return None


def _pick_candidate(candidates: list[GenerationTask], last_parent_id: int | None):
    if not candidates:
        return None
    first = candidates[0]
    if first.priority <= 50 and last_parent_id:
        for row in candidates:
            if row.priority == first.priority and row.parent_id != last_parent_id:
                return row
    return first


def claim_one(
    db: Session, task_type: str, worker_id: str, last_parent_id: int | None = None
) -> dict | None:
    """Atomically move one pending task to running for this worker."""
    if _circuit_open(db, task_type):
        return None
    slot = _free_slot(db, task_type)
    if not slot:
        return None

    current = now_str()
    base = db.query(GenerationTask).filter(
        GenerationTask.task_type == task_type,
        GenerationTask.status == PENDING,
        or_(
            GenerationTask.subject_type != "batch",
            GenerationTask.subject_type.is_(None),
        ),
        GenerationTask.next_run_at <= current,
    )
    if db.bind is not None and db.bind.dialect.name == "mysql":
        base = base.with_for_update(skip_locked=True)

    aged_before = _shift(-config.GENERATION_QUEUE_AGING_SECONDS)
    aged = (
        base.filter(
            GenerationTask.parent_id.isnot(None),
            GenerationTask.next_run_at <= aged_before,
        )
        .order_by(GenerationTask.next_run_at, GenerationTask.id)
        .first()
    )
    if aged:
        candidate = aged
    else:
        rows = (
            base.order_by(
                GenerationTask.priority.desc(),
                GenerationTask.next_run_at,
                GenerationTask.id,
            )
            .limit(50)
            .all()
        )
        candidate = _pick_candidate(rows, last_parent_id)
    if not candidate:
        db.rollback()
        return None

    snapshot = {
        "id": candidate.id,
        "task_type": candidate.task_type,
        "subject_id": candidate.subject_id,
        "subject_type": candidate.subject_type,
        "provider": candidate.provider,
        "input_json": candidate.input_json,
        "parent_id": candidate.parent_id,
        "cache_key": candidate.cache_key,
        "attempts": int(candidate.attempts or 0) + 1,
        "max_attempts": int(candidate.max_attempts or MAX_ATTEMPTS),
    }
    lease = _shift(task_timeout(task_type) + config.GENERATION_LEASE_GRACE)
    snap = llm_settings.snapshot()
    try:
        updated = (
            db.query(GenerationTask)
            .filter(
                GenerationTask.id == candidate.id,
                GenerationTask.status == PENDING,
            )
            .update(
                {
                    GenerationTask.status: RUNNING,
                    GenerationTask.execution_slot: slot,
                    GenerationTask.worker_id: worker_id,
                    GenerationTask.lease_until: lease,
                    GenerationTask.attempts: GenerationTask.attempts + 1,
                    GenerationTask.started_at: case(
                        (GenerationTask.started_at == "", current),
                        else_=GenerationTask.started_at,
                    ),
                    GenerationTask.model_name: (snap.get("model") or "")[:128],
                    GenerationTask.model_base_url: (snap.get("base_url") or "")[:200],
                    GenerationTask.updated_at: current,
                },
                synchronize_session=False,
            )
        )
        if updated != 1:
            db.rollback()
            return None
        db.commit()
    except IntegrityError:
        # The execution slot was taken by another worker between read and write.
        db.rollback()
        return None
    except OperationalError:
        db.rollback()
        return None

    snapshot["execution_slot"] = slot
    snapshot["lease_until"] = lease
    return snapshot


def heartbeat(db: Session, task_id: int, worker_id: str, lease_until: str) -> bool:
    try:
        updated = (
            db.query(GenerationTask)
            .filter(
                GenerationTask.id == task_id,
                GenerationTask.worker_id == worker_id,
                GenerationTask.status == RUNNING,
            )
            .update(
                {
                    GenerationTask.lease_until: lease_until,
                    GenerationTask.updated_at: now_str(),
                },
                synchronize_session=False,
            )
        )
        db.commit()
        return updated == 1
    except OperationalError:
        db.rollback()
        return False


# ---------------------------------------------------------------- finish / retry


def finish(
    db: Session,
    task_id: int,
    worker_id: str,
    *,
    status: str,
    result: dict | None = None,
    error_code: str = "",
    error_message: str = "",
    projection: dict | None = None,
) -> bool:
    """Fencing write-back. Returns False when the lease was lost."""
    task = (
        db.query(GenerationTask)
        .filter(
            GenerationTask.id == task_id,
            GenerationTask.worker_id == worker_id,
            GenerationTask.status == RUNNING,
        )
        .first()
    )
    if not task:
        db.rollback()
        return False

    if task.cancel_requested and status == SUCCEEDED:
        status = CANCELLED
        result = None
        projection = None

    stamp = now_str()
    values = {
        GenerationTask.status: status,
        GenerationTask.execution_slot: None,
        GenerationTask.worker_id: "",
        GenerationTask.lease_until: "",
        GenerationTask.error_code: (error_code or "")[:32],
        GenerationTask.error_message: (error_message or "")[:255],
        GenerationTask.updated_at: stamp,
        GenerationTask.active_key: None,
    }
    if status in TERMINAL:
        values[GenerationTask.finished_at] = stamp
    if result is not None:
        values[GenerationTask.result_json] = _dumps(result)

    updated = (
        db.query(GenerationTask)
        .filter(
            GenerationTask.id == task_id,
            GenerationTask.worker_id == worker_id,
            GenerationTask.status == RUNNING,
        )
        .update(values, synchronize_session=False)
    )
    if updated != 1:
        db.rollback()
        return False

    if status == SUCCEEDED and projection and task.subject_id:
        word = db.get(Word, task.subject_id)
        if word and not word.deleted_at:
            for key, value in projection.items():
                setattr(word, key, value)

    if status == SUCCEEDED:
        _circuit_success(db, task.task_type)
    parent_id = task.parent_id
    db.commit()
    _update_parent(db, parent_id)
    return True


def fail_or_retry(
    db: Session,
    task_id: int,
    worker_id: str,
    error_code: str,
    error_message: str,
    retryable: bool,
) -> str:
    """Move a running task back to pending or to failed. Returns new status."""
    task = (
        db.query(GenerationTask)
        .filter(
            GenerationTask.id == task_id,
            GenerationTask.worker_id == worker_id,
            GenerationTask.status == RUNNING,
        )
        .first()
    )
    if not task:
        db.rollback()
        return "lost"

    stamp = now_str()
    attempts = int(task.attempts or 0)
    if retryable and attempts < int(task.max_attempts or MAX_ATTEMPTS):
        if error_code in FORMAT_CODES:
            backoff = 2
        else:
            backoff = BACKOFF_SECONDS[min(attempts - 1, len(BACKOFF_SECONDS) - 1)]
        status = PENDING
        values = {
            GenerationTask.status: PENDING,
            GenerationTask.execution_slot: None,
            GenerationTask.worker_id: "",
            GenerationTask.lease_until: "",
            GenerationTask.next_run_at: _shift(backoff),
            GenerationTask.error_code: (error_code or "")[:32],
            GenerationTask.error_message: (error_message or "")[:255],
            GenerationTask.updated_at: stamp,
        }
    else:
        status = FAILED
        values = {
            GenerationTask.status: FAILED,
            GenerationTask.execution_slot: None,
            GenerationTask.worker_id: "",
            GenerationTask.lease_until: "",
            GenerationTask.error_code: (error_code or "")[:32],
            GenerationTask.error_message: (error_message or "")[:255],
            GenerationTask.finished_at: stamp,
            GenerationTask.updated_at: stamp,
            GenerationTask.active_key: None,
        }

    updated = (
        db.query(GenerationTask)
        .filter(
            GenerationTask.id == task_id,
            GenerationTask.worker_id == worker_id,
            GenerationTask.status == RUNNING,
        )
        .update(values, synchronize_session=False)
    )
    if updated != 1:
        db.rollback()
        return "lost"

    if retryable and error_code in CIRCUIT_CODES:
        _circuit_fail(db, task.task_type)
    parent_id = task.parent_id
    db.commit()
    if status in TERMINAL:
        _update_parent(db, parent_id)
    return status


# ---------------------------------------------------------------- parent / reclaim / cancel


def _update_parent(db: Session, parent_id: int | None) -> None:
    if not parent_id:
        return
    parent = db.get(GenerationTask, parent_id)
    if not parent or parent.status in TERMINAL:
        return
    rows = (
        db.query(GenerationTask.status, func.count(GenerationTask.id))
        .filter(GenerationTask.parent_id == parent_id)
        .group_by(GenerationTask.status)
        .all()
    )
    counts = {status: int(count) for status, count in rows}
    total = sum(counts.values())
    done = sum(counts.get(status, 0) for status in TERMINAL)
    remaining = counts.get(PENDING, 0) + counts.get(RUNNING, 0)
    stamp = now_str()

    parent.progress_total = total
    parent.progress_done = done
    parent.updated_at = stamp
    result = _loads(parent.result_json, {}) or {}
    result.update(
        {
            "total": total,
            "succeeded": counts.get(SUCCEEDED, 0),
            "failed": counts.get(FAILED, 0),
            "skipped": counts.get(SKIPPED, 0),
            "cancelled": counts.get(CANCELLED, 0),
        }
    )
    parent.result_json = _dumps(result)

    if remaining == 0:
        parent.status = SUCCEEDED if counts.get(SUCCEEDED) else FAILED
        parent.finished_at = stamp
        parent.active_key = None
    elif counts.get(RUNNING):
        parent.status = RUNNING
    else:
        parent.status = PENDING
    db.commit()


def reclaim(db: Session) -> int:
    """Release expired leases. Safe to run from any number of processes."""
    current = now_str()
    released = 0
    try:
        affected_parents = {
            row[0]
            for row in db.query(GenerationTask.parent_id)
            .filter(
                GenerationTask.status == RUNNING,
                GenerationTask.parent_id.isnot(None),
                or_(
                    GenerationTask.lease_until == "",
                    GenerationTask.lease_until < current,
                ),
            )
            .all()
        }
        released += (
            db.query(GenerationTask)
            .filter(
                GenerationTask.status == RUNNING,
                GenerationTask.lease_until != "",
                GenerationTask.lease_until < current,
                GenerationTask.attempts >= GenerationTask.max_attempts,
            )
            .update(
                {
                    GenerationTask.status: FAILED,
                    GenerationTask.error_code: "lease_expired",
                    GenerationTask.error_message: "生成中断，已达重试上限",
                    GenerationTask.finished_at: current,
                    GenerationTask.worker_id: "",
                    GenerationTask.lease_until: "",
                    GenerationTask.execution_slot: None,
                    GenerationTask.active_key: None,
                    GenerationTask.updated_at: current,
                },
                synchronize_session=False,
            )
        )
        released += (
            db.query(GenerationTask)
            .filter(
                GenerationTask.status == RUNNING,
                or_(
                    GenerationTask.lease_until == "",
                    GenerationTask.lease_until < current,
                ),
            )
            .update(
                {
                    GenerationTask.status: PENDING,
                    GenerationTask.worker_id: "",
                    GenerationTask.lease_until: "",
                    GenerationTask.execution_slot: None,
                    GenerationTask.next_run_at: current,
                    GenerationTask.error_code: "lease_expired",
                    GenerationTask.error_message: "生成中断，已重新排队",
                    GenerationTask.updated_at: current,
                },
                synchronize_session=False,
            )
        )
        db.commit()
    except OperationalError:
        db.rollback()
        return 0
    for parent_id in affected_parents:
        _update_parent(db, parent_id)
    return int(released or 0)


def cancel(db: Session, task_id: int) -> GenerationTask | None:
    task = db.get(GenerationTask, task_id)
    if not task:
        return None
    stamp = now_str()

    if task.subject_type == "batch":
        children = db.query(GenerationTask).filter(
            GenerationTask.parent_id == task.id,
            GenerationTask.status.in_((PENDING, RUNNING)),
        ).all()
        for child in children:
            if child.status == PENDING:
                child.status = CANCELLED
                child.active_key = None
                child.finished_at = stamp
                child.updated_at = stamp
            else:
                child.cancel_requested = 1
                child.updated_at = stamp
        task.status = CANCELLED
        task.active_key = None
        task.finished_at = stamp
        task.updated_at = stamp
    elif task.status == PENDING:
        task.status = CANCELLED
        task.active_key = None
        task.finished_at = stamp
        task.updated_at = stamp
    elif task.status == RUNNING:
        task.cancel_requested = 1
        task.updated_at = stamp
    db.commit()
    db.refresh(task)
    return task


def retry(db: Session, task_id: int, force: bool = False) -> GenerationTask | None:
    task = db.get(GenerationTask, task_id)
    if not task:
        return None
    if task.status == SUCCEEDED and not force:
        raise ValueError("already_succeeded")
    if task.status not in TERMINAL:
        return task

    is_audio_batch = task.task_type == "audio" and task.subject_type == "batch"
    active = _active_audio_batch(db) if is_audio_batch else _active_task(db, task.cache_key)
    if active and active.id != task.id:
        return active

    stamp = now_str()
    task.status = PENDING
    task.attempts = 0
    task.error_code = ""
    task.error_message = ""
    task.next_run_at = stamp
    task.started_at = ""
    task.finished_at = ""
    task.worker_id = ""
    task.lease_until = ""
    task.execution_slot = None
    task.cancel_requested = 0
    task.active_key = AUDIO_ACTIVE_KEY if is_audio_batch else task.cache_key
    task.updated_at = stamp

    if task.parent_id:
        parent = db.get(GenerationTask, task.parent_id)
        if parent and parent.status in TERMINAL:
            parent.status = PENDING
            parent.finished_at = ""
            is_audio_parent = (
                parent.task_type == "audio" and parent.subject_type == "batch"
            )
            parent.active_key = AUDIO_ACTIVE_KEY if is_audio_parent else parent.cache_key
            parent.updated_at = stamp
    db.commit()
    db.refresh(task)
    return task


# ---------------------------------------------------------------- serialization


def type_busy(db: Session, task_type: str) -> bool:
    return (
        db.query(GenerationTask.id)
        .filter(
            GenerationTask.task_type == task_type,
            GenerationTask.status == RUNNING,
        )
        .first()
        is not None
    )


def queue_position(db: Session, task: GenerationTask) -> int:
    if task.status != PENDING:
        return 0
    if task.subject_type == "batch":
        child = (
            db.query(GenerationTask)
            .filter(
                GenerationTask.parent_id == task.id,
                GenerationTask.status == PENDING,
            )
            .order_by(
                GenerationTask.priority.desc(),
                GenerationTask.next_run_at,
                GenerationTask.id,
            )
            .first()
        )
        return queue_position(db, child) if child else 0
    before = (
        db.query(func.count(GenerationTask.id))
        .filter(
            GenerationTask.task_type == task.task_type,
            GenerationTask.status == PENDING,
            or_(
                GenerationTask.priority > task.priority,
                and_(
                    GenerationTask.priority == task.priority,
                    GenerationTask.next_run_at < task.next_run_at,
                ),
                and_(
                    GenerationTask.priority == task.priority,
                    GenerationTask.next_run_at == task.next_run_at,
                    GenerationTask.id < task.id,
                ),
            ),
        )
        .scalar()
        or 0
    )
    return int(before) + 1


def serialize_task(db: Session, task: GenerationTask, include_result: bool = True) -> dict:
    progress = None
    if task.subject_type == "batch" or task.progress_total:
        progress = {"total": int(task.progress_total or 0), "done": int(task.progress_done or 0)}
    data = {
        "id": task.id,
        "type": task.task_type,
        "status": task.status,
        "parent_id": task.parent_id,
        "subject_id": task.subject_id,
        "created_by": task.created_by,
        "queue_position": queue_position(db, task),
        "type_busy": type_busy(db, task.task_type),
        "attempts": int(task.attempts or 0),
        "error_code": task.error_code or "",
        "error_message": task.error_message or "",
        "progress": progress,
        "provider": task.provider,
        "created_at": task.created_at or "",
        "started_at": task.started_at or "",
        "finished_at": task.finished_at or "",
    }
    if include_result and task.status in TERMINAL:
        data["result"] = _loads(task.result_json, None)
    elif include_result:
        data["result"] = None
    return data


def type_status(db: Session) -> dict:
    current = now_str()
    types = {}
    for task_type in TYPE_INFO:
        running = (
            db.query(GenerationTask)
            .filter(
                GenerationTask.task_type == task_type,
                GenerationTask.status == RUNNING,
            )
            .order_by(GenerationTask.id)
            .first()
        )
        pending = (
            db.query(func.count(GenerationTask.id))
            .filter(
                GenerationTask.task_type == task_type,
                GenerationTask.status == PENDING,
            )
            .scalar()
            or 0
        )
        state = _circuit_state(db, task_type)
        types[task_type] = {
            "running": serialize_task(db, running, include_result=False) if running else None,
            "pending": int(pending),
            "concurrency": type_concurrency(task_type),
            "circuit_until": state["until"] if state["until"] > current else "",
        }
    return {"types": types, "now": current}


def list_tasks(
    db: Session,
    *,
    ids: list[int] | None = None,
    parent_id: int | None = None,
    status: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict:
    query = db.query(GenerationTask)
    if ids:
        query = query.filter(GenerationTask.id.in_(ids))
    if parent_id:
        query = query.filter(GenerationTask.parent_id == parent_id)
    if status:
        query = query.filter(GenerationTask.status == status)
    total = query.count()
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 50), 200))
    rows = (
        query.order_by(GenerationTask.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    summary = {key: 0 for key in (PENDING, RUNNING, SUCCEEDED, FAILED, SKIPPED, CANCELLED)}
    for name, count in (
        query.with_entities(GenerationTask.status, func.count(GenerationTask.id))
        .group_by(GenerationTask.status)
        .all()
    ):
        if name in summary:
            summary[name] = int(count)
    return {
        "items": [serialize_task(db, row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": summary,
    }
