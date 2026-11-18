# -*- coding: utf-8 -*-
"""Login and operation audit helpers.

The log tables are append-only from the application's point of view. Retention
cleanup is a separate maintenance script that only deletes expired rows; IP
masking is applied when reading, never by rewriting historical rows.
"""
import json
import uuid

from fastapi import Request
from sqlalchemy.orm import Session

from ..models import AuditLog, LoginLog, User
from ..timeutil import now_str


def client_ip(request: Request) -> str:
    """Return the direct peer address.

    A reverse proxy should set X-Forwarded-For only when the app is configured
    to trust it; otherwise using the header blindly lets clients spoof IPs.
    """
    return (request.client.host if request.client else "") or ""


def request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", "")
    if value:
        return value
    value = request.headers.get("x-request-id", "")
    return value[:36] if value else uuid.uuid4().hex


def _device_type(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    if "ipad" in ua or "tablet" in ua:
        return "tablet"
    if "mobile" in ua or "android" in ua or "iphone" in ua:
        return "mobile"
    if ua:
        return "desktop"
    return "unknown"


def log_login(
    db: Session,
    request: Request,
    username: str,
    user: User | None,
    success: bool,
    reason: str = "",
) -> None:
    """Best-effort login log; never break authentication on logging failure."""
    ua = (request.headers.get("user-agent") or "")[:255]
    try:
        db.add(
            LoginLog(
                user_id=user.id if user else None,
                username_attempt=(username or "")[:64],
                success=1 if success else 0,
                failure_reason=reason[:64],
                ip=client_ip(request)[:45],
                user_agent=ua,
                device_type=_device_type(ua),
                request_id=request_id(request),
                created_at=now_str(),
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001 - logging must not block login
        db.rollback()


def log_audit(
    db: Session,
    actor: User | None,
    action: str,
    target_type: str = "",
    target_id: int | None = None,
    target_user_id: int | None = None,
    detail: dict | None = None,
    request: Request | None = None,
    commit: bool = False,
) -> None:
    """Add an operation log.

    Sensitive actions pass commit=False and commit the log in the same
    transaction as the business change.
    """
    ua = ((request.headers.get("user-agent") if request else "") or "")[:255]
    db.add(
        AuditLog(
            actor_id=actor.id if actor else None,
            actor_role=(actor.role if actor else "")[:16],
            action=action[:64],
            target_type=target_type[:32],
            target_id=target_id,
            target_user_id=target_user_id,
            detail=json.dumps(detail or {}, ensure_ascii=False),
            ip=(client_ip(request) if request else "")[:45],
            user_agent=ua,
            request_id=(request_id(request) if request else ""),
            created_at=now_str(),
        )
    )
    if commit:
        db.commit()


def mask_ip(ip: str) -> str:
    """Mask an IP for display; IPv4 keeps /24, IPv6 keeps /48."""
    value = (ip or "").strip()
    if not value:
        return ""
    if ":" in value:
        parts = value.split(":")
        return ":".join(parts[:3]) + "::*"
    parts = value.split(".")
    if len(parts) == 4:
        return ".".join(parts[:3] + ["*"])
    return "*"
