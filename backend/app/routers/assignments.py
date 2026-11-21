# -*- coding: utf-8 -*-
"""Word lists and assignments shared by teachers and students."""
from datetime import datetime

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
from ..schemas import (
    AssignmentBatchCreate,
    AssignmentCancelIn,
    AssignmentCreate,
    AssignmentOut,
    AssignmentUpdateIn,
    WordListOut,
)
from ..services.audit import log_audit
from ..services.auth import now_str

router = APIRouter(tags=["assignments"])

_OPEN_STATUS = ("assigned", "in_progress")
_MODES = ("mix", "en2zh", "zh2en")
_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _clean_mode(value: str) -> str:
    mode = (value or "mix").strip()
    if mode not in _MODES:
        raise HTTPException(status_code=400, detail="作业形式只能是 mix、en2zh 或 zh2en")
    return mode


def _clean_time(value: str, label: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        datetime.strptime(value, _TIME_FORMAT)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=f"{label}格式应为 YYYY-MM-DD HH:mm:ss"
        ) from exc
    return value


def _validate_window(start_at: str, due_at: str) -> tuple[str, str]:
    start = _clean_time(start_at, "开始时间")
    due = _clean_time(due_at, "截止时间")
    if start and due and due < start:
        raise HTTPException(status_code=400, detail="截止时间不能早于开始时间")
    return start, due


def _assignment_words(db: Session, word_list: WordList) -> list[Word]:
    return (
        db.query(Word)
        .filter(
            Word.deleted_at == "",
            Word.list_no == word_list.list_no,
            Word.source == word_list.source,
        )
        .order_by(Word.id)
        .all()
    )


def _active_student(db: Session, student_id: int) -> User:
    student = (
        db.query(User)
        .filter(
            User.id == student_id,
            User.role == "student",
            User.deleted_at == "",
        )
        .first()
    )
    if not student:
        raise HTTPException(status_code=404, detail="学生不存在")
    if student.status != "active":
        raise HTTPException(status_code=400, detail="该学生已禁用，无法布置作业")
    return student


def _open_exists(db: Session, student_id: int, word_list_id: int) -> bool:
    return (
        db.query(Assignment.id)
        .filter(
            Assignment.student_id == student_id,
            Assignment.word_list_id == word_list_id,
            Assignment.status.in_(_OPEN_STATUS),
        )
        .first()
        is not None
    )


