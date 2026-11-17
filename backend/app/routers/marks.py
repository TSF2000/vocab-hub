# -*- coding: utf-8 -*-
"""Study marks: familiar words and wrong answers, scoped by account."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import crud
from ..database import get_db
from ..deps import require_user
from ..models import User
from ..schemas import MarkCounts, MarkOut

router = APIRouter(prefix="/api/marks", tags=["marks"])

KINDS = {"familiar", "wrong"}


class MarkImport(BaseModel):
    ids: list[int] = []


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise HTTPException(status_code=400, detail="无效的标记类型")


def _to_out(mark, word) -> MarkOut:
    return MarkOut(
        word_id=word.id,
        kind=mark.kind,
        word=word.word,
        ipa=word.ipa or "",
        pos=crud.parse_pos(word.pos),
        cn=word.cn or "",
        list_no=word.list_no,
        seq=word.seq or 0,
        source=word.source or "",
        wrong_count=mark.wrong_count or 0,
        created_at=mark.created_at or "",
        last_at=mark.last_at or "",
        roots=word.roots or "",
        roots_data=word.roots_data or "{}",
        kin=word.kin or "",
    )


@router.get("/counts", response_model=MarkCounts)
def mark_counts(
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    return MarkCounts(**crud.mark_counts(db, user.id))


@router.post("/wrong/clear")
def clear_wrong(
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    return {"removed": crud.clear_marks(db, "wrong", user.id)}


@router.post("/import")
def import_wrong(
    payload: MarkImport,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    """One-time migration from the old localStorage wrong-answer list."""
    added = 0
    for word_id in payload.ids:
        if not crud.get_word(db, word_id):
            continue
        if not crud.get_mark(db, word_id, "wrong", user.id):
            crud.add_mark(db, word_id, "wrong", increment=True, user_id=user.id)
            added += 1
    return {"added": added}


@router.get("", response_model=list[MarkOut])
def list_marks(
    kind: str = Query("wrong"),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    _check_kind(kind)
    return [_to_out(mark, word) for mark, word in crud.list_marks(db, kind, user.id)]


@router.post("/{kind}/{word_id}")
def add_mark(
    kind: str,
    word_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    _check_kind(kind)
    if not crud.get_word(db, word_id):
        raise HTTPException(status_code=404, detail="Word not found")
    mark = crud.add_mark(
        db, word_id, kind, increment=(kind == "wrong"), user_id=user.id
    )
    return {"ok": True, "kind": kind, "word_id": word_id, "wrong_count": mark.wrong_count or 0}


@router.delete("/{kind}/{word_id}", status_code=204)
def remove_mark(
    kind: str,
    word_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    _check_kind(kind)
    crud.remove_mark(db, word_id, kind, user.id)
