# -*- coding: utf-8 -*-
"""Local model endpoint settings.

Priority: database override > environment variable > built-in default.
The snapshot is cached briefly so a saved change takes effect without a
restart, while multiple instances still converge within the TTL.
"""
import threading
import time

from .. import config
from ..database import SessionLocal
from ..models import AppSetting

KEY_BASE_URL = "local_llm.base_url"
KEY_MODEL = "local_llm.model"
CACHE_TTL = 15.0

_lock = threading.Lock()
_snapshot: dict | None = None
_loaded_at = 0.0
_warned = False


def default_base_url() -> str:
    return config.LOCAL_LLM_BASE_URL_ENV or config.BUILTIN_LLM_BASE_URL


def default_source() -> str:
    return "env" if config.LOCAL_LLM_BASE_URL_ENV else "builtin"


def _is_locked() -> bool:
    return bool(config.LOCAL_LLM_LOCK and config.LOCAL_LLM_BASE_URL_ENV)


def _read_overrides() -> dict[str, tuple[str, str, int]]:
    """Read override rows; a failure must not break model calls."""
    global _warned
    db = SessionLocal()
    try:
        rows = (
            db.query(AppSetting)
            .filter(AppSetting.setting_key.in_((KEY_BASE_URL, KEY_MODEL)))
            .all()
        )
        return {
            row.setting_key: (
                row.setting_value or "",
                row.updated_at or "",
                int(row.updated_by or 0),
            )
            for row in rows
        }
    except Exception as exc:  # noqa: BLE001 - fall back to defaults
        if not _warned:
            _warned = True
            print(f"[llm] 读取模型配置失败，使用默认值：{exc}")
        return {}
    finally:
        db.close()


def _build() -> dict:
    overrides = _read_overrides()
    override_url, url_at, url_by = overrides.get(KEY_BASE_URL, ("", "", 0))
    override_model, model_at, model_by = overrides.get(KEY_MODEL, ("", "", 0))
    override_url = override_url.strip().rstrip("/")
    override_model = override_model.strip()

    locked = _is_locked()
    if locked:
        base_url = config.LOCAL_LLM_BASE_URL_ENV
        model = config.LOCAL_LLM_MODEL
        source = "env"
        updated_at, updated_by = "", 0
    else:
        base_url = override_url or default_base_url()
        model = override_model or config.LOCAL_LLM_MODEL
        if override_url or override_model:
            source = "db"
            updated_at = max(url_at, model_at)
            updated_by = url_by if url_at >= model_at else model_by
        else:
            source = default_source()
            updated_at, updated_by = "", 0

    return {
        "base_url": base_url,
        "model": model,
        "source": source,
        "default_base_url": default_base_url(),
        "default_source": default_source(),
        "updated_at": updated_at,
        "updated_by": updated_by,
        "editable": not locked,
        "lock_reason": "已由环境变量 VOCAB_LOCAL_LLM_BASE_URL 锁定" if locked else "",
        "timeout": config.LOCAL_LLM_TIMEOUT,
    }


def snapshot(force: bool = False) -> dict:
    global _snapshot, _loaded_at
    now = time.monotonic()
    cached = _snapshot
    if not force and cached is not None and now - _loaded_at < CACHE_TTL:
        return cached
    data = _build()
    with _lock:
        _snapshot = data
        _loaded_at = time.monotonic()
    return data


def invalidate() -> None:
    global _snapshot, _loaded_at
    with _lock:
        _snapshot = None
        _loaded_at = 0.0


def base_url() -> str:
    return snapshot()["base_url"]


def model() -> str:
    return snapshot()["model"]


def is_configured() -> bool:
    """True when a base URL exists. Does not touch the network."""
    return bool(snapshot()["base_url"].strip())
