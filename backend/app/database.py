# -*- coding: utf-8 -*-
"""SQLAlchemy database setup."""
import os
import re

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, declarative_base

from . import config

os.makedirs(config.DATA_DIR, exist_ok=True)


def _sqlite_engine():
    return create_engine(
        config.SQLITE_URL,
        connect_args={"check_same_thread": False},
        echo=False,
    )


def _build_engine():
    """SQLite uses thread-agnostic connections; MySQL needs a resilient pool.

    未配置 MySQL 时直接使用 SQLite；配置了但连接失败时打印原因并回退到
    SQLite，保证服务仍能启动，修复配置后重启即可切回 MySQL。
    """
    if not os.environ.get("VOCAB_DB_URL"):
        print(f"[db] 未配置 VOCAB_DB_URL，使用 SQLite：{config.SQLITE_URL}")
        return _sqlite_engine()

    if config.DB_URL.startswith("sqlite"):
        return _sqlite_engine()

    safe_url = make_url(config.DB_URL).render_as_string(hide_password=True)
    mysql_engine = create_engine(
        config.DB_URL,
        pool_pre_ping=True,
        pool_recycle=3600,
        echo=False,
    )
    try:
        with mysql_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - 启动阶段兜底
        mysql_engine.dispose()
        print(f"[db] MySQL 连接失败：{type(exc).__name__}: {exc}")
        print(f"[db] 目标：{safe_url}")
        print(f"[db] 已回退到 SQLite：{config.SQLITE_URL}")
        print("[db] 修复 VOCAB_DB_URL 后重启服务即可切回 MySQL；期间写入会落在 SQLite。")
        return _sqlite_engine()

    print(f"[db] 使用 MySQL：{safe_url}")
    return mysql_engine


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


def _word_marks_columns(conn) -> set[str]:
    return {col["name"] for col in inspect(conn).get_columns("word_marks")}


def _word_marks_indexes(conn) -> set[str]:
    try:
        return {idx["name"] for idx in inspect(conn).get_indexes("word_marks")}
    except Exception:
        return set()


def _migrate_word_marks(conn) -> None:
    """Add user_id and rebuild the unique key as (user_id, word_id, kind).

    SQLite cannot drop a table constraint in place, so the table is rebuilt.
    MySQL only needs index changes. The function is idempotent.
    """
    if "word_marks" not in inspect(conn).get_table_names():
        return

    tables = set(inspect(conn).get_table_names())
    if "word_marks_legacy" in tables:
        # Recover from an interrupted earlier rebuild.
        if "word_marks" not in tables:
            conn.execute(text("ALTER TABLE word_marks_legacy RENAME TO word_marks"))
        elif "user_id" in _word_marks_columns(conn):
            if conn.dialect.name == "sqlite":
                conn.execute(
                    text(
                        "INSERT OR IGNORE INTO word_marks "
                        "(user_id, word_id, kind, wrong_count, created_at, last_at) "
                        "SELECT 0, word_id, kind, wrong_count, created_at, last_at "
                        "FROM word_marks_legacy"
                    )
                )
            conn.execute(text("DROP TABLE word_marks_legacy"))

    if "user_id" in _word_marks_columns(conn):
        return

    if conn.dialect.name == "sqlite":
        conn.execute(text("ALTER TABLE word_marks RENAME TO word_marks_legacy"))
        conn.execute(
            text(
                "CREATE TABLE word_marks ("
                "id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, "
                "user_id INTEGER NOT NULL DEFAULT 0, "
                "word_id INTEGER NOT NULL, "
                "kind VARCHAR(16) NOT NULL, "
                "wrong_count INTEGER, "
                "created_at VARCHAR(32), "
                "last_at VARCHAR(32), "
                "CONSTRAINT uq_word_mark_user UNIQUE (user_id, word_id, kind)"
                ")"
            )
        )
        conn.execute(
            text(
                "INSERT INTO word_marks (user_id, word_id, kind, wrong_count, created_at, last_at) "
                "SELECT 0, word_id, kind, wrong_count, created_at, last_at "
                "FROM word_marks_legacy"
            )
        )
        conn.execute(text("DROP TABLE word_marks_legacy"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_word_marks_user_id ON word_marks (user_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_word_marks_word_id ON word_marks (word_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_word_marks_kind ON word_marks (kind)"))
        return

    # MySQL / other server databases
    indexes = _word_marks_indexes(conn)
    if "uq_word_mark" in indexes:
        conn.execute(text("ALTER TABLE word_marks DROP INDEX uq_word_mark"))
    conn.execute(
        text("ALTER TABLE word_marks ADD COLUMN user_id INT NOT NULL DEFAULT 0")
    )
    if "uq_word_mark_user" not in indexes:
        conn.execute(
            text(
                "ALTER TABLE word_marks ADD UNIQUE KEY uq_word_mark_user "
                "(user_id, word_id, kind)"
            )
        )
    if "ix_word_marks_user_id" not in indexes:
        conn.execute(
            text("ALTER TABLE word_marks ADD INDEX ix_word_marks_user_id (user_id)")
        )


def _migrate_word_marks_review(conn) -> None:
    """Add due_at / correct_streak for the minimal review queue."""
    if "word_marks" not in inspect(conn).get_table_names():
        return
    columns = _word_marks_columns(conn)
    if "due_at" not in columns:
        conn.execute(
            text("ALTER TABLE word_marks ADD COLUMN due_at VARCHAR(32) DEFAULT ''")
        )
    if "correct_streak" not in columns:
        conn.execute(
            text("ALTER TABLE word_marks ADD COLUMN correct_streak INTEGER DEFAULT 0")
        )


def _ensure_admin_and_claim() -> None:
    """Create the bootstrap administrator and hand legacy marks to it."""
    from . import config
    from .models import User, WordMark
    from .services.auth import INITIAL_PASSWORD, hash_password, now_str

    db = SessionLocal()
    try:
        if db.query(User.id).first() is None:
            admin = User(
                username=config.ADMIN_USERNAME,
                password_hash=hash_password(INITIAL_PASSWORD),
                role="admin",
                created_at=now_str(),
            )
            db.add(admin)
            db.flush()
            db.query(WordMark).filter(WordMark.user_id == 0).update(
                {WordMark.user_id: admin.id}, synchronize_session=False
            )
            db.commit()
            return

        active_admin = (
            db.query(User)
            .filter(User.role == "admin", User.deleted_at == "")
            .order_by(User.id)
            .first()
        )
        if not active_admin:
            candidate = (
                db.query(User)
                .filter(User.deleted_at == "")
                .order_by(User.id)
                .first()
            )
            if candidate:
                candidate.role = "admin"
                db.commit()
                active_admin = candidate

        if active_admin:
            db.query(WordMark).filter(WordMark.user_id == 0).update(
                {WordMark.user_id: active_admin.id}, synchronize_session=False
            )
            db.commit()
    finally:
        db.close()


def init_db():
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        _migrate(conn)
        _migrate_word_marks(conn)
        _migrate_word_marks_review(conn)
    _ensure_admin_and_claim()
