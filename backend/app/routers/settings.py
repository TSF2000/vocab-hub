# -*- coding: utf-8 -*-
"""Admin-only local model endpoint settings.

The database row is an override on top of the .env default. Saving or
resetting takes effect on the next model call (no restart); other instances
converge within the service's cache TTL.
"""
import ipaddress
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..deps import require_admin
from ..models import AppSetting, User
from ..schemas import LocalLlmSettingsIn, LocalLlmTestIn
from ..services import llm_settings
from ..services.audit import log_audit
from ..timeutil import now_str

router = APIRouter(prefix="/api/admin/settings", tags=["settings"])

_MAX_URL_LEN = 200
_MAX_MODEL_LEN = 128
_ENDPOINT_SUFFIXES = ("/chat/completions", "/completions", "/models")
_MAX_BODY = 1024 * 1024
_KEYS = (llm_settings.KEY_BASE_URL, llm_settings.KEY_MODEL)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so a bad address cannot bounce the probe elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _http_json(url: str, payload=None, timeout: float = 5.0):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "vocab-hub/1.0"},
        method="POST" if payload is not None else "GET",
    )
    with _OPENER.open(request, timeout=timeout) as resp:
        body = resp.read(_MAX_BODY)
    return json.loads(body.decode("utf-8", "ignore"))


def _host_allowed(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True  # domain name: DNS resolution happens during the probe
    if ip.is_unspecified or ip.is_multicast:
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip == ipaddress.IPv4Address(
        "255.255.255.255"
    ):
        return False
    return str(ip) != "169.254.169.254"


def _normalize_base_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise HTTPException(status_code=400, detail="请填写模型服务地址")
    if len(value) > _MAX_URL_LEN:
        raise HTTPException(
            status_code=400, detail=f"地址长度不能超过 {_MAX_URL_LEN} 个字符"
        )
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="地址格式或端口不正确") from exc

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="只支持 http:// 或 https:// 地址")
    if parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="地址中不能包含账号或密码")
    if parsed.query or parsed.fragment:
        raise HTTPException(status_code=400, detail="地址中不能包含查询参数或锚点")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise HTTPException(status_code=400, detail="地址缺少主机名")
    if not _host_allowed(host):
        raise HTTPException(
            status_code=400, detail="该地址不允许配置（广播、组播或云元数据地址）"
        )

    path = (parsed.path or "").rstrip("/")
    for suffix in _ENDPOINT_SUFFIXES:
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    if path and not path.startswith("/"):
        raise HTTPException(status_code=400, detail="地址路径格式不正确")

    host_part = f"[{host}]" if ":" in host else host
    default_port = 80 if scheme == "http" else 443
    port_part = "" if port in (None, default_port) else f":{port}"
    return f"{scheme}://{host_part}{port_part}{path}"


