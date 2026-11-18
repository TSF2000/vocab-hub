# -*- coding: utf-8 -*-
"""Lesson scheduling for teachers, admins and students.

Times are stored as naive Asia/Shanghai datetimes and returned as ISO 8601
with an explicit +08:00 offset.
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_staff, require_user
from ..models import (
    Assignment,
    Lesson,
    LessonChange,
    PracticeSession,
    StudentProfile,
    User,
)
from ..schemas import LessonCreateIn, LessonUpdateIn, MakeupCreateIn
from ..services.audit import log_audit
from ..timeutil import APP_TZ, now

router = APIRouter(tags=["lessons"])

_MAX_DURATION = timedelta(hours=4)
_STATUSES = ("scheduled", "completed", "leave", "cancelled")
_TYPES = ("regular", "makeup", "trial")
_CHANGE_BY_STATUS = {
    "leave": "leave",
    "cancelled": "cancel",
    "completed": "complete",
}


def _aware(dt: datetime | None):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=APP_TZ)
    return dt.astimezone(APP_TZ)


def _iso(dt: datetime | None) -> str:
    value = _aware(dt)
    return value.isoformat() if value else ""


def _parse_dt(value: str | None, label: str) -> datetime:
    raw = (value or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail=f"{label}不能为空")
    parsed = None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        raise HTTPException(status_code=400, detail=f"{label}格式不正确，应为 ISO 8601")
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(APP_TZ).replace(tzinfo=None)
    return parsed


def _range(value: str | None, label: str) -> datetime:
    raw = (value or "").strip()
    try:
        return datetime.strptime(raw, "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{label}格式应为 YYYY-MM-DD") from exc


def _validate_span(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")
    if ends_at - starts_at > _MAX_DURATION:
        raise HTTPException(status_code=400, detail="单节课时长不能超过 4 小时")


def _profile_for(db: Session, staff: User, student_id: int) -> StudentProfile:
    profile = db.get(StudentProfile, student_id)
    if not profile:
        raise HTTPException(status_code=404, detail="学生不存在")
    if staff.role != "admin" and profile.teacher_id != staff.id:
        raise HTTPException(status_code=403, detail="无权访问该学生")
    return profile


def _lesson_for(db: Session, staff: User, lesson_id: int) -> Lesson:
    lesson = db.get(Lesson, lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="课程不存在")
    if staff.role != "admin" and lesson.teacher_id != staff.id:
        raise HTTPException(status_code=403, detail="无权访问该课程")
    return lesson


def _lock_users(db: Session, ids: set[int]) -> None:
    """Serialize scheduling for the same teacher/student.

    Locking both rows in ascending id order keeps concurrent transactions
    from deadlocking when they touch overlapping students.
    """
    ids = {value for value in ids if value}
    if not ids:
        return
    db.query(User.id).filter(User.id.in_(sorted(ids))).order_by(User.id).with_for_update().all()


def _conflict(
    db: Session,
    teacher_id: int,
    student_id: int,
    starts_at: datetime,
    ends_at: datetime,
    exclude_id: int | None = None,
) -> Lesson | None:
    query = db.query(Lesson).filter(
        Lesson.status.in_(("scheduled", "completed")),
        Lesson.starts_at < ends_at,
        Lesson.ends_at > starts_at,
    )
    if exclude_id:
        query = query.filter(Lesson.id != exclude_id)
    row = query.filter(Lesson.teacher_id == teacher_id).first()
    if row:
        return row
    return query.filter(Lesson.student_id == student_id).first()


def _assert_no_conflict(
    db: Session,
    teacher_id: int,
    student_id: int,
    starts_at: datetime,
    ends_at: datetime,
    exclude_id: int | None = None,
) -> None:
    row = _conflict(db, teacher_id, student_id, starts_at, ends_at, exclude_id)
    if not row:
        return
    names = {
        profile.user_id: profile.display_name
        for profile in db.query(StudentProfile)
        .filter(StudentProfile.user_id.in_((row.student_id, student_id)))
        .all()
    }
    raise HTTPException(
        status_code=409,
        detail={
            "message": "该时段与已有课程冲突",
            "lesson_id": row.id,
            "student_id": row.student_id,
            "student_name": names.get(row.student_id, ""),
            "starts_at": _iso(row.starts_at),
            "ends_at": _iso(row.ends_at),
        },
    )


def _student_names(db: Session, ids: set[int]) -> dict[int, str]:
    ids = {value for value in ids if value}
    if not ids:
        return {}
    return {
        profile.user_id: profile.display_name or f"学生 #{profile.user_id}"
        for profile in db.query(StudentProfile).filter(StudentProfile.user_id.in_(ids)).all()
    }


def _assignment_counts(db: Session, ids: list[int]) -> dict[int, int]:
    if not ids:
        return {}
    rows = (
        db.query(Assignment.lesson_id, func.count(Assignment.id))
        .filter(Assignment.lesson_id.in_(ids))
        .group_by(Assignment.lesson_id)
        .all()
    )
    return {row[0]: int(row[1] or 0) for row in rows}


def _lesson_out(lesson: Lesson, student_name: str = "", assignment_count: int = 0) -> dict:
    return {
        "id": lesson.id,
        "teacher_id": lesson.teacher_id,
        "student_id": lesson.student_id,
        "student_name": student_name,
        "starts_at": _iso(lesson.starts_at),
        "ends_at": _iso(lesson.ends_at),
        "status": lesson.status,
        "lesson_type": lesson.lesson_type,
        "original_lesson_id": lesson.original_lesson_id,
        "location": lesson.location or "",
        "note": lesson.note or "",
        "created_by": lesson.created_by,
        "created_at": _iso(lesson.created_at),
        "updated_at": _iso(lesson.updated_at),
        "assignment_count": assignment_count,
    }


def _change_out(change: LessonChange) -> dict:
    return {
        "id": change.id,
        "lesson_id": change.lesson_id,
        "change_type": change.change_type,
        "old_starts_at": _iso(change.old_starts_at),
        "old_ends_at": _iso(change.old_ends_at),
        "new_starts_at": _iso(change.new_starts_at),
        "new_ends_at": _iso(change.new_ends_at),
        "old_status": change.old_status or "",
        "new_status": change.new_status or "",
        "operator_id": change.operator_id,
        "reason": change.reason or "",
        "created_at": _iso(change.created_at),
    }


def _window(db: Session, staff: User, date_from: str | None, date_to: str | None, student_id: int | None):
    start = _range(date_from, "开始日期") if date_from else datetime.combine(now().date(), datetime.min.time())
    end = _range(date_to, "结束日期") if date_to else start + timedelta(days=6)
    if end < start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    if end - start > timedelta(days=62):
        raise HTTPException(status_code=400, detail="查询范围不能超过 62 天")
    if student_id:
        _profile_for(db, staff, student_id)
    query = db.query(Lesson).filter(
        Lesson.starts_at >= start,
        Lesson.starts_at < end + timedelta(days=1),
    )
    if staff.role != "admin":
        query = query.filter(Lesson.teacher_id == staff.id)
    if student_id:
        query = query.filter(Lesson.student_id == student_id)
    rows = query.order_by(Lesson.starts_at, Lesson.id).all()
    names = _student_names(db, {row.student_id for row in rows})
    counts = _assignment_counts(db, [row.id for row in rows])
    return {
        "from": start.date().isoformat(),
        "to": end.date().isoformat(),
        "items": [
            _lesson_out(row, names.get(row.student_id, ""), counts.get(row.id, 0))
            for row in rows
        ],
    }


@router.get("/api/teacher/schedule")
def teacher_schedule(
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    student_id: int | None = None,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    return _window(db, staff, date_from, date_to, student_id)


@router.get("/api/student/schedule")
def student_schedule(
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="仅学生可查看个人课表")
    start = _range(date_from, "开始日期") if date_from else datetime.combine(now().date(), datetime.min.time())
    end = _range(date_to, "结束日期") if date_to else start + timedelta(days=6)
    if end < start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    if end - start > timedelta(days=62):
        raise HTTPException(status_code=400, detail="查询范围不能超过 62 天")
    rows = (
        db.query(Lesson)
        .filter(
            Lesson.student_id == user.id,
            Lesson.starts_at >= start,
            Lesson.starts_at < end + timedelta(days=1),
        )
        .order_by(Lesson.starts_at, Lesson.id)
        .all()
    )
    counts = _assignment_counts(db, [row.id for row in rows])
    return {
        "from": start.date().isoformat(),
        "to": end.date().isoformat(),
        "items": [
            _lesson_out(row, user.username, counts.get(row.id, 0)) for row in rows
        ],
    }


@router.get("/api/teacher/lessons/{lesson_id}")
def lesson_detail(
    lesson_id: int,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    lesson = _lesson_for(db, staff, lesson_id)
    names = _student_names(db, {lesson.student_id})
    changes = (
        db.query(LessonChange)
        .filter(LessonChange.lesson_id == lesson.id)
        .order_by(LessonChange.created_at.desc(), LessonChange.id.desc())
        .all()
    )
    assignments = (
        db.query(Assignment)
        .filter(Assignment.lesson_id == lesson.id)
        .order_by(Assignment.id.desc())
        .all()
    )
    stats = (
        db.query(
            func.count(PracticeSession.id),
            func.coalesce(func.sum(PracticeSession.answered_count), 0),
            func.coalesce(func.sum(PracticeSession.correct_count), 0),
        )
        .filter(PracticeSession.lesson_id == lesson.id)
        .first()
    )
    answered = int(stats[1] or 0) if stats else 0
    correct = int(stats[2] or 0) if stats else 0
    data = _lesson_out(lesson, names.get(lesson.student_id, ""), len(assignments))
    data["changes"] = [_change_out(row) for row in changes]
    data["assignments"] = [
        {
            "id": row.id,
            "title": row.title,
            "status": row.status,
            "target_count": row.target_count,
            "due_at": row.due_at,
            "assigned_at": row.assigned_at,
        }
        for row in assignments
    ]
    data["session_stats"] = {
        "sessions": int(stats[0] or 0) if stats else 0,
        "answered": answered,
        "correct": correct,
        "accuracy": round(correct / answered, 4) if answered else 0,
    }
    return data


@router.post("/api/teacher/lessons", status_code=201)
def create_lesson(
    payload: LessonCreateIn,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    profile = _profile_for(db, staff, payload.student_id)
    lesson_type = payload.lesson_type or "regular"
    if lesson_type not in _TYPES:
        raise HTTPException(status_code=400, detail="课程类型只能是 regular、makeup 或 trial")
    starts_at = _parse_dt(payload.starts_at, "开始时间")
    ends_at = _parse_dt(payload.ends_at, "结束时间")
    _validate_span(starts_at, ends_at)

    _lock_users(db, {profile.teacher_id, profile.user_id})
    _assert_no_conflict(db, profile.teacher_id, profile.user_id, starts_at, ends_at)

    lesson = Lesson(
        teacher_id=profile.teacher_id,
        student_id=profile.user_id,
        starts_at=starts_at,
        ends_at=ends_at,
        status="scheduled",
        lesson_type=lesson_type,
        original_lesson_id=None,
        location=(payload.location or "")[:32],
        note=payload.note or "",
        created_by=staff.id,
        created_at=now(),
        updated_at=now(),
    )
    db.add(lesson)
    db.flush()
    log_audit(
        db,
        staff,
        "lesson.create",
        "lesson",
        lesson.id,
        lesson.student_id,
        {"starts_at": _iso(starts_at), "ends_at": _iso(ends_at), "type": lesson_type},
        request,
    )
    db.commit()
    db.refresh(lesson)
    return _lesson_out(lesson, profile.display_name)


@router.patch("/api/teacher/lessons/{lesson_id}")
def update_lesson(
    lesson_id: int,
    payload: LessonUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    lesson = _lesson_for(db, staff, lesson_id)
    if lesson.status == "completed" and staff.role != "admin":
        raise HTTPException(status_code=403, detail="已完成课程不可由教师修改")
    if payload.status is not None and payload.status not in _STATUSES:
        raise HTTPException(status_code=400, detail="状态只能是 scheduled、completed、leave 或 cancelled")

    old_start, old_end, old_status = lesson.starts_at, lesson.ends_at, lesson.status
    duration = old_end - old_start

    new_start = _parse_dt(payload.starts_at, "开始时间") if payload.starts_at is not None else None
    new_end = _parse_dt(payload.ends_at, "结束时间") if payload.ends_at is not None else None
    if new_start is not None and new_end is None:
        new_end = new_start + duration
    elif new_end is not None and new_start is None:
        new_start = new_end - duration
    if new_start is not None and new_end is not None:
        _validate_span(new_start, new_end)

    stamp = now()
    changed = False

    if new_start is not None and new_end is not None and (new_start != old_start or new_end != old_end):
        _lock_users(db, {lesson.teacher_id, lesson.student_id})
        _assert_no_conflict(db, lesson.teacher_id, lesson.student_id, new_start, new_end, lesson.id)
        lesson.starts_at = new_start
        lesson.ends_at = new_end
        db.add(
            LessonChange(
                lesson_id=lesson.id,
                change_type="reschedule",
                old_starts_at=old_start,
                old_ends_at=old_end,
                new_starts_at=new_start,
                new_ends_at=new_end,
                old_status=old_status,
                new_status=lesson.status,
                operator_id=staff.id,
                reason=(payload.reason or "")[:255],
                created_at=stamp,
            )
        )
        changed = True
        log_audit(
            db,
            staff,
            "lesson.reschedule",
            "lesson",
            lesson.id,
            lesson.student_id,
            {"from": _iso(old_start), "to": _iso(new_start)},
            request,
        )

    if payload.status is not None and payload.status != old_status:
        lesson.status = payload.status
        db.add(
            LessonChange(
                lesson_id=lesson.id,
                change_type=_CHANGE_BY_STATUS.get(payload.status, "note"),
                old_starts_at=lesson.starts_at,
                old_ends_at=lesson.ends_at,
                new_starts_at=lesson.starts_at,
                new_ends_at=lesson.ends_at,
                old_status=old_status,
                new_status=payload.status,
                operator_id=staff.id,
                reason=(payload.reason or "")[:255],
                created_at=stamp,
            )
        )
        changed = True
        log_audit(
            db,
            staff,
            "lesson.status",
            "lesson",
            lesson.id,
            lesson.student_id,
            {"from": old_status, "to": payload.status},
            request,
        )

    note_changed = False
    if payload.location is not None and (payload.location or "")[:32] != (lesson.location or ""):
        lesson.location = (payload.location or "")[:32]
        note_changed = True
    if payload.note is not None and (payload.note or "") != (lesson.note or ""):
        lesson.note = payload.note or ""
        note_changed = True
    if note_changed:
        db.add(
            LessonChange(
                lesson_id=lesson.id,
                change_type="note",
                old_starts_at=lesson.starts_at,
                old_ends_at=lesson.ends_at,
                new_starts_at=lesson.starts_at,
                new_ends_at=lesson.ends_at,
                old_status=lesson.status,
                new_status=lesson.status,
                operator_id=staff.id,
                reason=(payload.reason or "更新备注")[:255],
                created_at=stamp,
            )
        )
        changed = True

    if not changed:
        raise HTTPException(status_code=400, detail="没有需要更新的内容")

    lesson.updated_at = stamp
    db.commit()
    db.refresh(lesson)
    names = _student_names(db, {lesson.student_id})
    return _lesson_out(lesson, names.get(lesson.student_id, ""))


@router.post("/api/teacher/lessons/{lesson_id}/makeup", status_code=201)
def create_makeup(
    lesson_id: int,
    payload: MakeupCreateIn,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    original = _lesson_for(db, staff, lesson_id)
    if original.status not in ("leave", "cancelled"):
        raise HTTPException(status_code=400, detail="只有请假或已取消的课程可以安排补课")
    starts_at = _parse_dt(payload.starts_at, "开始时间")
    ends_at = _parse_dt(payload.ends_at, "结束时间")
    _validate_span(starts_at, ends_at)

    _lock_users(db, {original.teacher_id, original.student_id})
    _assert_no_conflict(db, original.teacher_id, original.student_id, starts_at, ends_at)

    stamp = now()
    lesson = Lesson(
        teacher_id=original.teacher_id,
        student_id=original.student_id,
        starts_at=starts_at,
        ends_at=ends_at,
        status="scheduled",
        lesson_type="makeup",
        original_lesson_id=original.id,
        location=(payload.location or original.location or "")[:32],
        note=payload.note or "",
        created_by=staff.id,
        created_at=stamp,
        updated_at=stamp,
    )
    db.add(lesson)
    db.flush()
    db.add(
        LessonChange(
            lesson_id=lesson.id,
            change_type="makeup_link",
            old_starts_at=None,
            old_ends_at=None,
            new_starts_at=starts_at,
            new_ends_at=ends_at,
            old_status=None,
            new_status="scheduled",
            operator_id=staff.id,
            reason=(payload.reason or f"补课（原课 #{original.id}）")[:255],
            created_at=stamp,
        )
    )
    log_audit(
        db,
        staff,
        "lesson.makeup",
        "lesson",
        lesson.id,
        lesson.student_id,
        {"original_lesson_id": original.id, "starts_at": _iso(starts_at)},
        request,
    )
    db.commit()
    db.refresh(lesson)
    names = _student_names(db, {lesson.student_id})
    return _lesson_out(lesson, names.get(lesson.student_id, ""))


@router.get("/api/teacher/students/{student_id}/lessons")
def student_lessons(
    student_id: int,
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    profile = _profile_for(db, staff, student_id)
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    total = (
        db.query(func.count(Lesson.id)).filter(Lesson.student_id == student_id).scalar() or 0
    )
    rows = (
        db.query(Lesson)
        .filter(Lesson.student_id == student_id)
        .order_by(Lesson.starts_at.desc(), Lesson.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    counts = _assignment_counts(db, [row.id for row in rows])
    return {
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "items": [
            _lesson_out(row, profile.display_name, counts.get(row.id, 0)) for row in rows
        ],
    }
