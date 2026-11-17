# -*- coding: utf-8 -*-
"""SQLAlchemy database setup."""
import os
import re

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base

from . import config

os.makedirs(config.DATA_DIR, exist_ok=True)


def _build_engine():
    """SQLite uses thread-agnostic connections; MySQL needs a resilient pool."""
    if config.DB_URL.startswith("sqlite"):
        return create_engine(
            config.DB_URL,
            connect_args={"check_same_thread": False},
            echo=False,
        )
    return create_engine(
        config.DB_URL,
        pool_pre_ping=True,
        pool_recycle=3600,
        echo=False,
    )


engine = _build_engine()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def source_files() -> dict[int, str]:
    """Map list_no -> material file name found in FILES_DIR."""
    mapping: dict[int, str] = {}
    if not os.path.isdir(config.FILES_DIR):
        return mapping
    for name in sorted(os.listdir(config.FILES_DIR)):
        m = re.match(r"list[_\-\s]?(\d+)", name, re.I)
        if not m:
            continue
        no = int(m.group(1))
        if no not in mapping or "word" in name.lower():
            mapping[no] = name
    return mapping


def _migrate(conn) -> None:
    """Lightweight schema upgrades for existing databases."""
    cols = {col["name"] for col in inspect(conn).get_columns("words")}
    if "source" not in cols:
        conn.execute(text("ALTER TABLE words ADD COLUMN source VARCHAR(255) DEFAULT ''"))
    if "roots_data" not in cols:
        # MySQL 8.0.13 之前不允许 TEXT 列设置默认值
        if conn.dialect.name == "mysql":
            conn.execute(text("ALTER TABLE words ADD COLUMN roots_data TEXT NULL"))
        else:
            conn.execute(
                text("ALTER TABLE words ADD COLUMN roots_data TEXT DEFAULT '{}'")
            )

    mapping = source_files()
    if mapping:
        rows = conn.execute(
            text("SELECT id, list_no FROM words WHERE source IS NULL OR source = ''")
        ).fetchall()
        for word_id, list_no in rows:
            name = mapping.get(list_no)
            if name:
                conn.execute(
                    text("UPDATE words SET source = :name WHERE id = :wid"),
                    {"name": name, "wid": word_id},
                )


def init_db():
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        _migrate(conn)
