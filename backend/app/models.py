# -*- coding: utf-8 -*-
"""SQLAlchemy models."""
import json

from sqlalchemy import (
    Column,
    DateTime,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)

from .database import Base
from .timeutil import now

_MYSQL = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


class Word(Base):
    __tablename__ = "words"
    __table_args__ = {
        "mysql_charset": "utf8mb4",
        "mysql_collate": "utf8mb4_unicode_ci",
    }

    id = Column(Integer, primary_key=True, autoincrement=True)
    list_no = Column(Integer, nullable=False, index=True)
    seq = Column(Integer, default=0)  # position inside its list, starting from 1
    word = Column(String(255), nullable=False, index=True)
    norm_key = Column(String(255), default="", index=True)  # L1 merge key, see services/word_merge.py
    ipa = Column(String(255), default="")
    pos = Column(Text, default="[]")  # JSON array string, e.g. ["n.","v."]
    cn = Column(Text, default="")
    senses_data = Column(Text, default="[]")  # JSON: [{"pos":"vt.","cn":["描述","描写"]}]
    roots = Column(Text, default="")
    roots_data = Column(Text, default="{}")  # structured JSON: parts / explanation / kin / source
    kin = Column(Text, default="")
    example_en = Column(Text, default="")
    example_zh = Column(Text, default="")
    example_hw = Column(String(255), default="")
    source = Column(String(255), default="")  # original material file, e.g. List 20.pdf
    created_at = Column(String(32), default="")
    deleted_at = Column(String(32), default="", index=True)

    def __repr__(self):
        return f"<Word {self.list_no}.{self.word}>"

    @property
    def senses(self) -> list[dict]:
        try:
            data = json.loads(self.senses_data or "[]")
        except (json.JSONDecodeError, TypeError):
            return []
        return data if isinstance(data, list) else []


