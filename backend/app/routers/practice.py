# -*- coding: utf-8 -*-
"""Server-authoritative practice sessions and history."""
import json
import random

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import crud
from ..database import get_db
from ..deps import require_user
from ..models import (
    Assignment,
    AssignmentItem,
    DailyReviewPlan,
    Lesson,
    PracticeQuestion,
    PracticeSession,
    User,
)
from ..schemas import PracticeAdvanceIn, PracticeAnswerIn, PracticeStartIn
from ..services.audit import log_audit
from ..services.auth import now_str
from ..services import daily_plan
from ..services.quiz_service import generate_questions
from ..timeutil import today_str


router = APIRouter(prefix="/api/practice", tags=["practice"])

_ACTIVE_STATUS = "interrupted"
_POSITION_OFFSET = 1_000_000


def _json_list(raw) -> list:
    try:
        data = json.loads(raw or "[]")
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def _summary(session: PracticeSession) -> dict:
    accuracy = (
        round(session.correct_count / session.answered_count, 4)
        if session.answered_count
        else 0
    )
    return {
        "id": session.id,
        "status": session.status,
        "is_active": session.status == _ACTIVE_STATUS and not session.superseded_at,
        "mode": session.mode,
        "sources": _json_list(session.sources),
        "list_nos": _json_list(session.list_nos),
        "exclude_familiar": bool(session.exclude_familiar),
        "only_wrong": bool(session.only_wrong),
        "question_count": session.question_count,
        "current_position": session.current_position,
        "answered_count": session.answered_count,
        "correct_count": session.correct_count,
        "wrong_count": session.wrong_count,
        "accuracy": accuracy,
        "duration_seconds": session.duration_seconds,
        "started_at": session.started_at,
        "last_activity_at": session.last_activity_at,
        "finished_at": session.finished_at,
        "assignment_id": session.assignment_id,
        "lesson_id": session.lesson_id,
    }


def _question_out(question: PracticeQuestion) -> dict:
    try:
        payload = json.loads(question.payload or "{}")
    except (json.JSONDecodeError, TypeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    roots = payload.get("roots_data")
    if isinstance(roots, str):
        try:
            parsed = json.loads(roots)
            payload["roots_data"] = parsed if isinstance(parsed, dict) else {}
        except (json.JSONDecodeError, TypeError):
            payload["roots_data"] = {}
    payload.update(
        {
            "position": question.position,
            "kind": question.kind,
            "retry_no": question.retry_no,
            "selected_idx": question.selected_idx,
            "is_correct": question.is_correct,
            "answered_at": question.answered_at,
        }
    )
    return payload


def _active_session(db: Session, user_id: int) -> PracticeSession | None:
    return (
        db.query(PracticeSession)
        .filter(
            PracticeSession.user_id == user_id,
            PracticeSession.status == _ACTIVE_STATUS,
            PracticeSession.superseded_at == "",
            PracticeSession.deleted_at == "",
        )
        .order_by(PracticeSession.id.desc())
        .first()
    )


def _owned_session(db: Session, session_id: int, user_id: int) -> PracticeSession:
    session = (
        db.query(PracticeSession)
        .filter(
            PracticeSession.id == session_id,
            PracticeSession.user_id == user_id,
            PracticeSession.deleted_at == "",
        )
        .first()
    )
    if not session:
        raise HTTPException(status_code=404, detail="练习记录不存在")
    return session


def _shift_positions(db: Session, session_id: int, start: int, delta: int = 1) -> None:
    """Shift positions >= start by delta without tripping the unique constraint."""
    base = db.query(PracticeQuestion).filter(
        PracticeQuestion.session_id == session_id,
        PracticeQuestion.position >= start,
    )
    base.update(
        {PracticeQuestion.position: PracticeQuestion.position + _POSITION_OFFSET},
        synchronize_session=False,
    )
    (
        db.query(PracticeQuestion)
        .filter(
            PracticeQuestion.session_id == session_id,
            PracticeQuestion.position >= start + _POSITION_OFFSET,
        )
        .update(
            {
                PracticeQuestion.position: PracticeQuestion.position
                - _POSITION_OFFSET
                + delta
            },
            synchronize_session=False,
        )
    )


def _retry_payload(original: dict) -> dict:
    payload = dict(original)
    options = list(payload.get("options") or [])
    answer_idx = payload.get("answer_idx")
    if options and isinstance(answer_idx, int) and 0 <= answer_idx < len(options):
        correct = options[answer_idx]
        random.shuffle(options)
        if len(options) > 1 and options == original.get("options"):
            options.append(options.pop(0))
        payload["options"] = options
        payload["answer_idx"] = options.index(correct)
    return payload


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(value, high))


