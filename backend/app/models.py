# -*- coding: utf-8 -*-
"""SQLAlchemy models."""
from sqlalchemy import Column, Index, Integer, String, Text, UniqueConstraint

from .database import Base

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
    ipa = Column(String(255), default="")
    pos = Column(Text, default="[]")  # JSON array string, e.g. ["n.","v."]
    cn = Column(Text, default="")
    roots = Column(Text, default="")
    roots_data = Column(Text, default="{}")  # structured JSON: parts / explanation / kin / source
    kin = Column(Text, default="")
    example_en = Column(Text, default="")
    example_zh = Column(Text, default="")
    example_hw = Column(String(255), default="")
    source = Column(String(255), default="")  # original material file, e.g. List 20.pdf
    created_at = Column(String(32), default="")

    def __repr__(self):
        return f"<Word {self.list_no}.{self.word}>"


class User(Base):
    """Login account. Deletion is logical: deleted_at is set and data is kept."""

    __tablename__ = "users"
    __table_args__ = _MYSQL

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(16), nullable=False, default="user", index=True)  # admin | user
    created_at = Column(String(32), default="")
    last_login_at = Column(String(32), default="")
    password_changed_at = Column(String(32), default="")
    deleted_at = Column(String(32), default="")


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
