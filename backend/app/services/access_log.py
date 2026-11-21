# -*- coding: utf-8 -*-
"""Guest access logging for public pages and public read APIs.

Events are aggregated per (day, visitor, route, status) and written by a
single background thread, so request latency is unaffected. The visitor is a
per-day salted hash; the IP is masked before the event is queued. Anything
outside the public allowlist (static assets, audio, authenticated requests,
mutating calls) is ignored.
"""
import hashlib
import queue
import secrets
import threading
import time
from urllib.parse import urlparse

from sqlalchemy import func
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .. import config
from ..database import SessionLocal
from ..models import AccessLog
from ..services.audit import client_ip, mask_ip, request_id
from ..services.auth import COOKIE_NAME
from ..timeutil import now, now_str

# Public read APIs mapped to a stable route key. Query strings are never kept.
_API_ROUTES = {
    "/api/words": "api:words.list",
    "/api/words/sources": "api:words.sources",
    "/api/dict/lookup": "api:dict.lookup",
    "/api/dict/search": "api:dict.search",
    "/api/dict/suggest": "api:dict.suggest",
    "/api/dict/stats": "api:dict.stats",
    "/api/files": "api:files.list",
    "/api/files/dirs": "api:files.dirs",
}

_PUBLIC_PAGES = {"/", "/index.html", "/dict", "/files", "/login"}

_STATIC_PREFIXES = ("/assets/", "/audio/", "/favicon")

_BOT_MARKERS = (
    "bot",
    "crawler",
    "spider",
    "headless",
    "python-requests",
    "curl/",
    "wget",
    "scrapy",
)

_SALT = config.ACCESS_LOG_SALT or secrets.token_hex(16)

_queue: "queue.Queue[dict] | None" = None
_worker: "threading.Thread | None" = None
_start_lock = threading.Lock()
_dropped = 0
_dropped_lock = threading.Lock()


def _device_type(ua: str) -> str:
    value = (ua or "").lower()
    if "ipad" in value or "tablet" in value:
        return "tablet"
    if "mobile" in value or "android" in value or "iphone" in value:
        return "mobile"
    if value:
        return "desktop"
    return "unknown"


def _is_bot(ua: str) -> bool:
    value = (ua or "").lower()
    return any(marker in value for marker in _BOT_MARKERS)


def _visitor_key(ip: str, ua: str, stat_date: str) -> str:
    raw = f"{ip}\n{ua}\n{stat_date}\n{_SALT}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _referer_host(request) -> str:
    value = request.headers.get("referer") or ""
    if not value:
        return ""
    try:
        return (urlparse(value).hostname or "")[:128]
    except ValueError:
        return ""


def _route_key(path: str) -> str | None:
    """Return the normalized route key, or None when the request is ignored."""
    if path in _API_ROUTES:
        return _API_ROUTES[path]
    if path.startswith("/api/"):
        return None
    if path.startswith(_STATIC_PREFIXES):
        return None
    if path == "/index.html":
        return "page:/"
    normalized = path.rstrip("/") or "/"
    # Files with an extension are static assets served from dist.
    if "." in normalized.rsplit("/", 1)[-1]:
        return None
    if normalized in _PUBLIC_PAGES:
        return f"page:{normalized}"
    # Unknown paths fall back to index.html (SPA route) and are kept as-is.
    return f"page:{normalized}"[:64]


def _get_queue() -> "queue.Queue[dict]":
    global _queue, _worker
    if _queue is not None:
        return _queue
    with _start_lock:
        if _queue is None:
            _queue = queue.Queue(maxsize=max(100, config.ACCESS_LOG_QUEUE_SIZE))
        if _worker is None:
            _worker = threading.Thread(
                target=_run, name="access-log-writer", daemon=True
            )
            _worker.start()
        return _queue


def _run() -> None:
    while True:
        batch: list[dict] = []
        deadline = time.monotonic() + max(0.2, config.ACCESS_LOG_FLUSH_SECONDS)
        while len(batch) < max(1, config.ACCESS_LOG_BATCH_SIZE):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                batch.append(_queue.get(timeout=remaining))
            except queue.Empty:
                break
        if batch:
            _flush(batch)


def _merge(batch: list[dict]) -> list[dict]:
    merged: dict[tuple, dict] = {}
    for event in batch:
        key = (
            event["stat_date"],
            event["visitor_key"],
            event["route_key"],
            event["status_code"],
        )
        row = merged.get(key)
        if row is None:
            merged[key] = dict(event)
            continue
        row["hit_count"] += event["hit_count"]
        row["duration_sum"] += event["duration_sum"]
        if event["first_at"] < row["first_at"]:
            row["first_at"] = event["first_at"]
        if event["last_at"] > row["last_at"]:
            row["last_at"] = event["last_at"]
        row["path"] = event["path"]
        row["referer_host"] = event["referer_host"]
        row["ip"] = event["ip"]
        row["user_agent"] = event["user_agent"]
        row["device_type"] = event["device_type"]
        row["is_bot"] = event["is_bot"]
        row["last_request_id"] = event["last_request_id"]
    return list(merged.values())


