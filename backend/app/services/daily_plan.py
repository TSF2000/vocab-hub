# -*- coding: utf-8 -*-
"""每日复习计划：规则预筛 + 本地模型取舍。

规则负责全部数值计算，模型只从候选词里挑选并写一句理由。模型缺失、
不可达、超时、返回非法 JSON/候选外 ID/数量不合格时，整单退回规则 Top N。
"""
import json
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, time as dt_time, timedelta

from sqlalchemy import case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config
from ..models import (
    Assignment,
    AssignmentItem,
    DailyReviewPlan,
    DailyReviewPlanItem,
    Lesson,
    PracticeQuestion,
    PracticeSession,
    StudentProfile,
    User,
    Word,
    WordMark,
)
from ..timeutil import now, now_str, today_str
from . import llm_settings

TARGET_COUNT = 12
MAX_CANDIDATES = 40
DUE_CAP = 30
RECENT_DAYS = 14
PROMPT_VERSION = "drp-v1"

_NO_REDIRECT = urllib.request.HTTPRedirectHandler()
_NO_REDIRECT.redirect_request = lambda self, req, fp, code, msg, headers, newurl: None
_OPENER = urllib.request.build_opener(_NO_REDIRECT)


class PlanModelError(Exception):
    """模型路径失败，reason 会写入 degrade_reason。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _parse_date(raw: str):
    try:
        return datetime.strptime((raw or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _recent_answers(db: Session, user_id: int) -> dict[int, dict]:
    cutoff = (now() - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d 00:00:00")
    wrong_expr = func.sum(case((PracticeQuestion.is_correct == 0, 1), else_=0))
    rows = (
        db.query(
            PracticeQuestion.word_id,
            wrong_expr.label("wrong"),
            func.max(PracticeQuestion.answered_at).label("last_at"),
        )
        .join(PracticeSession, PracticeSession.id == PracticeQuestion.session_id)
        .filter(
            PracticeSession.user_id == user_id,
            PracticeSession.deleted_at == "",
            PracticeQuestion.answered_at >= cutoff,
        )
        .group_by(PracticeQuestion.word_id)
        .all()
    )
    return {
        int(word_id): {"wrong": int(wrong or 0), "last_at": last_at or ""}
        for word_id, wrong, last_at in rows
    }


def _context(db: Session, user_id: int) -> tuple[set[int], set[int]]:
    """Return (words in open assignments, words tied to lessons within 3 days)."""
    rows = (
        db.query(AssignmentItem.word_id, Assignment.lesson_id)
        .join(Assignment, Assignment.id == AssignmentItem.assignment_id)
        .filter(
            Assignment.student_id == user_id,
            Assignment.status.in_(("assigned", "in_progress")),
        )
        .all()
    )
    words = {int(word_id) for word_id, _ in rows}
    lesson_ids = {int(lesson_id) for _, lesson_id in rows if lesson_id}

    naive_today = now().replace(tzinfo=None)
    start = datetime.combine(naive_today.date(), dt_time.min)
    end = start + timedelta(days=3)
    upcoming = set()
    if lesson_ids:
        upcoming = {
            int(row[0])
            for row in db.query(Lesson.id)
            .filter(
                Lesson.id.in_(lesson_ids),
                Lesson.status == "scheduled",
                Lesson.starts_at >= start,
                Lesson.starts_at <= end,
            )
            .all()
        }
    lesson_words = {
        int(word_id)
        for word_id, lesson_id in rows
        if lesson_id and int(lesson_id) in upcoming
    }
    return words, lesson_words


def _rule_score(
    *,
    due: bool,
    wrong_count: int,
    overdue_days: int,
    days_since_last: int,
    correct_streak: int,
    in_assignment: bool,
    in_lesson: bool,
    recent_wrong: int,
) -> int:
    score = 0
    if due:
        score += 40
    score += min(max(wrong_count, 0), 5) * 6
    score += min(max(overdue_days, 0), 14)
    score += min(max(days_since_last, 0), 30) // 2
    if correct_streak == 0:
        score += 8
    if in_assignment:
        score += 6
    if in_lesson:
        score += 4
    score += min(max(recent_wrong, 0), 3) * 3
    return score


def _reason(c: dict) -> str:
    parts = []
    if c["due"]:
        if c["overdue_days"] > 0:
            parts.append(f"已到期 {c['overdue_days']} 天")
        elif c["due_at"]:
            parts.append("今天到期")
        else:
            parts.append("已到期")
    if c["wrong_count"]:
        parts.append(f"错 {c['wrong_count']} 次")
    if c["days_since_last"] >= 7:
        parts.append(f"{c['days_since_last']} 天未复习")
    if c["in_assignment"] and len(parts) < 2:
        parts.append("本周作业词")
    if c["in_lesson"] and len(parts) < 2:
        parts.append("近期课时相关")
    text = " · ".join(parts[:2]) or "近期易错"
    return text[:40]


def build_candidates(db: Session, user_id: int) -> list[dict]:
    """Rule prefilter: at most 40 words, due bucket first."""
    familiar = {
        int(row[0])
        for row in db.query(WordMark.word_id)
        .filter(WordMark.user_id == user_id, WordMark.kind == "familiar")
        .all()
    }
    marks = {
        int(mark.word_id): mark
        for mark in db.query(WordMark)
        .filter(WordMark.user_id == user_id, WordMark.kind == "wrong")
        .all()
    }
    recent = _recent_answers(db, user_id)
    assignment_words, lesson_words = _context(db, user_id)

    word_ids = set(marks) | {wid for wid, data in recent.items() if data["wrong"] > 0}
    word_ids -= familiar
    if not word_ids:
        return []

    words = (
        db.query(Word)
        .filter(
            Word.id.in_(word_ids),
            or_(Word.deleted_at == "", Word.deleted_at.is_(None)),
        )
        .all()
    )

    today = now().date()
    stamp = now_str()
    due_items, other_items = [], []
    for word in words:
        mark = marks.get(int(word.id))
        recent_info = recent.get(int(word.id), {})
        wrong_count = int(mark.wrong_count or 0) if mark else 0
        due_at = (mark.due_at or "") if mark else ""
        last_at = (mark.last_at or "") if mark else recent_info.get("last_at", "")
        due = not due_at or due_at <= stamp
        due_date = _parse_date(due_at)
        overdue_days = max(0, (today - due_date).days) if due_date else 0
        last_date = _parse_date(last_at)
        days_since = max(0, (today - last_date).days) if last_date else 30
        in_assignment = int(word.id) in assignment_words
        in_lesson = int(word.id) in lesson_words
        item = {
            "word": word,
            "word_id": int(word.id),
            "wrong_count": wrong_count,
            "due": due,
            "due_at": due_at,
            "last_at": last_at,
            "days_since_last": days_since,
            "overdue_days": overdue_days,
            "correct_streak": int(mark.correct_streak or 0) if mark else 0,
            "recent_wrong": int(recent_info.get("wrong") or 0),
            "in_assignment": in_assignment,
            "in_lesson": in_lesson,
        }
        item["rule_score"] = _rule_score(
            due=due,
            wrong_count=wrong_count,
            overdue_days=overdue_days,
            days_since_last=days_since,
            correct_streak=item["correct_streak"],
            in_assignment=in_assignment,
            in_lesson=in_lesson,
            recent_wrong=item["recent_wrong"],
        )
        (due_items if due else other_items).append(item)

    def order(c):
        return (
            -c["rule_score"],
            c["due_at"] or "0000-00-00 00:00:00",
            -c["wrong_count"],
            c["last_at"] or "",
            c["word_id"],
        )

    due_items.sort(key=order)
    other_items.sort(key=order)
    result = due_items[:DUE_CAP]
    if len(result) < MAX_CANDIDATES:
        result += other_items[: MAX_CANDIDATES - len(result)]
    return result


def _model_payload(candidates: list[dict]) -> dict:
    return {
        "date": today_str(),
        "target_count": min(TARGET_COUNT, len(candidates)),
        "rules": [
            "优先选择已到期、错误次数多、久未复习的词",
            "兼顾未完成作业和近期课时相关的词",
            "理由使用简体中文，不超过 20 个字，只引用给定数据",
        ],
        "candidates": [
            {
                "word_id": c["word_id"],
                "word": c["word"].word,
                "cn": c["word"].cn or "",
                "wrong_count": c["wrong_count"],
                "due": c["due_at"],
                "overdue_days": c["overdue_days"],
                "days_since_last_wrong": c["days_since_last"],
                "correct_streak": c["correct_streak"],
                "in_open_assignment": c["in_assignment"],
                "in_upcoming_lesson": c["in_lesson"],
                "rule_score": c["rule_score"],
            }
            for c in candidates
        ],
    }


def _extract_json(text: str) -> dict:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else ""
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise PlanModelError("invalid_json")
    try:
        obj = json.loads(cleaned[start : end + 1])
    except Exception as exc:  # noqa: BLE001
        raise PlanModelError("invalid_json") from exc
    if not isinstance(obj, dict):
        raise PlanModelError("invalid_schema")
    return obj


def _validate_picks(obj: dict, candidates: list[dict]) -> list[dict]:
    picks = obj.get("picks")
    if not isinstance(picks, list):
        raise PlanModelError("invalid_schema")
    allowed = {c["word_id"] for c in candidates}
    seen = set()
    cleaned = []
    for item in picks:
        if not isinstance(item, dict):
            raise PlanModelError("invalid_schema")
        try:
            word_id = int(item.get("word_id"))
        except (TypeError, ValueError) as exc:
            raise PlanModelError("invalid_schema") from exc
        reason = " ".join(str(item.get("reason") or "").split())
        if not reason or word_id not in allowed or word_id in seen:
            raise PlanModelError("invalid_ids" if word_id not in allowed else "invalid_schema")
        seen.add(word_id)
        cleaned.append({"word_id": word_id, "reason": reason[:40]})

    if len(candidates) >= 10:
        if not (10 <= len(cleaned) <= 15):
            raise PlanModelError("count_out_of_range")
    elif len(cleaned) != len(candidates):
        raise PlanModelError("count_out_of_range")
    return cleaned


def _call_model(
    candidates: list[dict],
    student: User,
    profile: StudentProfile | None,
    snap: dict,
) -> list[dict]:
    base = (snap.get("base_url") or "").strip().rstrip("/")
    model = (snap.get("model") or "").strip()
    if not base or not model:
        raise PlanModelError("model_missing")

    payload_data = _model_payload(candidates)
    if profile:
        payload_data["student"] = {
            "stage": profile.stage or "",
            "grade": profile.grade or "",
            "target_exam": profile.target_exam or "",
        }
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是一名英语词汇复习助手。你只能从给定的候选词中选择今天要复习的词，"
                    "不能添加候选之外的词，不能编造词义或学习数据。候选中的数字已经算好，"
                    "不要重新计算或修改数字。只输出 JSON，不要 Markdown，不要解释。"
                ),
            },
            {
                "role": "user",
                "content": json.dumps(payload_data, ensure_ascii=False),
            },
        ],
        "temperature": 0.2,
        "max_tokens": 1200,
        "stream": False,
    }
    try:
        request = urllib.request.Request(
            f"{base}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "vocab-hub/1.0"},
            method="POST",
        )
    except (TypeError, ValueError) as exc:
        raise PlanModelError("invalid_url") from exc
    try:
        with _OPENER.open(request, timeout=config.DAILY_PLAN_TIMEOUT) as resp:
            body = resp.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise PlanModelError("http_error") from exc
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise PlanModelError("timeout") from exc
        raise PlanModelError("unreachable") from exc
    except (socket.timeout, TimeoutError) as exc:
        raise PlanModelError("timeout") from exc
    except Exception as exc:  # noqa: BLE001
        raise PlanModelError("unreachable") from exc

    try:
        data = json.loads(body.decode("utf-8", "ignore"))
    except Exception as exc:  # noqa: BLE001
        raise PlanModelError("invalid_json") from exc
    choices = (data or {}).get("choices") or []
    content = ((choices[0] or {}).get("message") or {}).get("content") if choices else ""
    if not str(content or "").strip():
        raise PlanModelError("empty_content")
    return _validate_picks(_extract_json(str(content)), candidates)


def _rule_picks(candidates: list[dict]) -> list[dict]:
    return [
        {"word_id": c["word_id"], "reason": _reason(c)}
        for c in candidates[: min(TARGET_COUNT, len(candidates))]
    ]


def _insert_plan(
    db: Session,
    student: User,
    plan_date: str,
    candidates: list[dict],
    picks: list[dict],
    *,
    mode: str,
    degraded: bool,
    degrade_reason: str,
    base_url: str,
    model_name: str,
    latency_ms: int,
) -> DailyReviewPlan:
    stamp = now_str()
    by_word = {c["word_id"]: c for c in candidates}
    plan = DailyReviewPlan(
        student_id=student.id,
        plan_date=plan_date,
        status="ready" if picks else "empty",
        mode=mode,
        degraded=1 if degraded else 0,
        degrade_reason=degrade_reason[:64],
        model_base_url=(base_url or "")[:200],
        model_name=(model_name or "")[:128],
        prompt_version=PROMPT_VERSION,
        candidate_count=len(candidates),
        item_count=len(picks),
        latency_ms=latency_ms,
        generated_at=stamp,
        created_at=stamp,
        updated_at=stamp,
    )
    db.add(plan)
    db.flush()
    for seq, pick in enumerate(picks):
        c = by_word[pick["word_id"]]
        db.add(
            DailyReviewPlanItem(
                plan_id=plan.id,
                word_id=pick["word_id"],
                seq=seq,
                reason=pick["reason"][:80],
                rule_score=c["rule_score"],
                wrong_count=c["wrong_count"],
                due_at=c["due_at"][:32],
                last_wrong_at=c["last_at"][:32],
                selected_by=mode,
            )
        )
    db.commit()
    db.refresh(plan)
    return plan


def _create_plan(db: Session, student: User, plan_date: str) -> DailyReviewPlan:
    candidates = build_candidates(db, student.id)
    try:
        # 读取配置失败也只影响本次生成，不能让接口 500
        snap = llm_settings.snapshot()
    except Exception:  # noqa: BLE001
        snap = {}
    base_url = (snap.get("base_url") or "").rstrip("/")
    model_name = (snap.get("model") or "").strip()

    if not candidates:
        return _insert_plan(
            db,
            student,
            plan_date,
            [],
            [],
            mode="rule",
            degraded=False,
            degrade_reason="",
            base_url=base_url,
            model_name=model_name,
            latency_ms=0,
        )

    started = time.monotonic()
    degrade_reason = ""
    picks: list[dict] = []
    try:
        picks = _call_model(candidates, student, db.get(StudentProfile, student.id), snap)
    except PlanModelError as exc:
        degrade_reason = exc.reason
    except Exception:  # noqa: BLE001 - 任何模型路径异常都退回规则
        degrade_reason = "unexpected"

    latency = int((time.monotonic() - started) * 1000)
    if degrade_reason:
        return _insert_plan(
            db,
            student,
            plan_date,
            candidates,
            _rule_picks(candidates),
            mode="rule",
            degraded=True,
            degrade_reason=degrade_reason,
            base_url=base_url,
            model_name=model_name,
            latency_ms=latency,
        )
    return _insert_plan(
        db,
        student,
        plan_date,
        candidates,
        picks,
        mode="model",
        degraded=False,
        degrade_reason="",
        base_url=base_url,
        model_name=model_name,
        latency_ms=latency,
    )


def sync_status(db: Session, plan: DailyReviewPlan) -> None:
    if not plan.practice_session_id or plan.status in ("completed", "empty"):
        return
    session = db.get(PracticeSession, plan.practice_session_id)
    if not session or session.status != "completed":
        return
    plan.status = "completed"
    plan.completed_at = session.finished_at or now_str()
    plan.updated_at = now_str()
    db.commit()


def get_plan(
    db: Session,
    student: User,
    *,
    plan_date: str | None = None,
    create: bool = True,
) -> DailyReviewPlan | None:
    date = plan_date or today_str()
    plan = (
        db.query(DailyReviewPlan)
        .filter(
            DailyReviewPlan.student_id == student.id,
            DailyReviewPlan.plan_date == date,
        )
        .first()
    )
    if plan:
        sync_status(db, plan)
        return plan
    if not create or date != today_str() or student.status != "active":
        return None
    try:
        return _create_plan(db, student, date)
    except IntegrityError:
        db.rollback()
        plan = (
            db.query(DailyReviewPlan)
            .filter(
                DailyReviewPlan.student_id == student.id,
                DailyReviewPlan.plan_date == date,
            )
            .first()
        )
        if plan:
            sync_status(db, plan)
        return plan


def plan_word_ids(db: Session, plan: DailyReviewPlan) -> list[int]:
    rows = (
        db.query(DailyReviewPlanItem.word_id, Word.deleted_at)
        .join(Word, Word.id == DailyReviewPlanItem.word_id)
        .filter(DailyReviewPlanItem.plan_id == plan.id)
        .order_by(DailyReviewPlanItem.seq)
        .all()
    )
    return [int(word_id) for word_id, deleted in rows if not deleted]


def serialize(db: Session, plan: DailyReviewPlan, *, include_details: bool = False) -> dict:
    rows = (
        db.query(DailyReviewPlanItem, Word)
        .join(Word, Word.id == DailyReviewPlanItem.word_id)
        .filter(
            DailyReviewPlanItem.plan_id == plan.id,
            or_(Word.deleted_at == "", Word.deleted_at.is_(None)),
        )
        .order_by(DailyReviewPlanItem.seq)
        .all()
    )
    data = {
        "id": plan.id,
        "plan_date": plan.plan_date,
        "status": plan.status,
        "mode": plan.mode,
        "degraded": bool(plan.degraded),
        "item_count": len(rows),
        "generated_at": plan.generated_at,
        "practice_session_id": plan.practice_session_id,
        "started_at": plan.started_at,
        "completed_at": plan.completed_at,
    }
    if include_details:
        data.update(
            {
                "degrade_reason": plan.degrade_reason,
                "model_name": plan.model_name,
                "candidate_count": plan.candidate_count,
                "latency_ms": plan.latency_ms,
            }
        )
    items = [
        {
            "word_id": int(item.word_id),
            "word": word.word,
            "ipa": word.ipa or "",
            "cn": word.cn or "",
            "seq": int(item.seq),
            "reason": item.reason or "",
            "selected_by": item.selected_by or "rule",
        }
        for item, word in rows
    ]
    return {"plan": data, "items": items}