def _assignment_done_words(db: Session, assignment_id: int) -> int:
    """Distinct assignment words answered correctly, deleted sessions included."""
    return (
        db.query(func.count(func.distinct(PracticeQuestion.word_id)))
        .join(PracticeSession, PracticeQuestion.session_id == PracticeSession.id)
        .filter(
            PracticeSession.assignment_id == assignment_id,
            PracticeQuestion.kind == "original",
            PracticeQuestion.is_correct == 1,
        )
        .scalar()
        or 0
    )


def _sync_assignment_status(db: Session, assignment_id: int, stamp: str) -> None:
    assignment = db.get(Assignment, assignment_id)
    if not assignment or assignment.status == "cancelled":
        return
    if assignment.status != "completed":
        assignment.status = "in_progress"
    db.flush()
    if assignment.target_count and _assignment_done_words(db, assignment_id) >= assignment.target_count:
        assignment.status = "completed"
    assignment.updated_at = stamp


@router.post("/sessions")
def start_session(
    payload: PracticeStartIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    if payload.mode not in ("mix", "en2zh", "zh2en"):
        raise HTTPException(status_code=400, detail="无效的练习模式")

    assignment = None
    plan = None
    lesson_id = payload.lesson_id
    if payload.daily_plan_id:
        if payload.assignment_id or payload.lesson_id:
            raise HTTPException(status_code=400, detail="每日计划不能与作业或课时同时开始")
        plan = db.get(DailyReviewPlan, payload.daily_plan_id)
        if not plan or plan.student_id != user.id:
            raise HTTPException(status_code=404, detail="复习计划不存在")
        if plan.plan_date != today_str():
            raise HTTPException(status_code=400, detail="只能开始今天的复习计划")
        word_ids = daily_plan.plan_word_ids(db, plan)
        if not word_ids:
            raise HTTPException(status_code=400, detail="今天的复习计划没有可用单词")
        # 计划固定 en2zh 且一词一题：mix 会生成双语两题，count=0 会翻倍
        payload.word_ids = word_ids
        payload.count = len(word_ids)
        payload.mode = "en2zh"
    if payload.assignment_id:
        assignment = (
            db.query(Assignment)
            .filter(Assignment.id == payload.assignment_id)
            .first()
        )
        if not assignment or assignment.student_id != user.id:
            raise HTTPException(status_code=404, detail="作业不存在")
        if assignment.status not in ("assigned", "in_progress"):
            raise HTTPException(status_code=400, detail="该作业已结束")
        items = (
            db.query(AssignmentItem)
            .filter(AssignmentItem.assignment_id == assignment.id)
            .order_by(AssignmentItem.seq)
            .all()
        )
        if not items:
            raise HTTPException(status_code=400, detail="该作业没有单词")
        if assignment.start_at and now_str() < assignment.start_at:
            raise HTTPException(status_code=400, detail="作业尚未开始")
        payload.word_ids = [item.word_id for item in items]
        # 作业形式由老师布置时确定，混合模式每个单词两题
        payload.mode = (
            assignment.mode if assignment.mode in ("mix", "en2zh", "zh2en") else "mix"
        )
        payload.count = len(items) * (2 if payload.mode == "mix" else 1)
        payload.exclude_familiar = False
        payload.only_wrong = False
        payload.wrong_due = False
        # 作业上的课时归属是权威值，客户端传入不一致直接拒绝
        if assignment.lesson_id:
            if lesson_id and lesson_id != assignment.lesson_id:
                raise HTTPException(status_code=400, detail="作业与课时不匹配")
            lesson_id = assignment.lesson_id

    if lesson_id:
        lesson = db.get(Lesson, lesson_id)
        if not lesson or lesson.student_id != user.id:
            raise HTTPException(status_code=404, detail="课时不存在")

    active = _active_session(db, user.id)
    if active and not payload.force:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "存在未完成的练习",
                "active_session_id": active.id,
                "current_position": active.current_position,
                "question_count": active.question_count,
            },
        )

    questions = generate_questions(
        db,
        user.id,
        mode=payload.mode,
        count=max(0, payload.count),
        sources=payload.sources,
        list_nos=payload.list_nos,
        exclude_familiar=payload.exclude_familiar,
        only_wrong=payload.only_wrong,
        wrong_due=payload.wrong_due,
        word_ids=payload.word_ids,
    )
    if not questions:
        raise HTTPException(status_code=400, detail="没有可用题目")

    stamp = now_str()
    if active:
        active.superseded_at = stamp
        active.last_activity_at = stamp

    session = PracticeSession(
        user_id=user.id,
        status=_ACTIVE_STATUS,
        mode=payload.mode,
        sources=json.dumps(payload.sources or [], ensure_ascii=False),
        list_nos=json.dumps(payload.list_nos or [], ensure_ascii=False),
        exclude_familiar=1 if payload.exclude_familiar else 0,
        only_wrong=1 if (payload.only_wrong or payload.wrong_due) else 0,
        question_count=len(questions),
        current_position=0,
        answered_count=0,
        correct_count=0,
        wrong_count=0,
        duration_seconds=0,
        started_at=stamp,
        last_activity_at=stamp,
        finished_at="",
        superseded_at="",
        assignment_id=payload.assignment_id,
        lesson_id=lesson_id,
        deleted_at="",
    )
    db.add(session)
    db.flush()
    if assignment:
        assignment.status = "in_progress"
        assignment.updated_at = stamp
    if plan:
        plan.practice_session_id = session.id
        plan.updated_at = stamp
        if not plan.started_at:
            plan.started_at = stamp
        if plan.status != "completed":
            plan.status = "in_progress"

    for position, question in enumerate(questions):
        db.add(
            PracticeQuestion(
                session_id=session.id,
                position=position,
                kind="original",
                retry_no=0,
                origin_question_id=None,
                word_id=question.get("word_id") or 0,
                question_type=question.get("type") or "en2zh",
                payload=json.dumps(question, ensure_ascii=False),
                selected_idx=None,
                is_correct=None,
                answered_at="",
            )
        )
    db.commit()
    db.refresh(session)

    rows = (
        db.query(PracticeQuestion)
        .filter(PracticeQuestion.session_id == session.id)
        .order_by(PracticeQuestion.position)
        .all()
    )
    return {"session": _summary(session), "questions": [_question_out(q) for q in rows]}