def _upsert(db, rows: list[dict]) -> None:
    dialect = db.get_bind().dialect.name
    if dialect == "mysql":
        stmt = mysql_insert(AccessLog).values(rows)
        stmt = stmt.on_duplicate_key_update(
            hit_count=AccessLog.hit_count + stmt.inserted.hit_count,
            duration_sum=AccessLog.duration_sum + stmt.inserted.duration_sum,
            first_at=func.least(AccessLog.first_at, stmt.inserted.first_at),
            last_at=stmt.inserted.last_at,
            path=stmt.inserted.path,
            referer_host=stmt.inserted.referer_host,
            ip=stmt.inserted.ip,
            user_agent=stmt.inserted.user_agent,
            device_type=stmt.inserted.device_type,
            is_bot=stmt.inserted.is_bot,
            last_request_id=stmt.inserted.last_request_id,
        )
        db.execute(stmt)
        return
    if dialect == "sqlite":
        stmt = sqlite_insert(AccessLog).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["stat_date", "visitor_key", "route_key", "status_code"],
            set_={
                "hit_count": AccessLog.hit_count + stmt.excluded.hit_count,
                "duration_sum": AccessLog.duration_sum + stmt.excluded.duration_sum,
                "first_at": func.min(AccessLog.first_at, stmt.excluded.first_at),
                "last_at": stmt.excluded.last_at,
                "path": stmt.excluded.path,
                "referer_host": stmt.excluded.referer_host,
                "ip": stmt.excluded.ip,
                "user_agent": stmt.excluded.user_agent,
                "device_type": stmt.excluded.device_type,
                "is_bot": stmt.excluded.is_bot,
                "last_request_id": stmt.excluded.last_request_id,
            },
        )
        db.execute(stmt)
        return
    for row in rows:
        db.add(AccessLog(**row))


def _flush(batch: list[dict]) -> None:
    rows = _merge(batch)
    if not rows:
        return
    db = SessionLocal()
    try:
        _upsert(db, rows)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - traffic logging must never break the app
        db.rollback()
        print(f"[access-log] 写入 {len(rows)} 条聚合行失败，本批丢弃：{type(exc).__name__}: {exc}")
    finally:
        db.close()


def record_request(request, status_code: int, duration_ms: int) -> None:
    """Queue one event for a guest request. Never raises, never blocks."""
    if not config.ACCESS_LOG_ENABLED:
        return
    try:
        if request.method != "GET":
            return
        path = request.url.path or "/"
        route_key = _route_key(path)
        if route_key is None:
            return
        if request.cookies.get(COOKIE_NAME) and not getattr(request.state, "is_guest", False):
            return

        ua = (request.headers.get("user-agent") or "")[:255]
        ip = client_ip(request)
        stamp = now_str()
        stat_date = now().date().isoformat()
        event = {
            "stat_date": stat_date,
            "visitor_key": _visitor_key(ip, ua, stat_date),
            "user_id": None,
            "route_key": route_key,
            "method": "GET",
            "path": path[:255],
            "referer_host": _referer_host(request),
            "status_code": int(status_code or 0),
            "hit_count": 1,
            "duration_sum": max(0, int(duration_ms or 0)),
            "first_at": stamp,
            "last_at": stamp,
            "ip": mask_ip(ip)[:45],
            "user_agent": ua,
            "device_type": _device_type(ua),
            "is_bot": 1 if _is_bot(ua) else 0,
            "last_request_id": request_id(request)[:36],
            "created_at": stamp,
        }
        target = _get_queue()
        try:
            target.put_nowait(event)
        except queue.Full:
            global _dropped
            with _dropped_lock:
                _dropped += 1
                dropped = _dropped
            if dropped == 1 or dropped % 1000 == 0:
                print(f"[access-log] 队列已满，已丢弃 {dropped} 条访客事件")
    except Exception:  # noqa: BLE001 - logging is best effort
        return


def shutdown() -> None:
    """Flush whatever is still queued when the app stops."""
    if _queue is None:
        return
    batch: list[dict] = []
    while len(batch) < max(1, config.ACCESS_LOG_BATCH_SIZE) * 10:
        try:
            batch.append(_queue.get_nowait())
        except queue.Empty:
            break
    if batch:
        _flush(batch)
