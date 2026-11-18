# -*- coding: utf-8 -*-
"""Learning overview derived from existing practice tables."""
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import crud
from ..database import get_db
from ..deps import require_user
from ..models import PracticeQuestion, PracticeSession, User
from ..timeutil import now, today_str


router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get("/overview")
def overview(
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    today = today_str()
    base = (
        db.query(PracticeQuestion)
        .join(PracticeSession, PracticeQuestion.session_id == PracticeSession.id)
        .filter(
            PracticeSession.user_id == user.id,
            PracticeQuestion.kind == "original",
        )
    )
    answered = base.filter(PracticeQuestion.answered_at.like(f"{today}%")).count()
    correct = base.filter(
        PracticeQuestion.answered_at.like(f"{today}%"),
        PracticeQuestion.is_correct == 1,
    ).count()

    rows = (
        db.query(func.substr(PracticeQuestion.answered_at, 1, 10))
        .join(PracticeSession, PracticeQuestion.session_id == PracticeSession.id)
        .filter(
            PracticeSession.user_id == user.id,
            PracticeQuestion.kind == "original",
            PracticeQuestion.answered_at != "",
        )
        .distinct()
        .all()
    )
    days = {row[0] for row in rows if row[0]}
    cursor = now().date()
    if cursor.isoformat() not in days:
        cursor -= timedelta(days=1)
    streak = 0
    while cursor.isoformat() in days:
        streak += 1
        cursor -= timedelta(days=1)

    return {
        "today_answered": answered,
        "today_correct": correct,
        "today_accuracy": round(correct / answered, 4) if answered else 0,
        "due": len(crud.due_wrong_ids(db, user.id)),
        "streak_days": streak,
    }
