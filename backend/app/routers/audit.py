# -*- coding: utf-8 -*-
"""Read-only audit query endpoints with dynamic IP masking.

Log tables are append-only. Masking is applied when rows are serialized so
historical records are never rewritten; admins see the full address for
recent rows only.
"""
import csv
import io
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_admin, require_staff
from ..models import AccessLog, AuditLog, LoginLog, StudentProfile, User
from ..services.audit import log_audit, mask_ip
from ..timeutil import now

router = APIRouter(tags=["audit"])

_MAX_LIMIT = 200
_DEFAULT_LIMIT = 50
_MAX_SPAN = timedelta(days=90)
_MASK_AFTER = timedelta(days=90)


def _mask_cutoff() -> str:
    return (now().replace(tzinfo=None) - _MASK_AFTER).strftime("%Y-%m-%d %H:%M:%S")


def _bounds(date_from: str | None, date_to: str | None) -> tuple[str, str]:
    try:
        end = (
            datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1) - timedelta(seconds=1)
            if date_to
            else now().replace(tzinfo=None)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="结束日期格式应为 YYYY-MM-DD") from exc
    try:
        start = (
            datetime.strptime(date_from, "%Y-%m-%d")
            if date_from
            else end - timedelta(days=7)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="开始日期格式应为 YYYY-MM-DD") from exc
    if start > end:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    if end - start > _MAX_SPAN:
        raise HTTPException(status_code=400, detail="查询范围不能超过 90 天")
    return start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")


def _limit(value: int) -> int:
    return max(1, min(int(value or _DEFAULT_LIMIT), _MAX_LIMIT))


def _cursor_filter(model, cursor: str | None):
    if not cursor:
        return None
    created, _, row_id = cursor.rpartition("|")
    if not created or not row_id.isdigit():
        raise HTTPException(status_code=400, detail="无效的分页游标")
    return or_(
        model.created_at < created,
        and_(model.created_at == created, model.id < int(row_id)),
    )


def _next_cursor(row) -> str:
    return f"{row.created_at}|{row.id}"


def _parse_detail(raw: str) -> dict:
    try:
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _display_ip(row_ip: str, created_at: str, is_admin: bool) -> str:
    if not is_admin:
        return mask_ip(row_ip)
    return row_ip if created_at >= _mask_cutoff() else mask_ip(row_ip)


def _login_out(row: LoginLog, is_admin: bool) -> dict:
    return {
        "id": row.id,
        "user_id": row.user_id,
        "username_attempt": row.username_attempt,
        "success": bool(row.success),
        "failure_reason": row.failure_reason or "",
        "ip": _display_ip(row.ip, row.created_at, is_admin),
        "user_agent": row.user_agent or "",
        "device_type": row.device_type or "unknown",
        "request_id": row.request_id or "",
        "created_at": row.created_at,
    }


def _audit_out(row: AuditLog, is_admin: bool, actor_name: str = "") -> dict:
    return {
        "id": row.id,
        "actor_id": row.actor_id,
        "actor_name": actor_name,
        "actor_role": row.actor_role or "",
        "action": row.action,
        "target_type": row.target_type or "",
        "target_id": row.target_id,
        "target_user_id": row.target_user_id,
        "detail": _parse_detail(row.detail),
        "ip": _display_ip(row.ip, row.created_at, is_admin),
        "user_agent": row.user_agent or "",
        "request_id": row.request_id or "",
        "created_at": row.created_at,
    }


def _actor_names(db: Session, rows: list[AuditLog]) -> dict[int, str]:
    ids = {row.actor_id for row in rows if row.actor_id}
    if not ids:
        return {}
    return {
        user.id: user.username
        for user in db.query(User).filter(User.id.in_(ids)).all()
    }


def _my_student_ids(db: Session, teacher_id: int) -> list[int]:
    return [
        row[0]
        for row in db.query(StudentProfile.user_id)
        .filter(StudentProfile.teacher_id == teacher_id)
        .all()
    ]


