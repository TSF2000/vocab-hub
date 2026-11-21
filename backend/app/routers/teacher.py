# -*- coding: utf-8 -*-
"""Teacher-scoped student account and overview endpoints."""
import csv
import io
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_staff
from ..models import (
    Assignment,
    AuthToken,
    PracticeQuestion,
    PracticeSession,
    StudentProfile,
    User,
    WordMark,
)
from ..schemas import (
    BulkStudentsIn,
    StudentStatusIn,
    TeacherStudentCreate,
    TeacherStudentUpdate,
    UserOut,
)
from ..services.audit import log_audit
from ..services.auth import INITIAL_PASSWORD, hash_password, now_str
from ..timeutil import now, today_str

router = APIRouter(prefix="/api/teacher", tags=["teacher"])


def _profile_for(db: Session, staff: User, student_id: int) -> StudentProfile:
    profile = db.get(StudentProfile, student_id)
    if not profile:
        raise HTTPException(status_code=404, detail="学生不存在")
    if staff.role != "admin" and profile.teacher_id != staff.id:
        raise HTTPException(status_code=403, detail="无权访问该学生")
    return profile


def _validate_username(db: Session, username: str) -> str:
    username = (username or "").strip()
    if len(username) < 2 or len(username) > 32:
        raise HTTPException(status_code=400, detail="用户名长度需为 2-32 个字符")
    exists = (
        db.query(User.id)
        .filter(func.lower(User.username) == username.lower())
        .first()
    )
    if exists:
        raise HTTPException(status_code=409, detail=f"用户名已存在：{username}")
    return username


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[0-9+\-\s]{6,20}$")
_QQ_RE = re.compile(r"^\d{5,12}$")


def _clean_contacts(qq: str, wechat: str, email: str, phone: str) -> dict:
    """Trim and lightly validate the optional contact fields."""
    qq = (qq or "").strip()[:32]
    wechat = (wechat or "").strip()[:64]
    email = (email or "").strip()[:128]
    phone = (phone or "").strip()[:32]
    if qq and not _QQ_RE.match(qq):
        raise HTTPException(status_code=400, detail="QQ 号需为 5-12 位数字")
    if email and not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="邮箱格式不正确")
    if phone and not _PHONE_RE.match(phone):
        raise HTTPException(status_code=400, detail="电话格式不正确")
    return {"qq": qq, "wechat": wechat, "email": email, "phone": phone}


def _create_student(
    db: Session,
    staff: User,
    username: str,
    display_name: str = "",
    stage_grade: str = "",
    qq: str = "",
    wechat: str = "",
    email: str = "",
    phone: str = "",
) -> User:
    username = _validate_username(db, username)
    contacts = _clean_contacts(qq, wechat, email, phone)
    user = User(
        username=username,
        password_hash=hash_password(INITIAL_PASSWORD),
        role="student",
        status="active",
        must_change_password=1,
        created_by=staff.id,
        created_at=now_str(),
    )
    db.add(user)
    db.flush()
    db.add(
        StudentProfile(
            user_id=user.id,
            teacher_id=staff.id,
            display_name=(display_name or username)[:64],
            stage_grade=(stage_grade or "").strip()[:64],
            timezone="Asia/Shanghai",
            created_at=now_str(),
            updated_at=now_str(),
            **contacts,
        )
    )
    return user


