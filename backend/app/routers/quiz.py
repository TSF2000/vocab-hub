# -*- coding: utf-8 -*-
"""Quiz router."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from .. import crud
from ..schemas import QuizRequest, QuizQuestion
from ..services.distractor import build_quiz

router = APIRouter(prefix="/api/quiz", tags=["quiz"])


@router.post("", response_model=list[QuizQuestion])
def generate_quiz(req: QuizRequest, db: Session = Depends(get_db)):
    words = crud.get_words_by_lists(db, req.list_nos or None, req.sources or None)
    if req.only_wrong:
        wrong_ids = crud.mark_word_ids(db, "wrong")
        words = [w for w in words if w.id in wrong_ids]
    if req.exclude_familiar:
        familiar_ids = crud.mark_word_ids(db, "familiar")
        words = [w for w in words if w.id not in familiar_ids]
    if not words:
        return []

    word_dicts = [
        {
            "id": w.id,
            "word": w.word,
            "ipa": w.ipa,
            "pos": w.pos,
            "cn": w.cn,
            "example_en": w.example_en or "",
            "example_zh": w.example_zh or "",
            "roots": w.roots or "",
            "roots_data": w.roots_data or "{}",
            "kin": w.kin or "",
        }
        for w in words
    ]
    questions = build_quiz(word_dicts, req.mode, req.count)
    return [QuizQuestion(**q) for q in questions]
