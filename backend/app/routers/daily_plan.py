# -*- coding: utf-8 -*-
"""Daily review plan endpoints for students and teachers."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_staff, require_user
from ..models import StudentProfile, User
from ..services import daily_plan
from ..timeutil import today_str

router = APIRouter(tags=["daily-plan"])


def _student_or_404(db: Session, student_id: int) -> User:
    student = db.get(User, student_id)
    if not student or student.deleted_at or student.role != "student":
        raise HTTPException(status_code=404, detail="学生不存在")
    return student


@router.get("/api/student/daily-plan")
def get_student_plan(
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="仅学生可查看每日复习计划")
    plan = daily_plan.get_plan(db, user)
    if not plan:
        return {"plan": None, "items": []}
    return daily_plan.serialize(db, plan)


@router.get("/api/teacher/students/{student_id}/daily-plan")
def get_teacher_student_plan(
    student_id: int,
    date: str = Query("", max_length=10),
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    profile = db.get(StudentProfile, student_id)
    if not profile:
        raise HTTPException(status_code=404, detail="学生不存在")
    if staff.role != "admin" and profile.teacher_id != staff.id:
        raise HTTPException(status_code=403, detail="无权访问该学生")
    student = _student_or_404(db, student_id)

    today = today_str()
    plan_date = (date or today).strip()
    try:
        parsed = datetime.strptime(plan_date, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc
    today_date = datetime.strptime(today, "%Y-%m-%d").date()
    if parsed > today_date:
        raise HTTPException(status_code=400, detail="不能查看未来日期的计划")
    if parsed < today_date - timedelta(days=6):
        raise HTTPException(status_code=400, detail="只能查看最近 7 天的计划")

    create = plan_date == today and student.status == "active"
    plan = daily_plan.get_plan(db, student, plan_date=plan_date, create=create)
    data = {
        "student": {
            "id": student.id,
            "username": student.username,
            "display_name": profile.display_name or student.username,
        },
        "plan": None,
        "items": [],
    }
    if not plan:
        return data

    payload = daily_plan.serialize(db, plan, include_details=True)
    payload["plan"].pop("model_name", None)
    payload["plan"].pop("candidate_count", None)
    payload["plan"].pop("latency_ms", None)
    data.update(payload)
    return data