@router.get("/students")
def list_students(
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    query = (
        db.query(User, StudentProfile)
        .join(StudentProfile, StudentProfile.user_id == User.id)
        .filter(User.deleted_at == "", User.role == "student")
    )
    if staff.role != "admin":
        query = query.filter(StudentProfile.teacher_id == staff.id)
    rows = query.order_by(User.id).all()
    ids = [user.id for user, _ in rows]
    week_start = (now() - timedelta(days=7)).strftime("%Y-%m-%d 00:00:00")

    sessions = {}
    if ids:
        summary = (
            db.query(
                PracticeSession.user_id,
                func.count(PracticeSession.id),
                func.coalesce(func.sum(PracticeSession.answered_count), 0),
                func.coalesce(func.sum(PracticeSession.correct_count), 0),
                func.max(PracticeSession.last_activity_at),
            )
            .filter(
                PracticeSession.user_id.in_(ids),
                PracticeSession.started_at >= week_start,
            )
            .group_by(PracticeSession.user_id)
            .all()
        )
        sessions = {row[0]: row for row in summary}

    due = {}
    if ids:
        due_rows = (
            db.query(WordMark.user_id, func.count(WordMark.id))
            .filter(
                WordMark.user_id.in_(ids),
                WordMark.kind == "wrong",
                WordMark.due_at <= now_str(),
            )
            .group_by(WordMark.user_id)
            .all()
        )
        due = {row[0]: row[1] for row in due_rows}

    items = []
    for user, profile in rows:
        row = sessions.get(user.id)
        answered = int(row[2] or 0) if row else 0
        correct = int(row[3] or 0) if row else 0
        items.append(
            {
                "id": user.id,
                "username": user.username,
                "status": user.status,
                "display_name": profile.display_name,
                "stage_grade": profile.stage_grade or "",
                "qq": profile.qq or "",
                "wechat": profile.wechat or "",
                "email": profile.email or "",
                "phone": profile.phone or "",
                "teacher_id": profile.teacher_id,
                "due": due.get(user.id, 0),
                "week_sessions": int(row[1] or 0) if row else 0,
                "week_answered": answered,
                "week_accuracy": round(correct / answered, 4) if answered else 0,
                "last_active": (row[4] if row else "") or "",
            }
        )
    return {"items": items}


@router.post("/students", response_model=UserOut)
def create_student(
    payload: TeacherStudentCreate,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    try:
        user = _create_student(
            db,
            staff,
            payload.username,
            payload.display_name,
            payload.stage_grade,
            payload.qq,
            payload.wechat,
            payload.email,
            payload.phone,
        )
    except HTTPException:
        db.rollback()
        raise
    log_audit(
        db,
        staff,
        "user.create",
        "user",
        user.id,
        user.id,
        {"role": "student", "display_name": payload.display_name},
        request,
    )
    db.commit()
    db.refresh(user)
    return user


@router.post("/students/bulk")
def bulk_create_students(
    payload: BulkStudentsIn,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    reader = csv.DictReader(io.StringIO((payload.csv_text or "").lstrip("\ufeff")))
    created = []
    errors = []
    for index, row in enumerate(reader, start=2):
        username = (row.get("username") or "").strip()
        if not username:
            errors.append({"line": index, "error": "缺少 username"})
            continue
        stage_grade = (row.get("stage_grade") or "").strip()
        if not stage_grade:
            stage_grade = " · ".join(
                part
                for part in (
                    (row.get("stage") or "").strip(),
                    (row.get("grade") or "").strip(),
                )
                if part
            )
        try:
            with db.begin_nested():
                user = _create_student(
                    db,
                    staff,
                    username,
                    (row.get("display_name") or "").strip(),
                    stage_grade,
                    (row.get("qq") or "").strip(),
                    (row.get("wechat") or "").strip(),
                    (row.get("email") or "").strip(),
                    (row.get("phone") or "").strip(),
                )
                db.flush()
            created.append(user)
        except Exception as exc:  # noqa: BLE001 - report per-row errors
            errors.append({"line": index, "username": username, "error": str(exc)})
    if created:
        log_audit(
            db,
            staff,
            "user.bulk_create",
            "user",
            None,
            None,
            {"count": len(created), "usernames": [u.username for u in created][:100]},
            request,
        )
    db.commit()
    return {
        "created": len(created),
        "errors": errors,
        "initial_password": INITIAL_PASSWORD,
    }


@router.post("/students/{student_id}/reset-password")
def reset_student_password(
    student_id: int,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    _profile_for(db, staff, student_id)
    user = db.query(User).filter(User.id == student_id, User.deleted_at == "").first()
    if not user:
        raise HTTPException(status_code=404, detail="学生不存在")
    stamp = now_str()
    user.password_hash = hash_password(INITIAL_PASSWORD)
    user.must_change_password = 1
    user.password_changed_at = stamp
    db.query(AuthToken).filter(
        AuthToken.user_id == user.id, AuthToken.revoked_at == ""
    ).update({AuthToken.revoked_at: stamp}, synchronize_session=False)
    db.query(PracticeSession).filter(
        PracticeSession.user_id == user.id,
        PracticeSession.status == "interrupted",
        PracticeSession.superseded_at == "",
    ).update(
        {
            PracticeSession.status: "abandoned",
            PracticeSession.finished_at: stamp,
            PracticeSession.last_activity_at: stamp,
        },
        synchronize_session=False,
    )
    log_audit(
        db,
        staff,
        "user.reset_password",
        "user",
        user.id,
        user.id,
        {},
        request,
    )
    db.commit()
    return {"password": INITIAL_PASSWORD, "must_change_password": True}


@router.patch("/students/{student_id}")
def update_student(
    student_id: int,
    payload: TeacherStudentUpdate,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    profile = _profile_for(db, staff, student_id)
    user = db.query(User).filter(User.id == student_id, User.deleted_at == "").first()
    if not user:
        raise HTTPException(status_code=404, detail="学生不存在")

    fields = payload.model_dump(exclude_unset=True)
    changed: list[str] = []
    if "display_name" in fields:
        profile.display_name = (fields["display_name"] or "").strip()[:64]
        changed.append("display_name")
    if "stage_grade" in fields:
        profile.stage_grade = (fields["stage_grade"] or "").strip()[:64]
        changed.append("stage_grade")

    contact_keys = ("qq", "wechat", "email", "phone")
    if any(key in fields for key in contact_keys):
        merged = {
            key: fields[key] if key in fields else (getattr(profile, key) or "")
            for key in contact_keys
        }
        contacts = _clean_contacts(**merged)
        for key, value in contacts.items():
            setattr(profile, key, value)
        changed.extend(key for key in contact_keys if key in fields)

    if not changed:
        return {"id": user.id, "updated": []}

    profile.updated_at = now_str()
    log_audit(
        db,
        staff,
        "user.update",
        "user",
        user.id,
        user.id,
        {"fields": changed},
        request,
    )
    db.commit()
    return {"id": user.id, "updated": changed}


@router.patch("/students/{student_id}/status")
def update_student_status(
    student_id: int,
    payload: StudentStatusIn,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    if payload.status not in ("active", "suspended"):
        raise HTTPException(status_code=400, detail="状态只能是 active 或 suspended")
    _profile_for(db, staff, student_id)
    user = db.query(User).filter(User.id == student_id, User.deleted_at == "").first()
    if not user:
        raise HTTPException(status_code=404, detail="学生不存在")
    if user.role != "student":
        raise HTTPException(status_code=400, detail="只能修改学生状态")
    if user.id == staff.id:
        raise HTTPException(status_code=400, detail="不能修改自己的状态")
    previous = user.status
    stamp = now_str()
    user.status = payload.status
    if payload.status != "active":
        db.query(AuthToken).filter(
            AuthToken.user_id == user.id, AuthToken.revoked_at == ""
        ).update({AuthToken.revoked_at: stamp}, synchronize_session=False)
        db.query(PracticeSession).filter(
            PracticeSession.user_id == user.id,
            PracticeSession.status == "interrupted",
            PracticeSession.superseded_at == "",
        ).update(
            {
                PracticeSession.status: "abandoned",
                PracticeSession.finished_at: stamp,
                PracticeSession.last_activity_at: stamp,
            },
            synchronize_session=False,
        )
    log_audit(
        db,
        staff,
        "user.status",
        "user",
        user.id,
        user.id,
        {"from": previous, "to": payload.status},
        request,
    )
    db.commit()
    return {"id": user.id, "status": user.status}


@router.get("/students/{student_id}/overview")
def student_overview(
    student_id: int,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    _profile_for(db, staff, student_id)
    profile = db.get(StudentProfile, student_id)
    today = today_str()
    base = (
        db.query(PracticeQuestion)
        .join(PracticeSession, PracticeQuestion.session_id == PracticeSession.id)
        .filter(
            PracticeSession.user_id == student_id,
            PracticeQuestion.kind == "original",
        )
    )
    answered = base.filter(PracticeQuestion.answered_at.like(f"{today}%")).count()
    correct = base.filter(
        PracticeQuestion.answered_at.like(f"{today}%"),
        PracticeQuestion.is_correct == 1,
    ).count()
    due = (
        db.query(func.count(WordMark.id))
        .filter(
            WordMark.user_id == student_id,
            WordMark.kind == "wrong",
            WordMark.due_at <= now_str(),
        )
        .scalar()
        or 0
    )
    assignments = (
        db.query(func.count(Assignment.id))
        .filter(
            Assignment.student_id == student_id,
            Assignment.status.in_(("assigned", "in_progress")),
        )
        .scalar()
        or 0
    )
    return {
        "student": UserOut.model_validate(
            db.query(User).filter(User.id == student_id).first()
        ).model_dump(),
        "profile": {
            "display_name": profile.display_name,
            "stage_grade": profile.stage_grade or "",
            "qq": profile.qq or "",
            "wechat": profile.wechat or "",
            "email": profile.email or "",
            "phone": profile.phone or "",
        },
        "today_answered": answered,
        "today_correct": correct,
        "today_accuracy": round(correct / answered, 4) if answered else 0,
        "due": due,
        "open_assignments": assignments,
    }
