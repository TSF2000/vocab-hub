# -*- coding: utf-8 -*-
"""Words router."""
import json
import os
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_optional_user, require_admin
from ..models import User
from .. import config, crud
from ..schemas import (
    BatchDeleteIn,
    FillExamplesIn,
    FillRootsIn,
    RootsData,
    RootsParseIn,
    RootsStatsOut,
    SourceInfo,
    WordListResponse,
    WordLookupIn,
    WordLookupOut,
    WordOut,
    WordUpsert,
)
from ..services.audit import log_audit
from ..services.audio import (
    audio_index,
    audio_path,
    example_audio_path,
    ensure_example_audio,
    ensure_word_audio,
    has_audio_fast,
)
from ..services.dictionary import fetch_dictionary
from ..services.examples import fetch_examples, fetch_one, local_model_status
from ..services.roots import generate_roots, kin_to_text, roots_has_content, roots_to_text
from ..services import generation_queue

router = APIRouter(prefix="/api/words", tags=["words"])


def _to_out(w) -> WordOut:
    return WordOut.from_orm(w)


@router.get("", response_model=WordListResponse)
def list_words(
    list_nos: str = Query(None, description="Comma-separated list numbers, e.g. 21,22"),
    search: str = Query(None, description="Search by word or Chinese meaning"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    dedup: bool = Query(False, description="Deduplicate by word"),
    letter: str = Query(None, max_length=1, description="Filter by first letter, e.g. a"),
    sources: str = Query(None, description="Comma-separated source files"),
    examples: str = Query(None, description="has / none — filter by example presence"),
    roots: str = Query(None, description="has / none — filter by structured roots"),
    exclude_familiar: bool = Query(False, description="Exclude words marked as familiar"),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    nums = None
    if list_nos:
        nums = [int(x) for x in list_nos.split(",") if x.strip().isdigit()]
    srcs = None
    if sources:
        # frontend joins file names with \u0001 to avoid issues with commas in names
        srcs = [x for x in sources.split("\u0001") if x]
    items, total = crud.list_words(
        db, nums, search, page, page_size, dedup, letter, srcs, examples,
        exclude_familiar, roots, user.id if user else None
    )
    audio = audio_index()
    outs = []
    for word in items:
        out = _to_out(word)
        out.has_audio = has_audio_fast(word.word, audio)
        outs.append(out)
    return WordListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=outs,
    )


@router.get("/sources", response_model=list[SourceInfo])
def list_sources(db: Session = Depends(get_db)):
    return crud.list_sources(db)


@router.get("/missing-examples/count")
def missing_examples_count(
    search: str = Query(None),
    sources: str = Query(None),
    letter: str = Query(None, max_length=1),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    srcs = [x for x in sources.split("\u0001") if x] if sources else None
    count = crud.count_missing_examples(
        db, search=search or None, sources=srcs, letter=letter or None
    )
    return {"count": count}


@router.get("/example-stats")
def example_stats(
    search: str = Query(None),
    sources: str = Query(None),
    letter: str = Query(None, max_length=1),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    srcs = [x for x in sources.split("\u0001") if x] if sources else None
    return crud.example_stats(
        db, search=search or None, sources=srcs, letter=letter or None
    )


@router.get("/audio-stats")
def audio_stats(
    search: str = Query(None),
    sources: str = Query(None),
    letter: str = Query(None, max_length=1),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Count words that already have (or lack) a cached pronunciation mp3."""
    srcs = [x for x in sources.split("\u0001") if x] if sources else None
    index = audio_index()
    total = 0
    with_audio = 0
    after_id = 0
    while True:
        rows = crud.word_names_by_filters(
            db, search or None, srcs, letter or None, after_id, 1000
        )
        if not rows:
            break
        after_id = rows[-1][0]
        for _word_id, word in rows:
            total += 1
            if has_audio_fast(word, index):
                with_audio += 1
    return {"total": total, "with_audio": with_audio, "missing": total - with_audio}


@router.get("/local-model")
def local_model(_admin: User = Depends(require_admin)):
    """Report whether the LM Studio OpenAI-compatible server is reachable."""
    return local_model_status()


@router.get("/roots-stats", response_model=RootsStatsOut)
def roots_stats(
    search: str = Query(None),
    sources: str = Query(None),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    srcs = [x for x in sources.split("\u0001") if x] if sources else None
    return crud.roots_stats(db, search=search or None, sources=srcs)


@router.post("/roots/parse", response_model=RootsData, deprecated=True)
def parse_roots(
    payload: RootsParseIn,
    _admin: User = Depends(require_admin),
):
    """Preview a structured breakdown without writing it to the database."""
    word = (payload.word or "").strip()
    if not word:
        raise HTTPException(status_code=400, detail="单词不能为空")
    provider = payload.provider if payload.provider in ("auto", "builtin", "local") else "auto"
    return generate_roots(word, provider)


@router.post("/fill-roots", deprecated=True)
def fill_roots(
    payload: FillRootsIn,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Fill structured roots for a small batch of words."""
    limit = max(1, min(payload.limit, 20))
    provider = payload.provider if payload.provider in ("auto", "builtin", "local") else "auto"
    search = payload.search or None
    sources = payload.sources or None
    scope = "all" if payload.scope == "all" else "missing"

    if scope == "all":
        words = crud.words_by_filters(
            db, search, sources, None, payload.after_id, limit
        )
    else:
        words = crud.words_missing_roots(
            db, search=search, sources=sources, after_id=payload.after_id, limit=limit
        )

    processed = 0
    filled = 0
    failed = 0
    last_id = payload.after_id
    started = time.monotonic()
    budget = 120
    local_timeout = min(config.LOCAL_LLM_TIMEOUT, 60) if provider in ("auto", "local") else None

    for word in words:
        if processed and time.monotonic() - started > budget:
            break
        processed += 1
        last_id = word.id
        try:
            data = generate_roots(word.word, provider, local_timeout=local_timeout)
        except Exception:  # noqa: BLE001 - a single bad word must not break the batch
            failed += 1
            continue
        if not roots_has_content(data):
            failed += 1
            continue
        word.roots_data = json.dumps(data, ensure_ascii=False)
        if not (word.roots or "").strip():
            word.roots = roots_to_text(data)
        if not (word.kin or "").strip():
            word.kin = kin_to_text(data.get("kin") or [])
        db.commit()
        filled += 1

    stats = crud.roots_stats(db, search=search, sources=sources)
    if scope == "all":
        has_more = bool(
            crud.words_by_filters(db, search, sources, None, last_id, 1)
        )
        remaining = stats["total"]
    else:
        has_more = bool(
            crud.words_missing_roots(
                db, search=search, sources=sources, after_id=last_id, limit=1
            )
        )
        remaining = stats["missing"]

    return {
        "processed": processed,
        "filled": filled,
        "failed": failed,
        "remaining": remaining,
        "last_id": last_id,
        "has_more": has_more,
        "next_after_id": last_id,
    }


@router.post("/lookup", response_model=WordLookupOut)
def lookup_word(
    payload: WordLookupIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Auto-fill all available fields for a single word.

    ipa / pos / cn always come from Youdao's online dictionary.
    ``provider=api`` keeps the synchronous dictionary behaviour.
    ``provider=local`` only waits for Youdao metadata and enqueues the two
    model-backed fields as generation tasks, so the request returns quickly.
    """
    word = (payload.word or "").strip()
    if not word:
        raise HTTPException(status_code=400, detail="单词不能为空")
    provider = "local" if payload.provider == "local" else "api"

    result = {
        "ipa": "",
        "pos": [],
        "cn": "",
        "roots": "",
        "kin": "",
        "example_en": "",
        "example_zh": "",
        "example_hw": "",
        "tasks": [],
    }

    # 1. Youdao: ipa, pos, cn, kin (word forms)
    info = fetch_dictionary(word)
    result["ipa"] = info["ipa"]
    result["pos"] = info["pos"]
    result["cn"] = info["cn"]
    result["kin"] = info["kin"]

    if provider == "api":
        # 2. Examples: bilingual sentence pair from the free dictionary.
        try:
            pair = fetch_one(word, provider="api")
            result["example_en"] = pair.get("en", "")
            result["example_zh"] = pair.get("zh", "")
        except Exception:  # noqa: BLE001 - best effort
            pass
    else:
        for field, task_type, task_provider in (
            ("examples", "examples", "local"),
            ("roots", "roots", "auto"),
        ):
            try:
                outcome = generation_queue.enqueue_single(
                    db,
                    task_type=task_type,
                    word=word,
                    provider=task_provider,
                    force=False,
                    created_by=admin.id,
                )
            except ValueError:
                continue
            task = outcome["task"]
            entry = {"field": field}
            if task:
                entry.update(
                    {
                        "task_id": task.id,
                        "parent_id": task.parent_id,
                        "status": task.status,
                        "queue_position": generation_queue.queue_position(db, task),
                    }
                )
            else:
                data = outcome.get("result") or {}
                entry.update({"task_id": None, "status": "succeeded", "result": data})
                if field == "examples" and data.get("en"):
                    result["example_en"] = data["en"]
                    result["example_zh"] = data.get("zh", "")
                elif field == "roots" and (data.get("parts") or data.get("decomposable") is False):
                    result["roots"] = roots_to_text(data)
                    result["kin"] = kin_to_text(data.get("kin") or []) or info["kin"]
            result["tasks"].append(entry)

    # 4. Highlight word defaults to the word itself
    result["example_hw"] = word

    return result


@router.post("", response_model=WordOut, status_code=201)
def create_word(
    payload: WordUpsert,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    if not payload.word.strip():
        raise HTTPException(status_code=400, detail="单词不能为空")
    from ..services.word_merge import norm_key as merge_key

    found = crud.word_merge_index(db).get(merge_key(payload.word))
    if found:
        raise HTTPException(
            status_code=409,
            detail=f"词库已存在该词（List {found['list_no']}，id {found['id']}）",
        )
    w = crud.create_word(db, payload.model_dump())
    return _to_out(w)


@router.put("/{word_id}", response_model=WordOut)
def update_word(
    word_id: int,
    payload: WordUpsert,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    w = crud.get_word(db, word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    if not payload.word.strip():
        raise HTTPException(status_code=400, detail="单词不能为空")
    w = crud.update_word(db, w, payload.model_dump())
    return _to_out(w)


@router.post("/batch-delete")
def batch_delete_words(
    payload: BatchDeleteIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    blocked = crud.word_ids_in_open_assignments(db, payload.ids)
    if blocked:
        raise HTTPException(
            status_code=409,
            detail=f"以下单词仍被未完成作业引用，不能删除：{blocked[:10]}",
        )
    deleted = crud.delete_words(db, payload.ids)
    log_audit(
        db,
        admin,
        "word.delete",
        "word",
        None,
        None,
        {"ids": payload.ids[:100], "deleted": deleted},
        request,
    )
    db.commit()
    return {"deleted": deleted}


@router.post("/backfill-ipa")
def backfill_ipa(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Fill empty phonetic transcriptions in the background."""
    from ..models import Word
    from ..services.phonetic import backfill_missing_ipa

    missing = (
        db.query(Word)
        .filter((Word.ipa.is_(None)) | (Word.ipa == ""))
        .count()
    )
    if missing:
        threading.Thread(
            target=_run_ipa_backfill, args=(backfill_missing_ipa,), daemon=True
        ).start()
    return {"missing": missing, "started": bool(missing)}


def _run_ipa_backfill(fn):
    from ..database import SessionLocal

    db = SessionLocal()
    try:
        fn(db)
    finally:
        db.close()


@router.post("/fill-examples", deprecated=True)
def fill_examples(
    payload: FillExamplesIn,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    limit = max(1, min(payload.limit, 50))
    filters = (
        payload.ids or None,
        payload.search or None,
        payload.sources or None,
        payload.letter or None,
    )
    if payload.ids:
        # Selected words are regenerated even if they already have an example.
        words = crud.words_by_ids(db, payload.ids, limit)
    elif payload.scope == "all":
        words = crud.words_by_filters(
            db,
            payload.search or None,
            payload.sources or None,
            payload.letter or None,
            payload.after_id,
            limit,
        )
    else:
        words = crud.words_missing_examples(
            db, *filters, limit=limit, after_id=payload.after_id
        )
    if not words:
        return {
            "processed": 0,
            "filled": 0,
            "translated": 0,
            "failed": 0,
            "was_missing": 0,
            "remaining": 0,
            "last_id": payload.after_id,
        }

    provider = "local" if payload.provider == "local" else "api"
    mapping = fetch_examples([w.word for w in words], provider=provider)
    filled = 0
    translated = 0
    was_missing = 0
    for w in words:
        item = mapping.get(w.word)
        if not item:
            continue
        had_example = bool((w.example_en or "").strip())
        w.example_en = item["en"]
        if item.get("zh"):
            w.example_zh = item["zh"]
            translated += 1
        if not w.example_hw:
            w.example_hw = w.word
        filled += 1
        if not had_example:
            was_missing += 1
    db.commit()

    if payload.ids:
        remaining = crud.count_missing_examples(db, ids=payload.ids)
    elif payload.scope == "all":
        remaining = 0
    else:
        remaining = crud.count_missing_examples(db, *filters)
    return {
        "processed": len(words),
        "filled": filled,
        "translated": translated,
        "failed": len(words) - filled,
        "was_missing": was_missing,
        "remaining": remaining,
        "last_id": words[-1].id,
    }


@router.post("/{word_id}/regenerate-example", deprecated=True)
def regenerate_example(
    word_id: int,
    provider: str = Query("local", description="local / api"),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Regenerate the example sentence of a single word (overwrites existing)."""
    w = crud.get_word(db, word_id)
    if not w:
        raise HTTPException(status_code=404, detail="单词不存在")

    used = "local" if provider == "local" else "api"
    mapping = fetch_examples([w.word], provider=used)
    fallback = False
    if not mapping and used == "local":
        # Local model offline / failed -> fall back to the free dictionary API.
        mapping = fetch_examples([w.word], provider="api")
        fallback = bool(mapping)
        used = "api"
    item = mapping.get(w.word)
    if not item:
        raise HTTPException(status_code=502, detail="未能生成例句，请检查本地模型或网络")

    w.example_en = item["en"]
    if item.get("zh"):
        w.example_zh = item["zh"]
    if not w.example_hw:
        w.example_hw = w.word
    db.commit()
    db.refresh(w)
    return {
        "example_en": w.example_en,
        "example_zh": w.example_zh or "",
        "example_hw": w.example_hw or "",
        "provider": used,
        "fallback": fallback,
    }


@router.post("/{word_id}/clear-example")
def clear_example(
    word_id: int,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    if not crud.clear_example(db, word_id):
        raise HTTPException(status_code=404, detail="单词不存在")
    return {"ok": True}


@router.delete("/{word_id}", status_code=204)
def delete_word(
    word_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    w = crud.get_word(db, word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    if crud.word_ids_in_open_assignments(db, [word_id]):
        raise HTTPException(status_code=409, detail="该单词仍被未完成作业引用")
    crud.delete_word(db, w)
    log_audit(
        db,
        admin,
        "word.delete",
        "word",
        word_id,
        None,
        {"word": w.word, "list_no": w.list_no},
        request,
    )
    db.commit()


@router.get("/{word_id}", response_model=WordOut)
def get_word(word_id: int, db: Session = Depends(get_db)):
    w = crud.get_word(db, word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    return _to_out(w)


@router.get("/{word_id}/audio")
def get_audio(word_id: int, db: Session = Depends(get_db)):
    w = crud.get_word(db, word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    if not ensure_word_audio(w.word):
        raise HTTPException(status_code=503, detail="音频生成失败，请稍后重试")
    return FileResponse(audio_path(w.word), media_type="audio/mpeg", filename=f"{w.word}.mp3")


@router.get("/{word_id}/cn-audio")
def get_cn_audio(word_id: int, db: Session = Depends(get_db)):
    """Chinese meaning audio (zh-CN-XiaoxiaoNeural)."""
    w = crud.get_word(db, word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    text = (w.cn or "").strip()
    if not text:
        raise HTTPException(status_code=404, detail="该单词暂无中文释义")
    if not ensure_example_audio(text, voice=config.TTS_VOICE_ZH):
        raise HTTPException(status_code=503, detail="中文音频生成失败")
    return FileResponse(example_audio_path(text), media_type="audio/mpeg")


@router.get("/{word_id}/example-audio")
def get_example_audio(word_id: int, db: Session = Depends(get_db)):
    w = crud.get_word(db, word_id)
    if not w:
        raise HTTPException(status_code=404, detail="Word not found")
    text = (w.example_en or "").strip()
    if not text:
        raise HTTPException(status_code=404, detail="该单词暂无例句")
    if not ensure_example_audio(text):
        raise HTTPException(status_code=503, detail="例句音频生成失败")
    return FileResponse(example_audio_path(text), media_type="audio/mpeg")


@router.get("/random")
def random_words(
    list_nos: str = Query(None),
    count: int = Query(10, ge=1, le=200),
    db: Session = Depends(get_db),
):
    import random
    nums = None
    if list_nos:
        nums = [int(x) for x in list_nos.split(",") if x.strip().isdigit()]
    words = crud.get_words_by_lists(db, nums)
    random.shuffle(words)
    return [_to_out(w) for w in words[:count]]