def _query_audit(
    db: Session,
    *,
    actor_id: int | None,
    action: str | None,
    target_user_id: int | None,
    start: str,
    end: str,
    cursor: str | None,
    limit: int,
    teacher: User | None = None,
):
    query = db.query(AuditLog).filter(
        AuditLog.created_at >= start,
        AuditLog.created_at <= end,
    )
    if teacher is not None:
        student_ids = _my_student_ids(db, teacher.id)
        scope = [AuditLog.actor_id == teacher.id]
        if student_ids:
            scope.append(AuditLog.target_user_id.in_(student_ids))
        query = query.filter(or_(*scope))
    if actor_id:
        query = query.filter(AuditLog.actor_id == actor_id)
    if action:
        query = query.filter(AuditLog.action == action)
    if target_user_id:
        query = query.filter(AuditLog.target_user_id == target_user_id)
    cursor_condition = _cursor_filter(AuditLog, cursor)
    if cursor_condition is not None:
        query = query.filter(cursor_condition)
    rows = (
        query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit + 1)
        .all()
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    return rows, has_more


@router.get("/api/admin/login-logs")
def admin_login_logs(
    user_id: int | None = None,
    username: str | None = None,
    success: bool | None = None,
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = _DEFAULT_LIMIT,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    start, end = _bounds(date_from, date_to)
    limit = _limit(limit)
    query = db.query(LoginLog).filter(
        LoginLog.created_at >= start,
        LoginLog.created_at <= end,
    )
    if user_id:
        query = query.filter(LoginLog.user_id == user_id)
    if username:
        query = query.filter(LoginLog.username_attempt.like(f"%{username.strip()}%"))
    if success is not None:
        query = query.filter(LoginLog.success == (1 if success else 0))
    cursor_condition = _cursor_filter(LoginLog, cursor)
    if cursor_condition is not None:
        query = query.filter(cursor_condition)
    rows = (
        query.order_by(LoginLog.created_at.desc(), LoginLog.id.desc())
        .limit(limit + 1)
        .all()
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [_login_out(row, True) for row in rows],
        "next_cursor": _next_cursor(rows[-1]) if has_more and rows else "",
        "limit": limit,
    }


@router.get("/api/admin/audit-logs")
def admin_audit_logs(
    actor_id: int | None = None,
    action: str | None = None,
    target_user_id: int | None = None,
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = _DEFAULT_LIMIT,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    start, end = _bounds(date_from, date_to)
    limit = _limit(limit)
    rows, has_more = _query_audit(
        db,
        actor_id=actor_id,
        action=action,
        target_user_id=target_user_id,
        start=start,
        end=end,
        cursor=cursor,
        limit=limit,
    )
    names = _actor_names(db, rows)
    return {
        "items": [
            _audit_out(row, True, names.get(row.actor_id, "")) for row in rows
        ],
        "next_cursor": _next_cursor(rows[-1]) if has_more and rows else "",
        "limit": limit,
    }


@router.get("/api/teacher/audit-logs")
def teacher_audit_logs(
    student_id: int | None = None,
    action: str | None = None,
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = _DEFAULT_LIMIT,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    start, end = _bounds(date_from, date_to)
    limit = _limit(limit)
    if staff.role == "admin":
        query_teacher = None
        target = student_id
    else:
        query_teacher = staff
        target = student_id
        if student_id:
            profile = db.get(StudentProfile, student_id)
            if not profile or profile.teacher_id != staff.id:
                raise HTTPException(status_code=403, detail="无权查看该学生的审计记录")
    rows, has_more = _query_audit(
        db,
        actor_id=None,
        action=action,
        target_user_id=target,
        start=start,
        end=end,
        cursor=cursor,
        limit=limit,
        teacher=query_teacher,
    )
    names = _actor_names(db, rows)
    is_admin = staff.role == "admin"
    return {
        "items": [
            _audit_out(row, is_admin, names.get(row.actor_id, "")) for row in rows
        ],
        "next_cursor": _next_cursor(rows[-1]) if has_more and rows else "",
        "limit": limit,
    }


@router.get("/api/admin/audit-logs/export")
def export_audit_logs(
    request: Request,
    actor_id: int | None = None,
    action: str | None = None,
    target_user_id: int | None = None,
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    start, end = _bounds(date_from, date_to)
    rows, _ = _query_audit(
        db,
        actor_id=actor_id,
        action=action,
        target_user_id=target_user_id,
        start=start,
        end=end,
        cursor=None,
        limit=10000,
    )
    names = _actor_names(db, rows)
    log_audit(
        db,
        admin,
        "audit.export",
        "audit_log",
        None,
        None,
        {"count": len(rows), "from": start, "to": end},
        request,
    )
    db.commit()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["id", "created_at", "actor_id", "actor_name", "actor_role", "action",
         "target_type", "target_id", "target_user_id", "ip", "detail"]
    )
    for row in rows:
        writer.writerow(
            [
                row.id,
                row.created_at,
                row.actor_id or "",
                names.get(row.actor_id, ""),
                row.actor_role or "",
                row.action,
                row.target_type or "",
                row.target_id or "",
                row.target_user_id or "",
                _display_ip(row.ip, row.created_at, True),
                json.dumps(_parse_detail(row.detail), ensure_ascii=False),
            ]
        )
    content = "\ufeff" + buffer.getvalue()
    filename = f"audit-logs-{now().strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/admin/audit-logs/actions")
def audit_actions(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    rows = db.query(AuditLog.action, func.count(AuditLog.id)).group_by(AuditLog.action).all()
    return {"items": [{"action": row[0], "count": int(row[1] or 0)} for row in rows]}


def _access_bounds(date_from: str | None, date_to: str | None) -> tuple[str, str]:
    """Return inclusive stat_date bounds (YYYY-MM-DD) capped at 90 days."""
    try:
        end = (
            datetime.strptime(date_to, "%Y-%m-%d").date()
            if date_to
            else now().date()
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="结束日期格式应为 YYYY-MM-DD") from exc
    try:
        start = (
            datetime.strptime(date_from, "%Y-%m-%d").date()
            if date_from
            else end - timedelta(days=6)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="开始日期格式应为 YYYY-MM-DD") from exc
    if start > end:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    if (end - start).days > 90:
        raise HTTPException(status_code=400, detail="查询范围不能超过 90 天")
    return start.isoformat(), end.isoformat()


def _access_cursor_filter(cursor: str | None):
    if not cursor:
        return None
    stamp, _, row_id = cursor.rpartition("|")
    if not stamp or not row_id.isdigit():
        raise HTTPException(status_code=400, detail="无效的分页游标")
    return or_(
        AccessLog.last_at < stamp,
        and_(AccessLog.last_at == stamp, AccessLog.id < int(row_id)),
    )


def _access_out(row: AccessLog) -> dict:
    hits = row.hit_count or 0
    return {
        "id": row.id,
        "stat_date": row.stat_date,
        "visitor_key": row.visitor_key or "",
        "route_key": row.route_key,
        "method": row.method or "GET",
        "path": row.path or "",
        "referer_host": row.referer_host or "",
        "status_code": row.status_code,
        "hit_count": hits,
        "avg_duration_ms": round((row.duration_sum or 0) / hits) if hits else 0,
        "first_at": row.first_at or "",
        "last_at": row.last_at or "",
        "ip": row.ip or "",
        "device_type": row.device_type or "unknown",
        "is_bot": bool(row.is_bot),
        "last_request_id": row.last_request_id or "",
    }


@router.get("/api/admin/access-logs")
def admin_access_logs(
    route: str | None = None,
    status: int | None = None,
    device: str | None = None,
    include_bots: bool = False,
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = _DEFAULT_LIMIT,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    start, end = _access_bounds(date_from, date_to)
    limit = _limit(limit)
    query = db.query(AccessLog).filter(
        AccessLog.stat_date >= start,
        AccessLog.stat_date <= end,
    )
    if route:
        query = query.filter(AccessLog.route_key == route)
    if status:
        query = query.filter(AccessLog.status_code == status)
    if device:
        query = query.filter(AccessLog.device_type == device)
    if not include_bots:
        query = query.filter(AccessLog.is_bot == 0)
    cursor_condition = _access_cursor_filter(cursor)
    if cursor_condition is not None:
        query = query.filter(cursor_condition)
    rows = (
        query.order_by(AccessLog.last_at.desc(), AccessLog.id.desc())
        .limit(limit + 1)
        .all()
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [_access_out(row) for row in rows],
        "next_cursor": (
            f"{rows[-1].last_at}|{rows[-1].id}" if has_more and rows else ""
        ),
        "limit": limit,
    }


@router.get("/api/admin/access-logs/routes")
def admin_access_routes(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    cutoff = (now().date() - timedelta(days=89)).isoformat()
    rows = (
        db.query(AccessLog.route_key)
        .filter(AccessLog.stat_date >= cutoff)
        .distinct()
        .order_by(AccessLog.route_key)
        .all()
    )
    return {"items": [row[0] for row in rows if row[0]]}
