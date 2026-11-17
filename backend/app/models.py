# -*- coding: utf-8 -*-
"""SQLAlchemy models."""
from sqlalchemy import Column, Integer, String, Text, UniqueConstraint

from .database import Base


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


class WordMark(Base):
    """Study marks: familiar words (熟词本) and wrong answers (错题本)."""

    __tablename__ = "word_marks"
    __table_args__ = (
        UniqueConstraint("word_id", "kind", name="uq_word_mark"),
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    word_id = Column(Integer, nullable=False, index=True)
    kind = Column(String(16), nullable=False, index=True)  # familiar | wrong
    wrong_count = Column(Integer, default=0)
    created_at = Column(String(32), default="")
    last_at = Column(String(32), default="")

    def __repr__(self):
        return f"<WordMark {self.kind}:{self.word_id}>"
