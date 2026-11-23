# -*- coding: utf-8 -*-
"""Task handlers that turn a queue row into a result and a ``words`` projection.

Model calls happen here, never inside the Web request path. Retries are owned
by the queue layer, so every handler performs at most one model attempt.
"""
import json
import os

from .. import config
from . import audio, llm_settings
from .examples import fetch_example_local_once, fetch_one
from .model_errors import ModelError
from .roots import (
    fetch_roots_local_strict,
    kin_to_text,
    parse_builtin,
    roots_to_text,
)

SUCCEEDED = "succeeded"
FAILED = "failed"
SKIPPED = "skipped"


def _success(result: dict, projection: dict | None = None) -> dict:
    return {
        "status": SUCCEEDED,
        "result": result,
        "projection": projection,
        "error_code": "",
        "error_message": "",
        "retryable": False,
    }


def _skipped(code: str) -> dict:
    from .model_errors import MESSAGES

    return {
        "status": SKIPPED,
        "result": None,
        "projection": None,
        "error_code": code,
        "error_message": MESSAGES.get(code, "未执行"),
        "retryable": False,
    }


def _failed(error: ModelError | str, message: str = "", retryable: bool = False) -> dict:
    if isinstance(error, ModelError):
        code, text, can_retry = error.code, error.message, error.retryable
    else:
        code, text, can_retry = error, message, retryable
    return {
        "status": FAILED,
        "result": None,
        "projection": None,
        "error_code": code,
        "error_message": text,
        "retryable": can_retry,
    }


def _roots_projection(data: dict, word_row: dict, force: bool = False) -> dict:
    projection = {"roots_data": json.dumps(data, ensure_ascii=False)}
    if force or not (word_row.get("roots") or "").strip():
        projection["roots"] = roots_to_text(data)
    if force or not (word_row.get("kin") or "").strip():
        projection["kin"] = kin_to_text(data.get("kin") or [])
    return projection


def _examples_projection(pair: dict, word_row: dict) -> dict:
    projection = {"example_en": pair.get("en", "")}
    if pair.get("zh"):
        projection["example_zh"] = pair.get("zh", "")
    if not (word_row.get("example_hw") or "").strip():
        projection["example_hw"] = word_row.get("word") or ""
    return projection


def _snapshot_force(snapshot: dict) -> bool:
    try:
        payload = json.loads(snapshot.get("input_json") or "{}")
    except (TypeError, ValueError):
        payload = {}
    return bool((payload or {}).get("force"))


def handle_roots(snapshot: dict, word_row: dict) -> dict:
    word = (word_row.get("word") or "").strip()
    if not word:
        return _failed("word_missing")
    provider = snapshot.get("provider") or "auto"
    if provider not in ("auto", "builtin", "local"):
        provider = "auto"
    force = _snapshot_force(snapshot)

    if provider in ("auto", "builtin"):
        builtin = parse_builtin(word)
        if builtin.get("parts"):
            return _success(builtin, _roots_projection(builtin, word_row, force))
        if provider == "builtin":
            return _skipped("builtin_miss")

    if not llm_settings.is_configured():
        return _skipped("model_unconfigured")
    attempts = int(snapshot.get("attempts") or 1)
    max_attempts = int(snapshot.get("max_attempts") or 1)
    allow_fallback = attempts >= max_attempts
    try:
        data = fetch_roots_local_strict(
            word,
            timeout=config.GENERATION_ROOTS_TIMEOUT,
            allow_fallback=allow_fallback,
        )
    except ModelError as exc:
        if exc.code == "model_unconfigured":
            return _skipped(exc.code)
        return _failed(exc)
    return _success(data, _roots_projection(data, word_row, force))


def handle_examples(snapshot: dict, word_row: dict, is_batch: bool) -> dict:
    word = (word_row.get("word") or "").strip()
    if not word:
        return _failed("word_missing")
    provider = snapshot.get("provider") or "local"
    if provider not in ("local", "api"):
        provider = "local"

    if provider == "api":
        pair = fetch_one(word, "api")
        if not pair.get("en"):
            return _failed("empty_result", "免费词典未返回例句", retryable=True)
        return _success(
            {"en": pair["en"], "zh": pair.get("zh", ""), "source": "api", "degraded": False},
            _examples_projection(pair, word_row),
        )

    if not llm_settings.is_configured():
        return _skipped("model_unconfigured")
    try:
        pair = fetch_example_local_once(
            word, timeout=config.GENERATION_EXAMPLES_TIMEOUT
        )
    except ModelError as exc:
        if exc.code == "model_unconfigured":
            return _skipped(exc.code)
        if is_batch:
            # Batch tasks never fall back to the free dictionary (D3).
            return _failed(exc)
        fallback = fetch_one(word, "api")
        if fallback.get("en"):
            return _success(
                {
                    "en": fallback["en"],
                    "zh": fallback.get("zh", ""),
                    "source": "api",
                    "degraded": True,
                },
                _examples_projection(fallback, word_row),
            )
        return _failed(exc)

    return _success(
        {"en": pair["en"], "zh": pair.get("zh", ""), "source": "local", "degraded": False},
        _examples_projection(pair, word_row),
    )


def handle_audio(snapshot: dict, word_row: dict) -> dict:
    """Generate the word's pronunciation mp3 with the shared edge-tts voice."""
    word = (word_row.get("word") or "").strip()
    if not word:
        return _failed("word_missing")

    try:
        import edge_tts  # noqa: F401
    except ImportError:
        return _failed("tts_unavailable", "未安装 edge-tts，无法生成读音", retryable=False)

    if not audio.ensure_word_audio(word):
        return _failed("tts_failed", "读音合成失败，可重试", retryable=True)

    path = audio.audio_path(word)
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    return _success(
        {"word": word, "audio": os.path.basename(path), "bytes": size}
    )


def run_task(snapshot: dict, word_row: dict) -> dict:
    """Dispatch one claimed task. ``word_row`` is a plain dict snapshot."""
    task_type = snapshot.get("task_type")
    is_batch = bool(snapshot.get("parent_id"))
    if task_type == "roots":
        return handle_roots(snapshot, word_row)
    if task_type == "examples":
        return handle_examples(snapshot, word_row, is_batch)
    if task_type == "audio":
        return handle_audio(snapshot, word_row)
    return _failed("invalid_payload", "未知任务类型", retryable=False)