def _error_text(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 404:
            return "HTTP 404：该地址不是 OpenAI 兼容服务根路径（通常应以 /v1 结尾）"
        if exc.code in (401, 403):
            return f"HTTP {exc.code}：服务拒绝访问（该服务需要鉴权）"
        if 300 <= exc.code < 400:
            return f"HTTP {exc.code}：服务返回重定向，已拒绝跟随"
        return f"HTTP {exc.code}：服务返回错误"
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "连接超时"
        if isinstance(reason, socket.gaierror):
            return "域名解析失败"
        if isinstance(reason, ConnectionRefusedError):
            return "连接被拒绝（服务未启动或端口不正确）"
        if isinstance(reason, OSError) and reason.strerror:
            return f"连接失败：{reason.strerror}"
        return f"连接失败：{reason}"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "连接超时"
    if isinstance(exc, json.JSONDecodeError):
        return "返回内容不是 JSON，可能不是 OpenAI 兼容服务"
    return f"请求失败：{type(exc).__name__}"


def _probe(base_url: str, model: str, deep: bool = False) -> dict:
    started = time.monotonic()
    result = {
        "ok": False,
        "latency_ms": 0,
        "models": [],
        "model": model or "",
        "warning": "",
        "error": "",
        "checked_at": now_str(),
    }

    try:
        data = _http_json(f"{base_url}/models", timeout=5)
    except Exception as exc:  # noqa: BLE001 - reported to the administrator
        result["latency_ms"] = int((time.monotonic() - started) * 1000)
        result["error"] = _error_text(exc)
        return result

    models = data.get("data") if isinstance(data, dict) else None
    if not isinstance(models, list):
        result["latency_ms"] = int((time.monotonic() - started) * 1000)
        result["error"] = "返回内容不是 OpenAI 兼容格式（缺少 data 数组）"
        return result

    ids = [
        m.get("id")
        for m in models
        if isinstance(m, dict)
        and m.get("id")
        and "embed" not in str(m["id"]).lower()
    ]
    result["ok"] = True
    result["models"] = ids[:20]
    result["latency_ms"] = int((time.monotonic() - started) * 1000)
    if not ids:
        result["warning"] = "服务可达，但当前没有已加载的模型"
    elif model and model not in ids:
        result["warning"] = "该模型当前未加载，调用时可能失败"

    if not deep:
        return result

    target = model or (ids[0] if ids else "")
    if not target:
        result["ok"] = False
        result["error"] = "没有可用于测试的模型"
        return result
    payload = {
        "model": target,
        "messages": [{"role": "user", "content": "ping"}],
        "temperature": 0,
        "max_tokens": 4,
        "stream": False,
    }
    try:
        reply = _http_json(f"{base_url}/chat/completions", payload, timeout=30)
    except Exception as exc:  # noqa: BLE001 - reported to the administrator
        result["ok"] = False
        result["error"] = "模型调用失败：" + _error_text(exc)
        return result

    choices = (reply or {}).get("choices") or []
    content = ((choices[0] or {}).get("message") or {}).get("content") if choices else ""
    if not str(content or "").strip():
        result["ok"] = False
        result["error"] = "模型调用未返回内容"
    result["model"] = target
    result["latency_ms"] = int((time.monotonic() - started) * 1000)
    return result


def _ensure_editable() -> None:
    if config.LOCAL_LLM_LOCK and config.LOCAL_LLM_BASE_URL_ENV:
        raise HTTPException(
            status_code=403,
            detail="模型地址已由环境变量 VOCAB_LOCAL_LLM_BASE_URL 锁定，无法在此修改",
        )


def _enrich(snap: dict, db: Session) -> dict:
    """Attach the display name of the administrator who saved the value."""
    name = ""
    if snap.get("updated_by"):
        user = db.get(User, snap["updated_by"])
        name = user.username if user else ""
    snap["updated_by_name"] = name
    return snap


def _upsert(db: Session, key: str, value: str, admin_id: int) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(
            AppSetting(
                setting_key=key,
                setting_value=value,
                updated_by=admin_id,
                updated_at=now_str(),
            )
        )
        return
    row.setting_value = value
    row.updated_by = admin_id
    row.updated_at = now_str()


@router.get("/local-llm")
def get_local_llm(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    return _enrich(llm_settings.snapshot(force=True), db)


@router.put("/local-llm")
def save_local_llm(
    payload: LocalLlmSettingsIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    _ensure_editable()
    base_url = _normalize_base_url(payload.base_url)
    model = (payload.model or "").strip()
    if len(model) > _MAX_MODEL_LEN:
        raise HTTPException(
            status_code=400, detail=f"模型名称不能超过 {_MAX_MODEL_LEN} 个字符"
        )

    old = llm_settings.snapshot(force=True)
    _upsert(db, llm_settings.KEY_BASE_URL, base_url, admin.id)
    _upsert(db, llm_settings.KEY_MODEL, model, admin.id)
    log_audit(
        db,
        admin,
        "settings.local_llm.update",
        "setting",
        None,
        None,
        {
            "old": {"base_url": old["base_url"], "model": old["model"]},
            "new": {"base_url": base_url, "model": model},
            "source": "db",
        },
        request,
    )
    db.commit()
    llm_settings.invalidate()
    return _enrich(llm_settings.snapshot(force=True), db)


@router.post("/local-llm/test")
def test_local_llm(
    payload: LocalLlmTestIn,
    _admin: User = Depends(require_admin),
):
    if (payload.base_url or "").strip():
        base_url = _normalize_base_url(payload.base_url)
        model = (payload.model or "").strip()
    else:
        snap = llm_settings.snapshot(force=True)
        base_url = snap["base_url"]
        model = (payload.model or "").strip() or snap["model"]
    return _probe(base_url, model, bool(payload.deep))


@router.post("/local-llm/reset")
def reset_local_llm(
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    _ensure_editable()
    old = llm_settings.snapshot(force=True)
    deleted = (
        db.query(AppSetting)
        .filter(AppSetting.setting_key.in_(_KEYS))
        .delete(synchronize_session=False)
    )
    if deleted:
        log_audit(
            db,
            admin,
            "settings.local_llm.reset",
            "setting",
            None,
            None,
            {
                "old": {"base_url": old["base_url"], "model": old["model"]},
                "default": {
                    "base_url": llm_settings.default_base_url(),
                    "model": config.LOCAL_LLM_MODEL,
                },
                "default_source": llm_settings.default_source(),
            },
            request,
        )
    db.commit()
    llm_settings.invalidate()
    snap = _enrich(llm_settings.snapshot(force=True), db)
    snap["test"] = _probe(snap["base_url"], snap["model"])
    return snap