@router.get("/sessions/active")
def active_session(
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    session = _active_session(db, user.id)
    if not session:
        return {"session": None}
    rows = (
        db.query(PracticeQuestion)
        .filter(PracticeQuestion.session_id == session.id)
        .order_by(PracticeQuestion.position)
        .all()
    )
    return {
        "session": _summary(session),
        "questions": [_question_out(q) for q in rows],
        "current_position": session.current_position,
    }


@router.post("/sessions/{session_id}/answers")
def answer_question(
    session_id: int,
    payload: PracticeAnswerIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    session = _owned_session(db, session_id, user.id)
    if session.status != _ACTIVE_STATUS or session.superseded_at:
        raise HTTPException(status_code=409, detail="该练习已结束，不能继续作答")
    if payload.position != session.current_position:
        raise HTTPException(status_code=400, detail="题目位置已变化，请刷新后重试")

    question = (
        db.query(PracticeQuestion)
        .filter(
            PracticeQuestion.session_id == session.id,
            PracticeQuestion.position == payload.position,
        )
        .first()
    )
    if not question:
        raise HTTPException(status_code=400, detail="题目不存在")

    try:
        data = json.loads(question.payload or "{}")
    except (json.JSONDecodeError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    options = data.get("options") or []
    correct_idx = data.get("answer_idx")
    if not isinstance(correct_idx, int) or correct_idx < 0:
        raise HTTPException(status_code=500, detail="题目数据异常")

    if question.selected_idx is not None:
        return {
            "position": question.position,
            "selected_idx": question.selected_idx,
            "correct_idx": correct_idx,
            "is_correct": bool(question.is_correct),
            "already_answered": True,
            "inserted_retries": [],
            "session": _summary(session),
        }

    if payload.selected_idx < 0 or payload.selected_idx >= len(options):
        raise HTTPException(status_code=400, detail="选项不合法")

    is_correct = payload.selected_idx == correct_idx
    question.selected_idx = payload.selected_idx
    question.is_correct = 1 if is_correct else 0
    question.answered_at = now_str()

    inserted: list[dict] = []
    if question.kind == "original":
        session.answered_count = (session.answered_count or 0) + 1
        if is_correct:
            session.correct_count = (session.correct_count or 0) + 1
            crud.advance_wrong_mark(db, question.word_id, user.id, commit=False)
        else:
            session.wrong_count = (session.wrong_count or 0) + 1
            crud.add_mark(
                db,
                question.word_id,
                "wrong",
                increment=True,
                user_id=user.id,
                commit=False,
            )
            total = (
                db.query(func.count(PracticeQuestion.id))
                .filter(PracticeQuestion.session_id == session.id)
                .scalar()
                or 0
            )
            previous = question.position
            for retry_no in range(1, 4):
                gap = 3 + random.randint(0, 2)
                insert_at = min(previous + gap, total)
                _shift_positions(db, session.id, insert_at, 1)
                retry_data = _retry_payload(data)
                db.add(
                    PracticeQuestion(
                        session_id=session.id,
                        position=insert_at,
                        kind="retry",
                        retry_no=retry_no,
                        origin_question_id=question.id,
                        word_id=question.word_id,
                        question_type=question.question_type,
                        payload=json.dumps(retry_data, ensure_ascii=False),
                        selected_idx=None,
                        is_correct=None,
                        answered_at="",
                    )
                )
                total += 1
                previous = insert_at
                retry_out = dict(retry_data)
                retry_out.update(
                    {
                        "position": insert_at,
                        "kind": "retry",
                        "retry_no": retry_no,
                        "selected_idx": None,
                        "is_correct": None,
                        "answered_at": "",
                    }
                )
                inserted.append(
                    {
                        "position": insert_at,
                        "kind": "retry",
                        "retry_no": retry_no,
                        "question": retry_out,
                    }
                )

    session.duration_seconds = (session.duration_seconds or 0) + _clamp(
        payload.elapsed_seconds or 0, 0, 600
    )
    session.last_activity_at = now_str()
    if session.assignment_id:
        _sync_assignment_status(db, session.assignment_id, session.last_activity_at)
    db.commit()
    db.refresh(session)

    return {
        "position": question.position,
        "selected_idx": question.selected_idx,
        "correct_idx": correct_idx,
        "is_correct": is_correct,
        "already_answered": False,
        "inserted_retries": inserted,
        "session": _summary(session),
    }


@router.post("/sessions/{session_id}/advance")
def advance_session(
    session_id: int,
    payload: PracticeAdvanceIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    session = _owned_session(db, session_id, user.id)
    if session.status == "completed":
        return {"status": session.status, "current_position": session.current_position, "session": _summary(session)}
    if session.status != _ACTIVE_STATUS or session.superseded_at:
        raise HTTPException(status_code=400, detail="该练习已结束")
    if session.current_position > payload.position:
        return {"status": session.status, "current_position": session.current_position, "session": _summary(session)}
    if payload.position != session.current_position:
        raise HTTPException(status_code=400, detail="题目位置已变化，请刷新后重试")

    question = (
        db.query(PracticeQuestion)
        .filter(
            PracticeQuestion.session_id == session.id,
            PracticeQuestion.position == payload.position,
        )
        .first()
    )
    if not question or question.selected_idx is None:
        raise HTTPException(status_code=400, detail="请先完成当前题目")

    total = (
        db.query(func.count(PracticeQuestion.id))
        .filter(PracticeQuestion.session_id == session.id)
        .scalar()
        or 0
    )
    next_position = payload.position + 1
    stamp = now_str()
    if next_position >= total:
        session.status = "completed"
        session.current_position = total
        session.finished_at = stamp
        if session.assignment_id:
            _sync_assignment_status(db, session.assignment_id, stamp)
    else:
        session.current_position = next_position
    session.last_activity_at = stamp
    db.commit()
    db.refresh(session)
    return {
        "status": session.status,
        "current_position": session.current_position,
        "session": _summary(session),
    }


@router.post("/sessions/{session_id}/abandon")
def abandon_session(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    session = _owned_session(db, session_id, user.id)
    if session.status != _ACTIVE_STATUS or session.superseded_at:
        raise HTTPException(status_code=400, detail="该练习已结束")
    stamp = now_str()
    session.status = "abandoned"
    session.finished_at = stamp
    session.last_activity_at = stamp
    db.commit()
    db.refresh(session)
    return {"status": session.status, "session": _summary(session)}


@router.get("/sessions")
def list_sessions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str = Query(""),
    mode: str = Query(""),
    from_: str = Query("", alias="from"),
    to: str = Query(""),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    if status and status not in ("completed", "abandoned", "interrupted"):
        raise HTTPException(status_code=400, detail="无效的状态筛选")
    query = db.query(PracticeSession).filter(
        PracticeSession.user_id == user.id,
        PracticeSession.deleted_at == "",
    )

    if status:
        query = query.filter(PracticeSession.status == status)
    if mode:
        query = query.filter(PracticeSession.mode == mode)
    if from_:
        query = query.filter(PracticeSession.started_at >= from_)
    if to:
        query = query.filter(PracticeSession.started_at <= f"{to} 23:59:59")
    total = query.count()
    rows = (
        query.order_by(PracticeSession.started_at.desc(), PracticeSession.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_summary(s) for s in rows],
    }


@router.get("/sessions/{session_id}")
def session_detail(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    session = _owned_session(db, session_id, user.id)
    rows = (
        db.query(PracticeQuestion)
        .filter(PracticeQuestion.session_id == session.id)
        .order_by(PracticeQuestion.position)
        .all()
    )
    return {
        "session": _summary(session),
        "questions": [_question_out(q) for q in rows],
        "current_position": session.current_position,
    }


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(
    session_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    session = _owned_session(db, session_id, user.id)
    stamp = now_str()
    session.deleted_at = stamp
    log_audit(
        db,
        user,
        "session.delete",
        "session",
        session.id,
        user.id,
        {
            "assignment_id": session.assignment_id,
            "status": session.status,
            "question_count": session.question_count,
        },
        request,
    )
    db.commit()
    return Response(status_code=204)