def _create_assignment_row(
    db: Session,
    staff: User,
    student_id: int,
    word_list: WordList,
    words: list[Word],
    mode: str,
    start_at: str,
    due_at: str,
    title: str,
    note: str,
    lesson_id: int | None = None,
) -> Assignment:
    if _open_exists(db, student_id, word_list.id):
        raise HTTPException(status_code=409, detail="该学生已有此词表的未完成作业")
    stamp = now_str()
    assignment = Assignment(
        teacher_id=staff.id,
        student_id=student_id,
        word_list_id=word_list.id,
        title=(title or word_list.title or f"List {word_list.list_no}")[:128],
        mode=mode,
        status="assigned",
        assigned_at=stamp,
        start_at=start_at,
        due_at=due_at,
        cancelled_at="",
        target_count=len(words),
        lesson_id=lesson_id,
        note=note or "",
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
    return assignment


def _staff_assignment(db: Session, staff: User, assignment_id: int) -> Assignment:
    assignment = db.get(Assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="作业不存在")
    if staff.role != "admin" and assignment.teacher_id != staff.id:
        raise HTTPException(status_code=403, detail="无权操作该作业")
    return assignment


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
        mode=assignment.mode or "mix",
        status=assignment.status,
        assigned_at=assignment.assigned_at,
        start_at=assignment.start_at or "",
        due_at=assignment.due_at,
        cancelled_at=assignment.cancelled_at or "",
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
    _active_student(db, payload.student_id)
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

    words = _assignment_words(db, word_list)
    if not words:
        raise HTTPException(status_code=400, detail="该词表没有可用单词")

    mode = _clean_mode(payload.mode)
    start_at, due_at = _validate_window(payload.start_at, payload.due_at)
    assignment = _create_assignment_row(
        db,
        staff,
        payload.student_id,
        word_list,
        words,
        mode,
        start_at,
        due_at,
        payload.title,
        payload.note,
        lesson.id if lesson else None,
    )
    log_audit(
        db,
        staff,
        "assignment.create",
        "assignment",
        assignment.id,
        payload.student_id,
        {
            "word_list_id": word_list.id,
            "count": len(words),
            "mode": mode,
            "start_at": start_at,
            "due_at": due_at,
            "lesson_id": lesson.id if lesson else None,
        },
        request,
    )
    db.commit()
    db.refresh(assignment)
    return _assignment_out(assignment, 0)


@router.post("/api/teacher/assignments/batch")
def batch_create_assignments(
    payload: AssignmentBatchCreate,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    student_ids = []
    for student_id in payload.student_ids:
        if student_id not in student_ids:
            student_ids.append(student_id)
    if not student_ids:
        raise HTTPException(status_code=400, detail="请至少选择一名学生")
    if len(student_ids) > 100:
        raise HTTPException(status_code=400, detail="一次最多布置 100 名学生")

    word_list = db.get(WordList, payload.word_list_id)
    if not word_list:
        raise HTTPException(status_code=404, detail="词表不存在")
    words = _assignment_words(db, word_list)
    if not words:
        raise HTTPException(status_code=400, detail="该词表没有可用单词")
    mode = _clean_mode(payload.mode)
    start_at, due_at = _validate_window(payload.start_at, payload.due_at)

    profiles = {
        profile.user_id: profile
        for profile in db.query(StudentProfile)
        .filter(StudentProfile.user_id.in_(student_ids))
        .all()
    }
    created: list[dict] = []
    failed: list[dict] = []
    for student_id in student_ids:
        profile = profiles.get(student_id)
        name = ""
        if profile and (staff.role == "admin" or profile.teacher_id == staff.id):
            name = profile.display_name or ""
        try:
            with db.begin_nested():
                _check_student(db, staff, student_id)
                _active_student(db, student_id)
                assignment = _create_assignment_row(
                    db,
                    staff,
                    student_id,
                    word_list,
                    words,
                    mode,
                    start_at,
                    due_at,
                    payload.title,
                    payload.note,
                )
                db.flush()
            created.append(
                {
                    "assignment_id": assignment.id,
                    "student_id": student_id,
                    "student_name": name,
                }
            )
        except HTTPException as exc:
            failed.append(
                {
                    "student_id": student_id,
                    "student_name": name,
                    "reason": str(exc.detail),
                }
            )
        except Exception:  # noqa: BLE001 - report per-student failures
            failed.append(
                {
                    "student_id": student_id,
                    "student_name": name,
                    "reason": "布置失败",
                }
            )

    log_audit(
        db,
        staff,
        "assignment.bulk_create",
        "assignment",
        None,
        None,
        {
            "word_list_id": word_list.id,
            "count": len(words),
            "mode": mode,
            "start_at": start_at,
            "due_at": due_at,
            "created": [item["student_id"] for item in created],
            "failed": failed,
        },
        request,
    )
    db.commit()
    return {
        "summary": {
            "total": len(student_ids),
            "created": len(created),
            "failed": len(failed),
        },
        "created": created,
        "failed": failed,
    }


@router.patch("/api/teacher/assignments/{assignment_id}")
def update_assignment(
    assignment_id: int,
    payload: AssignmentUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    assignment = _staff_assignment(db, staff, assignment_id)
    if assignment.status not in _OPEN_STATUS:
        raise HTTPException(status_code=400, detail="已结束的作业不能修改")

    data = payload.model_dump(exclude_unset=True)
    changes: dict = {}
    if "title" in data:
        title = (data["title"] or "").strip()[:128]
        if title != (assignment.title or ""):
            changes["title"] = {"old": assignment.title or "", "new": title}
            assignment.title = title
    if "start_at" in data or "due_at" in data:
        start_at = data.get("start_at", assignment.start_at or "")
        due_at = data.get("due_at", assignment.due_at or "")
        start_at, due_at = _validate_window(start_at, due_at)
        if "start_at" in data and start_at != (assignment.start_at or ""):
            changes["start_at"] = {
                "old": assignment.start_at or "",
                "new": start_at,
            }
            assignment.start_at = start_at
        if "due_at" in data and due_at != (assignment.due_at or ""):
            changes["due_at"] = {"old": assignment.due_at or "", "new": due_at}
            assignment.due_at = due_at
    if "note" in data:
        note = data["note"] or ""
        if note != (assignment.note or ""):
            changes["note"] = {"old": assignment.note or "", "new": note}
            assignment.note = note

    if changes:
        assignment.updated_at = now_str()
        log_audit(
            db,
            staff,
            "assignment.update",
            "assignment",
            assignment.id,
            assignment.student_id,
            changes,
            request,
        )
    db.commit()
    db.refresh(assignment)
    completed = _completed_counts(db, [assignment.id]).get(assignment.id, 0)
    return _assignment_out(assignment, completed)


@router.post("/api/teacher/assignments/{assignment_id}/cancel")
def cancel_assignment(
    assignment_id: int,
    payload: AssignmentCancelIn,
    request: Request,
    db: Session = Depends(get_db),
    staff: User = Depends(require_staff),
):
    assignment = _staff_assignment(db, staff, assignment_id)
    if assignment.status == "completed":
        raise HTTPException(status_code=400, detail="已完成的作业不能取消")
    if assignment.status == "cancelled":
        completed = _completed_counts(db, [assignment.id]).get(assignment.id, 0)
        return _assignment_out(assignment, completed)

    stamp = now_str()
    abandoned = (
        db.query(PracticeSession)
        .filter(
            PracticeSession.assignment_id == assignment.id,
            PracticeSession.status == "interrupted",
            PracticeSession.superseded_at == "",
            PracticeSession.deleted_at == "",
        )
        .update(
            {
                PracticeSession.status: "abandoned",
                PracticeSession.finished_at: stamp,
                PracticeSession.last_activity_at: stamp,
            },
            synchronize_session=False,
        )
    )
    completed = _completed_counts(db, [assignment.id]).get(assignment.id, 0)
    assignment.status = "cancelled"
    assignment.cancelled_at = stamp
    assignment.updated_at = stamp
    log_audit(
        db,
        staff,
        "assignment.cancel",
        "assignment",
        assignment.id,
        assignment.student_id,
        {
            "reason": (payload.reason or "").strip()[:255],
            "completed_count": completed,
            "target_count": assignment.target_count,
            "abandoned_sessions": int(abandoned or 0),
        },
        request,
    )
    db.commit()
    db.refresh(assignment)
    return _assignment_out(assignment, completed)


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
