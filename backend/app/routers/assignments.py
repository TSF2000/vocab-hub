# -*- coding: utf-8 -*-
"""Word lists and assignments shared by teachers and students."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_staff, require_user
from ..models import (
    Assignment,
    AssignmentItem,
    Lesson,
    PracticeQuestion,
    PracticeSession,
    StudentProfile,
    User,
    Word,
    WordList,
)
from ..schemas import AssignmentCreate, AssignmentOut, WordListOut
from ..services.audit import log_audit
from ..services.auth import now_str

router = APIRouter(tags=["assignments"])

_OPEN_STATUS = ("assigned", "in_progress")


def _word_count(db: Session, word_list: WordList) -> int:
    return (
        db.query(func.count(Word.id))
        .filter(
            Word.deleted_at == "",
            Word.list_no == word_list.list_no,
            Word.source == word_list.source,
        )
        .scalar()
        or 0
    )


def _list_out(db: Session, word_list: WordList) -> WordListOut:
    return WordListOut(
        id=word_list.id,
        title=word_list.title,
        curriculum_name=word_list.curriculum_name,
        stage=word_list.stage,
        list_no=word_list.list_no,
        source=word_list.source,
        word_count=_word_count(db, word_list),
    )


def _completed_counts(db: Session, assignment_ids: list[int]) -> dict:
    """Distinct words answered correctly, including soft-deleted sessions.

    Completion must survive a student deleting a practice session from history,
    so this deliberately ignores PracticeSession.deleted_at.
    """
    if not assignment_ids:
        return {}
    rows = (
        db.query(
            PracticeSession.assignment_id,
            func.count(func.distinct(PracticeQuestion.word_id)),
        )
        .join(PracticeQuestion, PracticeQuestion.session_id == PracticeSession.id)
        .filter(
            PracticeSession.assignment_id.in_(assignment_ids),
            PracticeQuestion.kind == "original",
            PracticeQuestion.is_correct == 1,
        )
        .group_by(PracticeSession.assignment_id)
        .all()
    )
    return {row[0]: int(row[1] or 0) for row in rows}


def _assignment_out(assignment: Assignment, completed: int, student_name: str = "") -> AssignmentOut:
    return AssignmentOut(
        id=assignment.id,
        teacher_id=assignment.teacher_id,
        student_id=assignment.student_id,
        word_list_id=assignment.word_list_id,
        title=assignment.title,
        status=assignment.status,
        assigned_at=assignment.assigned_at,
        due_at=assignment.due_at,
        target_count=assignment.target_count,
        completed_count=completed,
        lesson_id=assignment.lesson_id,
        note=assignment.note,
        created_at=assignment.created_at,
    ).model_dump() | ({"student_name": student_name} if student_name else {})


def _check_student(db: Session, staff: User, student_id: int) -> StudentProfile:
    profile = db.get(StudentProfile, student_id)
    student = (
        db.query(User)
        .filter(User.id == student_id, User.role == "student", User.deleted_at == "")
        .first()
    )
    if not profile or not student:
        raise HTTPException(status_code=404, detail="学生不存在")
    if staff.role != "admin" and profile.teacher_id != staff.id:
        raise HTTPException(status_code=403, detail="无权给该学生布置作业")
    return profile


@router.get("/api/word-lists", response_model=list[WordListOut])
def list_word_lists(
    db: Session = Depends(get_db),
    _staff: User = Depends(require_staff),
):
    rows = db.query(WordList).order_by(WordList.source, WordList.list_no).all()
    return [_list_out(db, row) for row in rows if _word_count(db, row) > 0]


@router.post("/api/teacher/assignments", response_model=AssignmentOut)
def create_assignment(
    payload: AssignmentCreate,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    _check_student(db, staff, payload.student_id)
    word_list = db.get(WordList, payload.word_list_id)
    if not word_list:
        raise HTTPException(status_code=404, detail="词表不存在")

    lesson = None
    if payload.lesson_id:
        lesson = db.get(Lesson, payload.lesson_id)
        if not lesson or lesson.student_id != payload.student_id:
            raise HTTPException(status_code=404, detail="课时不存在")
        if staff.role != "admin" and lesson.teacher_id != staff.id:
            raise HTTPException(status_code=403, detail="无权使用该课时")

    words = (
        db.query(Word)
        .filter(
            Word.deleted_at == "",
            Word.list_no == word_list.list_no,
            Word.source == word_list.source,
        )
        .order_by(Word.id)
        .all()
    )
    if not words:
        raise HTTPException(status_code=400, detail="该词表没有可用单词")

    exists = (
        db.query(Assignment.id)
        .filter(
            Assignment.student_id == payload.student_id,
            Assignment.word_list_id == word_list.id,
            Assignment.status.in_(_OPEN_STATUS),
        )
        .first()
    )
    if exists:
        raise HTTPException(status_code=409, detail="该学生已有此词表的未完成作业")

    stamp = now_str()
    assignment = Assignment(
        teacher_id=staff.id,
        student_id=payload.student_id,
        word_list_id=word_list.id,
        title=(payload.title or word_list.title or f"List {word_list.list_no}")[:128],
        status="assigned",
        assigned_at=stamp,
        due_at=(payload.due_at or "").strip()[:32],
        target_count=len(words),
        lesson_id=lesson.id if lesson else None,
        note=payload.note or "",
        created_at=stamp,
        updated_at=stamp,
    )
    db.add(assignment)
    db.flush()
    for seq, word in enumerate(words):
        db.add(
            AssignmentItem(
                assignment_id=assignment.id,
                word_id=word.id,
                word=word.word,
                cn=word.cn or "",
                seq=seq,
            )
        )
    log_audit(
        db,
        staff,
        "assignment.create",
        "assignment",
        assignment.id,
        payload.student_id,
        {"word_list_id": word_list.id, "count": len(words), "lesson_id": lesson.id if lesson else None},
        request,
    )
    db.commit()
    db.refresh(assignment)
    return _assignment_out(assignment, 0)


@router.get("/api/teacher/assignments")
def list_teacher_assignments(
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    query = db.query(Assignment)
    if staff.role != "admin":
        query = query.filter(Assignment.teacher_id == staff.id)
    rows = query.order_by(Assignment.id.desc()).all()
    counts = _completed_counts(db, [row.id for row in rows])
    profiles = {
        profile.user_id: profile.display_name
        for profile in db.query(StudentProfile)
        .filter(StudentProfile.user_id.in_([row.student_id for row in rows]))
        .all()
    }
    return {
        "items": [
            _assignment_out(row, counts.get(row.id, 0), profiles.get(row.student_id, ""))
            for row in rows
        ]
    }


@router.get("/api/assignments/mine")
def list_my_assignments(
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="仅学生可查看自己的作业")
    rows = (
        db.query(Assignment)
        .filter(Assignment.student_id == user.id)
        .order_by(Assignment.id.desc())
        .all()
    )
    counts = _completed_counts(db, [row.id for row in rows])
    lists = {
        word_list.id: word_list
        for word_list in db.query(WordList)
        .filter(WordList.id.in_([row.word_list_id for row in rows]))
        .all()
    }
    items = []
    for row in rows:
        item = _assignment_out(row, counts.get(row.id, 0))
        word_list = lists.get(row.word_list_id)
        item["word_list_title"] = word_list.title if word_list else ""
        items.append(item)
    return {"items": items}


@router.get("/api/assignments/{assignment_id}")
def get_assignment(
    assignment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    assignment = db.get(Assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    if user.role == "student" and assignment.student_id != user.id:
        raise HTTPException(status_code=404, detail="作业不存在")
    if user.role == "teacher" and assignment.teacher_id != user.id:
        raise HTTPException(status_code=403, detail="无权访问该作业")
    counts = _completed_counts(db, [assignment.id])
    items = (
        db.query(AssignmentItem)
        .filter(AssignmentItem.assignment_id == assignment.id)
        .order_by(AssignmentItem.seq)
        .all()
    )
    data = _assignment_out(assignment, counts.get(assignment.id, 0))
    data["words"] = [
        {"word_id": item.word_id, "word": item.word, "cn": item.cn, "seq": item.seq}
        for item in items
    ]
    return data
