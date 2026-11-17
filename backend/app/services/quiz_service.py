# -*- coding: utf-8 -*-
"""Build quiz questions for the practice session and the legacy /api/quiz route."""
import json

from sqlalchemy.orm import Session

from .. import crud
from .distractor import build_quiz


def generate_questions(
    db: Session,
    user_id: int,
    mode: str = "mix",
    count: int = 20,
    sources: list[str] | None = None,
    list_nos: list[int] | None = None,
    exclude_familiar: bool = False,
    only_wrong: bool = False,
) -> list[dict]:
    words = crud.get_words_by_lists(db, list_nos or None, sources or None)
    if only_wrong:
        wrong_ids = crud.mark_word_ids(db, "wrong", user_id)
        words = [w for w in words if w.id in wrong_ids]
    if exclude_familiar:
        familiar_ids = crud.mark_word_ids(db, "familiar", user_id)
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
    questions = build_quiz(word_dicts, mode, count)
    for question in questions:
        question["word_id"] = int(str(question["id"]).rsplit("-", 1)[-1])
        question["roots_data"] = _parse_roots(question.get("roots_data"))
    return questions


def _parse_roots(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}
