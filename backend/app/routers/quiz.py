# -*- coding: utf-8 -*-
"""Quiz router (legacy endpoint, kept for one release cycle)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_user
from ..models import User
from ..schemas import QuizQuestion, QuizRequest
from ..services.quiz_service import generate_questions

router = APIRouter(prefix="/api/quiz", tags=["quiz"])


@router.post("", response_model=list[QuizQuestion])
def generate_quiz(
    req: QuizRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    questions = generate_questions(
        db,
        user.id,
        mode=req.mode,
        count=req.count,
        sources=req.sources,
        list_nos=req.list_nos,
        exclude_familiar=req.exclude_familiar,
        only_wrong=req.only_wrong,
    )
    return [QuizQuestion(**q) for q in questions]