class WordSource(Base):
    """Every PDF (source, list_no, seq) a word was imported from."""

    __tablename__ = "word_sources"
    __table_args__ = (
        UniqueConstraint("word_id", "source", "seq", name="uq_word_source"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    word_id = Column(Integer, nullable=False, index=True)
    source = Column(String(255), default="", index=True)
    list_no = Column(Integer, default=0)
    seq = Column(Integer, default=0)
    created_at = Column(String(32), default="")


class FileDir(Base):
    """A logical folder in the material library.

    Directories only exist in the database; the file bytes stay flat in
    FILES_DIR so moving a file is a single-row update.
    """

    __tablename__ = "file_dirs"
    __table_args__ = (
        UniqueConstraint("name", name="uq_file_dir_name"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(64), nullable=False, index=True)
    created_by = Column(Integer, nullable=False, default=0)
    created_by_name = Column(String(64), nullable=False, default="")
    created_at = Column(String(32), default="")


class SourceFile(Base):
    """A downloadable material file registered in the library.

    The file bytes live in FILES_DIR; this row keeps the library listing
    stable and will carry the uploader for future access control.
    """

    __tablename__ = "source_files"
    __table_args__ = _MYSQL

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True, index=True)
    ext = Column(String(16), default="")
    size = Column(Integer, default=0)
    list_no = Column(Integer, default=0)
    dir_id = Column(Integer, nullable=False, default=0, index=True)  # 0 = 未分类
    imported_by = Column(Integer, nullable=False, default=0, index=True)
    imported_by_name = Column(String(64), nullable=False, default="")
    created_at = Column(String(32), default="")


class User(Base):
    """Login account. Deletion is logical: deleted_at is set and data is kept."""

    __tablename__ = "users"
    __table_args__ = _MYSQL

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(16), nullable=False, default="user", index=True)  # admin | teacher | student
    status = Column(String(16), nullable=False, default="active", index=True)  # active | suspended | graduated
    must_change_password = Column(Integer, nullable=False, default=0)
    created_by = Column(Integer, nullable=False, default=0)
    created_at = Column(String(32), default="")
    last_login_at = Column(String(32), default="")
    password_changed_at = Column(String(32), default="")
    deleted_at = Column(String(32), default="")


class StudentProfile(Base):
    """Student-specific attributes; one main teacher per student for now."""

    __tablename__ = "student_profiles"
    __table_args__ = _MYSQL

    user_id = Column(Integer, primary_key=True)
    teacher_id = Column(Integer, nullable=False, index=True)
    display_name = Column(String(64), default="")
    stage_grade = Column(String(64), default="")  # 单一「阶段/年级」字段
    stage = Column(String(16), default="")  # 历史字段，只读保留
    grade = Column(String(16), default="")  # 历史字段，只读保留
    target_exam = Column(String(64), default="")  # 历史字段，仅保留数据
    target_date = Column(String(32), default="")  # 历史字段，仅保留数据
    textbook = Column(String(128), default="")  # 历史字段，仅保留数据
    qq = Column(String(32), default="")
    wechat = Column(String(64), default="")
    email = Column(String(128), default="")
    phone = Column(String(32), default="")
    timezone = Column(String(32), default="Asia/Shanghai")
    notes = Column(Text, default="")
    created_at = Column(String(32), default="")
    updated_at = Column(String(32), default="")


class WordList(Base):
    """A curated list of words; words keep their home list via list_no/source."""

    __tablename__ = "word_lists"
    __table_args__ = (
        UniqueConstraint("source", "list_no", name="uq_word_list_source_no"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(128), default="")
    curriculum_name = Column(String(128), default="")
    stage = Column(String(16), default="")
    list_no = Column(Integer, nullable=False, index=True)
    source = Column(String(255), default="", index=True)
    created_at = Column(String(32), default="")


class Assignment(Base):
    """A word-list assignment for one student."""

    __tablename__ = "assignments"
    __table_args__ = (
        Index("ix_assignments_student_status", "student_id", "status"),
        Index("ix_assignments_teacher_status", "teacher_id", "status"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    teacher_id = Column(Integer, nullable=False, index=True)
    student_id = Column(Integer, nullable=False, index=True)
    word_list_id = Column(Integer, nullable=False, index=True)
    title = Column(String(128), default="")
    mode = Column(String(8), nullable=False, default="mix")  # mix | en2zh | zh2en
    status = Column(String(16), nullable=False, default="assigned")  # assigned | in_progress | completed | cancelled
    assigned_at = Column(String(32), default="")
    start_at = Column(String(32), default="")  # 空 = 立即开始
    due_at = Column(String(32), default="")
    cancelled_at = Column(String(32), default="")
    target_count = Column(Integer, default=0)
    lesson_id = Column(Integer, nullable=True, index=True)
    note = Column(Text, default="")
    created_at = Column(String(32), default="")
    updated_at = Column(String(32), default="")


class AssignmentItem(Base):
    """Immutable snapshot of the words assigned to a student."""

    __tablename__ = "assignment_items"
    __table_args__ = (
        UniqueConstraint("assignment_id", "word_id", name="uq_assignment_word"),
        Index("ix_assignment_items_assignment_seq", "assignment_id", "seq"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    assignment_id = Column(Integer, nullable=False, index=True)
    word_id = Column(Integer, nullable=False, index=True)
    word = Column(String(255), default="")
    cn = Column(Text, default="")
    seq = Column(Integer, default=0)



class AuthToken(Base):
    """Opaque server-side login token; only its SHA-256 hash is stored."""

    __tablename__ = "auth_tokens"
    __table_args__ = _MYSQL

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    created_at = Column(String(32), default="")
    expires_at = Column(String(32), default="")
    revoked_at = Column(String(32), default="")


class PracticeSession(Base):
    """One translation-practice run, server-authoritative for resume."""

    __tablename__ = "practice_sessions"
    __table_args__ = (
        Index("ix_practice_user_started", "user_id", "started_at"),
        Index("ix_practice_user_status", "user_id", "status"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    status = Column(String(16), nullable=False, default="interrupted")  # interrupted | abandoned | completed
    mode = Column(String(16), default="mix")
    sources = Column(Text, default="[]")
    list_nos = Column(Text, default="[]")
    exclude_familiar = Column(Integer, default=0)
    only_wrong = Column(Integer, default=0)
    question_count = Column(Integer, default=0)
    current_position = Column(Integer, default=0)
    answered_count = Column(Integer, default=0)
    correct_count = Column(Integer, default=0)
    wrong_count = Column(Integer, default=0)
    duration_seconds = Column(Integer, default=0)
    started_at = Column(String(32), default="")
    last_activity_at = Column(String(32), default="")
    finished_at = Column(String(32), default="")
    superseded_at = Column(String(32), default="")
    assignment_id = Column(Integer, nullable=True, index=True)
    lesson_id = Column(Integer, nullable=True, index=True)
    deleted_at = Column(String(32), default="", index=True)



class PracticeQuestion(Base):
    """One question occurrence (original or retry) inside a practice session."""

    __tablename__ = "practice_questions"
    __table_args__ = (
        UniqueConstraint("session_id", "position", name="uq_practice_question_pos"),
        Index("ix_practice_questions_session_pos", "session_id", "position"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, nullable=False, index=True)
    position = Column(Integer, nullable=False)
    kind = Column(String(8), default="original")  # original | retry
    retry_no = Column(Integer, default=0)
    origin_question_id = Column(Integer, nullable=True)
    word_id = Column(Integer, nullable=False, index=True)
    question_type = Column(String(8), default="en2zh")
    payload = Column(Text, default="{}")
    selected_idx = Column(Integer, nullable=True)
    is_correct = Column(Integer, nullable=True)
    answered_at = Column(String(32), default="")


class WordMark(Base):
    """Study marks: familiar words (熟词本) and wrong answers (错题本), per user."""

    __tablename__ = "word_marks"
    __table_args__ = (
        UniqueConstraint("user_id", "word_id", "kind", name="uq_word_mark_user"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, default=0, index=True)
    word_id = Column(Integer, nullable=False, index=True)
    kind = Column(String(16), nullable=False, index=True)  # familiar | wrong
    wrong_count = Column(Integer, default=0)
    due_at = Column(String(32), default="")
    correct_streak = Column(Integer, default=0)
    created_at = Column(String(32), default="")
    last_at = Column(String(32), default="")

    def __repr__(self):
        return f"<WordMark {self.kind}:{self.word_id}>"


class LoginLog(Base):
    """Append-only login attempts. IP/UA support security investigation."""

    __tablename__ = "login_logs"
    __table_args__ = (
        Index("ix_login_logs_created", "created_at", "id"),
        Index("ix_login_logs_user_created", "user_id", "created_at"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=True, index=True)
    username_attempt = Column(String(64), default="")
    success = Column(Integer, nullable=False, default=0)
    failure_reason = Column(String(64), default="")
    ip = Column(String(45), default="")
    user_agent = Column(String(255), default="")
    device_type = Column(String(16), default="unknown")
    request_id = Column(String(36), default="")
    created_at = Column(String(32), default="")


class AuditLog(Base):
    """Append-only operation log for sensitive actions."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_created", "created_at", "id"),
        Index("ix_audit_logs_actor_created", "actor_id", "created_at"),
        Index("ix_audit_logs_target_user_created", "target_user_id", "created_at"),
        Index("ix_audit_logs_action_created", "action", "created_at"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    actor_id = Column(Integer, nullable=True, index=True)
    actor_role = Column(String(16), default="")
    action = Column(String(64), nullable=False, index=True)
    target_type = Column(String(32), default="")
    target_id = Column(Integer, nullable=True)
    target_user_id = Column(Integer, nullable=True, index=True)
    detail = Column(Text, default="{}")
    ip = Column(String(45), default="")
    user_agent = Column(String(255), default="")
    request_id = Column(String(36), default="")
    created_at = Column(String(32), default="")


class AccessLog(Base):
    """Aggregated guest traffic for public pages and public read APIs.

    One row per (day, visitor, route, status). The visitor key is a per-day
    salted hash and the IP is masked before insert, so this table never holds
    a raw address. Logged out of the request path by a background writer.
    """

    __tablename__ = "access_logs"
    __table_args__ = (
        UniqueConstraint(
            "stat_date",
            "visitor_key",
            "route_key",
            "status_code",
            name="uq_access_logs_hit",
        ),
        Index("ix_access_logs_date_route", "stat_date", "route_key"),
        Index("ix_access_logs_date_status", "stat_date", "status_code"),
        Index("ix_access_logs_visitor_date", "visitor_key", "stat_date"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    stat_date = Column(String(10), nullable=False)
    visitor_key = Column(String(32), nullable=False, default="")
    user_id = Column(Integer, nullable=True)
    route_key = Column(String(64), nullable=False, default="")
    method = Column(String(8), default="GET")
    path = Column(String(255), default="")
    referer_host = Column(String(128), default="")
    status_code = Column(SmallInteger, nullable=False, default=200)
    hit_count = Column(Integer, nullable=False, default=1)
    duration_sum = Column(Integer, nullable=False, default=0)
    first_at = Column(String(32), default="")
    last_at = Column(String(32), default="")
    ip = Column(String(45), default="")
    user_agent = Column(String(255), default="")
    device_type = Column(String(16), default="unknown")
    is_bot = Column(Integer, nullable=False, default=0)
    last_request_id = Column(String(36), default="")
    created_at = Column(String(32), default="")


class Lesson(Base):
    """One scheduled lesson between a teacher and a student.

    Times are naive Asia/Shanghai datetimes. Rescheduling updates the same
    row; every change is appended to lesson_changes.
    """

    __tablename__ = "lessons"
    __table_args__ = (
        Index("ix_lessons_teacher_start", "teacher_id", "starts_at"),
        Index("ix_lessons_student_start", "student_id", "starts_at"),
        Index("ix_lessons_status_start", "status", "starts_at"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    teacher_id = Column(Integer, nullable=False, index=True)
    student_id = Column(Integer, nullable=False, index=True)
    starts_at = Column(DateTime, nullable=False)
    ends_at = Column(DateTime, nullable=False)
    status = Column(String(16), nullable=False, default="scheduled")  # scheduled | completed | leave | cancelled
    lesson_type = Column(String(16), nullable=False, default="regular")  # regular | makeup | trial
    original_lesson_id = Column(Integer, nullable=True)
    location = Column(String(32), default="")
    note = Column(Text, default="")
    created_by = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)


class LessonChange(Base):
    """Append-only lesson history (reschedule/leave/cancel/complete/makeup)."""

    __tablename__ = "lesson_changes"
    __table_args__ = (
        Index("ix_lesson_changes_lesson_created", "lesson_id", "created_at"),
        Index("ix_lesson_changes_operator_created", "operator_id", "created_at"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    lesson_id = Column(Integer, nullable=False, index=True)
    change_type = Column(String(24), nullable=False)
    old_starts_at = Column(DateTime, nullable=True)
    old_ends_at = Column(DateTime, nullable=True)
    new_starts_at = Column(DateTime, nullable=True)
    new_ends_at = Column(DateTime, nullable=True)
    old_status = Column(String(16), nullable=True)
    new_status = Column(String(16), nullable=True)
    operator_id = Column(Integer, nullable=False, default=0)
    reason = Column(String(255), default="")
    created_at = Column(DateTime, default=now)


class AppSetting(Base):
    """Key-value application settings edited by administrators.

    Environment variables provide the defaults; rows here are the override
    layer. Deleting the rows restores the default behaviour.
    """

    __tablename__ = "app_settings"
    __table_args__ = _MYSQL

    setting_key = Column(String(64), primary_key=True)
    setting_value = Column(Text, default="")
    updated_by = Column(Integer, nullable=False, default=0)
    updated_at = Column(String(32), default="")


class DailyReviewPlan(Base):
    """One rule/model generated review plan per student per day."""

    __tablename__ = "daily_review_plans"
    __table_args__ = (
        UniqueConstraint("student_id", "plan_date", name="uq_daily_plan_student_date"),
        Index("ix_daily_plans_date_status", "plan_date", "status"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    student_id = Column(Integer, nullable=False, index=True)
    plan_date = Column(String(10), nullable=False)
    status = Column(String(16), nullable=False, default="ready")  # ready | in_progress | completed | empty
    mode = Column(String(8), nullable=False, default="rule")  # model | rule
    degraded = Column(Integer, nullable=False, default=0)
    degrade_reason = Column(String(64), default="")
    model_base_url = Column(String(200), default="")
    model_name = Column(String(128), default="")
    prompt_version = Column(String(16), default="")
    candidate_count = Column(Integer, default=0)
    item_count = Column(Integer, default=0)
    latency_ms = Column(Integer, default=0)
    practice_session_id = Column(Integer, nullable=True)
    generated_at = Column(String(32), default="")
    started_at = Column(String(32), default="")
    completed_at = Column(String(32), default="")
    created_at = Column(String(32), default="")
    updated_at = Column(String(32), default="")


class DailyReviewPlanItem(Base):
    """Immutable words, reasons and signal snapshot for one daily plan."""

    __tablename__ = "daily_review_plan_items"
    __table_args__ = (
        UniqueConstraint("plan_id", "word_id", name="uq_daily_plan_item_word"),
        Index("ix_daily_plan_items_plan_seq", "plan_id", "seq"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_id = Column(Integer, nullable=False, index=True)
    word_id = Column(Integer, nullable=False, index=True)
    seq = Column(Integer, nullable=False, default=0)
    reason = Column(String(80), default="")
    rule_score = Column(Integer, default=0)
    wrong_count = Column(Integer, default=0)
    due_at = Column(String(32), default="")
    last_wrong_at = Column(String(32), default="")
    selected_by = Column(String(8), default="rule")  # model | rule


class GenerationTask(Base):
    """One asynchronous model-generation job.

    The table doubles as the queue: workers claim pending rows atomically.
    ``execution_slot`` is a unique key (``roots#1`` / ``examples#1``) so at most
    one task per content type can run at a time across every process.
    """

    __tablename__ = "generation_tasks"
    __table_args__ = (
        UniqueConstraint("active_key", name="uq_generation_active_key"),
        UniqueConstraint("execution_slot", name="uq_generation_execution_slot"),
        Index("ix_generation_tasks_type_status", "task_type", "status"),
        Index("ix_generation_tasks_status_created", "status", "created_at"),
        Index("ix_generation_tasks_parent", "parent_id"),
        Index("ix_generation_tasks_cache", "cache_key"),
        Index("ix_generation_tasks_lease", "status", "lease_until"),
        _MYSQL,
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_type = Column(String(24), nullable=False, default="")
    status = Column(String(12), nullable=False, default="pending", index=True)
    # Only a running task holds a slot; terminal/queued rows keep NULL.
    execution_slot = Column(String(24), nullable=True)
    cancel_requested = Column(Integer, nullable=False, default=0)
    parent_id = Column(Integer, nullable=True)
    priority = Column(Integer, nullable=False, default=100)
    subject_type = Column(String(16), default="word")  # word | text | batch
    subject_id = Column(Integer, nullable=True)
    subject_key = Column(String(191), default="")
    cache_key = Column(String(191), nullable=False, default="")
    active_key = Column(String(191), nullable=True)
    provider = Column(String(16), default="auto")
    prompt_version = Column(String(24), default="")
    input_json = Column(Text, default="{}")
    result_json = Column(Text, default="")
    progress_total = Column(Integer, nullable=False, default=0)
    progress_done = Column(Integer, nullable=False, default=0)
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=2)
    next_run_at = Column(String(32), default="")
    error_code = Column(String(32), default="")
    error_message = Column(String(255), default="")
    worker_id = Column(String(64), default="")
    lease_until = Column(String(32), default="")
    model_name = Column(String(128), default="")
    model_base_url = Column(String(200), default="")
    created_by = Column(Integer, nullable=False, default=0)
    created_at = Column(String(32), default="")
    started_at = Column(String(32), default="")
    finished_at = Column(String(32), default="")
    updated_at = Column(String(32), default="")

