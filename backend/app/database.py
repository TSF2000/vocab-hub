# -*- coding: utf-8 -*-
"""SQLAlchemy database setup."""
import os
import re

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, declarative_base

from . import config
from .db_url import explain_db_error, safe_db_url

os.makedirs(config.DATA_DIR, exist_ok=True)


def _sqlite_engine():
    url = config.DB_URL if config.DB_URL.startswith("sqlite") else config.SQLITE_URL
    return create_engine(
        url,
        connect_args={"check_same_thread": False},
        echo=False,
    )


def _build_engine():
    """SQLite uses thread-agnostic connections; MySQL needs a resilient pool.

    未配置 MySQL 时使用 SQLite；配置了但连接失败时直接报错，避免生产环境
    在无提示的情况下把数据写进另一份 SQLite。
    """
    if not os.environ.get("VOCAB_DB_URL"):
        print(f"[db] 未配置 VOCAB_DB_URL，使用 SQLite：{config.SQLITE_URL}")
        return _sqlite_engine()

    if config.DB_URL.startswith("sqlite"):
        return _sqlite_engine()

    safe_url = safe_db_url(config.DB_URL)
    try:
        mysql_engine = create_engine(
            config.DB_URL,
            pool_pre_ping=True,
            pool_recycle=3600,
            echo=False,
            pool_size=5,
            max_overflow=10,
        )
        with mysql_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - fail fast instead of diverging data
        try:
            mysql_engine.dispose()
        except Exception:  # noqa: BLE001 - 引擎可能尚未创建
            pass
        message = explain_db_error(exc, config.DB_URL, action="启动时连接 MySQL")
        print("[db] " + message.replace("\n", "\n[db] "))
        raise RuntimeError(message) from exc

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


def _source_file_list_no_map(conn) -> dict[int, str]:
    """list_no -> 文件名映射：先读 source_files 表，再用磁盘扫描补齐。

    `_migrate` 在 `_migrate_source_files` 之前执行，此时可能还没有 dir_id 列，
    因此这里只依赖已有的 name / list_no 两列。
    """
    mapping: dict[int, str] = {}
    try:
        tables = inspect(conn).get_table_names()
        if "source_files" in tables:
            columns = {c["name"] for c in inspect(conn).get_columns("source_files")}
            if "name" in columns and "list_no" in columns:
                rows = conn.execute(
                    text(
                        "SELECT name, list_no FROM source_files "
                        "WHERE list_no IS NOT NULL AND list_no > 0"
                    )
                ).fetchall()
                for name, list_no in rows:
                    mapping.setdefault(int(list_no), name)
    except Exception:  # noqa: BLE001 - 回填只是尽力而为，不能阻断迁移
        mapping = {}
    for list_no, name in source_files().items():
        mapping.setdefault(list_no, name)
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

    mapping = _source_file_list_no_map(conn)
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


def _table_columns(conn, table: str) -> set[str]:
    try:
        return {col["name"] for col in inspect(conn).get_columns(table)}
    except Exception:
        return set()


def _add_column(conn, table: str, column: str, ddl: str) -> None:
    if column not in _table_columns(conn, table):
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))


def _table_indexes(conn, table: str) -> set[str]:
    try:
        return {idx["name"] for idx in inspect(conn).get_indexes(table)}
    except Exception:
        return set()


def _ensure_index(conn, table: str, name: str, columns: str) -> None:
    if name in _table_indexes(conn, table):
        return
    if conn.dialect.name == "sqlite":
        conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})"))
    else:
        conn.execute(text(f"ALTER TABLE {table} ADD INDEX {name} ({columns})"))


def _migrate_identity_and_sessions(conn) -> None:
    """Add role/status/session fields and move legacy `user` to `student`."""
    if "users" in inspect(conn).get_table_names():
        _add_column(conn, "users", "status", "status VARCHAR(16) NOT NULL DEFAULT 'active'")
        _add_column(
            conn,
            "users",
            "must_change_password",
            "must_change_password INTEGER NOT NULL DEFAULT 0",
        )
        _add_column(conn, "users", "created_by", "created_by INTEGER NOT NULL DEFAULT 0")
        conn.execute(text("UPDATE users SET role = 'student' WHERE role = 'user'"))

    if "words" in inspect(conn).get_table_names():
        _add_column(conn, "words", "deleted_at", "deleted_at VARCHAR(32) DEFAULT ''")
        _ensure_index(conn, "words", "ix_words_deleted_at", "deleted_at")

    if "practice_sessions" in inspect(conn).get_table_names():
        _add_column(conn, "practice_sessions", "assignment_id", "assignment_id INTEGER NULL")
        _add_column(conn, "practice_sessions", "deleted_at", "deleted_at VARCHAR(32) DEFAULT ''")
        _ensure_index(conn, "practice_sessions", "ix_practice_sessions_assignment_id", "assignment_id")
        _ensure_index(conn, "practice_sessions", "ix_practice_sessions_deleted_at", "deleted_at")


def _migrate_lessons(conn) -> None:
    """Add lesson links to assignments and practice sessions (idempotent)."""
    tables = set(inspect(conn).get_table_names())
    if "assignments" in tables:
        _add_column(conn, "assignments", "lesson_id", "lesson_id INTEGER NULL")
        _ensure_index(conn, "assignments", "ix_assignments_lesson_id", "lesson_id")
    if "practice_sessions" in tables:
        _add_column(conn, "practice_sessions", "lesson_id", "lesson_id INTEGER NULL")
        _ensure_index(conn, "practice_sessions", "ix_practice_sessions_lesson_id", "lesson_id")


def _migrate_word_merge(conn) -> None:
    """Add the merge key, structured senses and per-source records (idempotent)."""
    if "words" not in inspect(conn).get_table_names():
        return
    _add_column(conn, "words", "norm_key", "norm_key VARCHAR(255) DEFAULT ''")
    if conn.dialect.name == "mysql":
        # MySQL 8.0.13 之前不允许 TEXT 列设置默认值
        _add_column(conn, "words", "senses_data", "senses_data TEXT NULL")
    else:
        _add_column(conn, "words", "senses_data", "senses_data TEXT DEFAULT '[]'")
    _ensure_index(conn, "words", "ix_words_norm_key", "norm_key")


def _backfill_word_lists() -> None:
    """Create one word list per (source, list_no), idempotently."""
    from .models import Word, WordList
    from .services.auth import now_str

    db = SessionLocal()
    try:
        pairs = (
            db.query(Word.source, Word.list_no)
            .filter(Word.list_no.isnot(None))
            .distinct()
            .all()
        )
        for source, list_no in pairs:
            source = (source or "").strip()
            label = f"List {list_no}"
            stem = os.path.splitext(os.path.basename(source))[0] if source else ""
            if not stem:
                title = f"{label} · 手动添加"
            elif stem.lower() == label.lower():
                title = label
            else:
                title = f"{label} · {stem}"
            exists = (
                db.query(WordList)
                .filter(WordList.source == source, WordList.list_no == list_no)
                .first()
            )
            if exists:
                if exists.title != title:
                    exists.title = title
                continue
            db.add(
                WordList(
                    title=title,
                    curriculum_name=stem or "未命名教材",
                    stage="",
                    list_no=list_no,
                    source=source,
                    created_at=now_str(),
                )
            )
        db.commit()
    finally:
        db.close()


def _backfill_word_merge() -> None:
    """Fill norm_key / senses_data / word_sources for existing rows (idempotent)."""
    import json

    from .models import Word, WordSource
    from .services.auth import now_str
    from .services.word_merge import norm_key, split_by_pos

    db = SessionLocal()
    try:
        rows = db.query(Word).filter(Word.deleted_at == "").order_by(Word.id).all()
        for word in rows:
            key = norm_key(word.word)
            if (word.norm_key or "") != key:
                word.norm_key = key
            if word.senses_data is None or (word.senses_data or "").strip() == "":
                try:
                    pos_list = json.loads(word.pos or "[]")
                    if not isinstance(pos_list, list):
                        pos_list = []
                except (json.JSONDecodeError, TypeError):
                    pos_list = []
                senses = split_by_pos(word.cn or "", pos_list)
                if not senses and (word.cn or "").strip():
                    senses = [{"pos": "", "cn": [word.cn.strip()]}]
                word.senses_data = json.dumps(senses, ensure_ascii=False)

        known = {
            (row[0], row[1] or "", row[2] or 0)
            for row in db.query(
                WordSource.word_id, WordSource.source, WordSource.seq
            ).all()
        }
        for word in rows:
            source = (word.source or "").strip()
            if not source:
                continue
            key = (word.id, source, word.seq or 0)
            if key in known:
                continue
            db.add(
                WordSource(
                    word_id=word.id,
                    source=source,
                    list_no=word.list_no or 0,
                    seq=word.seq or 0,
                    created_at=now_str(),
                )
            )
        db.commit()
    finally:
        db.close()


def _migrate_student_and_assignment_fields(conn) -> None:
    """Add contact/single-grade fields and assignment form/time fields (idempotent)."""
    tables = set(inspect(conn).get_table_names())
    if "student_profiles" in tables:
        _add_column(
            conn, "student_profiles", "stage_grade",
            "stage_grade VARCHAR(64) NOT NULL DEFAULT ''",
        )
        _add_column(conn, "student_profiles", "qq", "qq VARCHAR(32) NOT NULL DEFAULT ''")
        _add_column(
            conn, "student_profiles", "wechat",
            "wechat VARCHAR(64) NOT NULL DEFAULT ''",
        )
        _add_column(
            conn, "student_profiles", "email",
            "email VARCHAR(128) NOT NULL DEFAULT ''",
        )
        _add_column(conn, "student_profiles", "phone", "phone VARCHAR(32) NOT NULL DEFAULT ''")
    if "assignments" in tables:
        _add_column(
            conn, "assignments", "mode",
            "mode VARCHAR(8) NOT NULL DEFAULT 'mix'",
        )
        _add_column(
            conn, "assignments", "start_at",
            "start_at VARCHAR(32) NOT NULL DEFAULT ''",
        )
        _add_column(
            conn, "assignments", "cancelled_at",
            "cancelled_at VARCHAR(32) NOT NULL DEFAULT ''",
        )


def _backfill_stage_grade() -> None:
    """Fill stage_grade from the legacy stage/grade columns once (idempotent)."""
    from .models import StudentProfile

    db = SessionLocal()
    try:
        for profile in db.query(StudentProfile).all():
            if (profile.stage_grade or "").strip():
                continue
            parts = [
                str(value).strip()
                for value in (profile.stage, profile.grade)
                if value and str(value).strip()
            ]
            if parts:
                profile.stage_grade = " · ".join(parts)[:64]
        db.commit()
    finally:
        db.close()


def _backfill_student_profiles() -> None:
    """Give every existing student a profile and a main teacher."""
    from .models import StudentProfile, User
    from .services.auth import now_str

    db = SessionLocal()
    try:
        teacher = (
            db.query(User)
            .filter(User.role.in_(("admin", "teacher")), User.deleted_at == "")
            .order_by(User.id)
            .first()
        )
        if not teacher:
            return
        students = (
            db.query(User)
            .filter(User.role == "student", User.deleted_at == "")
            .all()
        )
        for student in students:
            if db.get(StudentProfile, student.id):
                continue
            db.add(
                StudentProfile(
                    user_id=student.id,
                    teacher_id=teacher.id,
                    display_name=student.username,
                    timezone="Asia/Shanghai",
                    created_at=now_str(),
                    updated_at=now_str(),
                )
            )
        db.commit()
    finally:
        db.close()


def _migrate_source_files(conn) -> None:
    """Add uploader columns to existing file records (idempotent)."""
    if "source_files" not in inspect(conn).get_table_names():
        return
    _add_column(
        conn,
        "source_files",
        "imported_by",
        "imported_by INTEGER NOT NULL DEFAULT 0",
    )
    _add_column(
        conn,
        "source_files",
        "imported_by_name",
        "imported_by_name VARCHAR(64) NOT NULL DEFAULT ''",
    )
    _ensure_index(conn, "source_files", "ix_source_files_imported_by", "imported_by")
    _add_column(
        conn,
        "source_files",
        "dir_id",
        "dir_id INTEGER NOT NULL DEFAULT 0",
    )
    _ensure_index(conn, "source_files", "ix_source_files_dir_id", "dir_id")
    # 只读自检：不新增唯一索引，因此这里只告警，不中止迁移。
    try:
        dups = conn.execute(
            text(
                "SELECT LOWER(name) AS key, COUNT(*) AS total FROM source_files "
                "GROUP BY LOWER(name) HAVING COUNT(*) > 1"
            )
        ).fetchall()
        for key, total in dups:
            print(f"[db] 警告：source_files 存在仅在大小写上重复的文件名 {key}（{total} 条）")
    except Exception:  # noqa: BLE001 - 自检失败不影响迁移
        pass


def _backfill_source_file_records() -> None:
    """Register material files already on disk so the library lists them.

    Idempotent: existing rows are only refreshed (size/ext), never duplicated.
    Legacy rows without an uploader are attributed to the administrator.
    """
    from .models import SourceFile, User
    from .services.auth import now_str

    if not os.path.isdir(config.FILES_DIR):
        return

    db = SessionLocal()
    try:
        admin = (
            db.query(User)
            .filter(User.role == "admin", User.deleted_at == "")
            .order_by(User.id)
            .first()
        )
        known = {row.name: row for row in db.query(SourceFile).all()}
        for name in sorted(os.listdir(config.FILES_DIR)):
            path = os.path.join(config.FILES_DIR, name)
            if name.startswith(".") or not os.path.isfile(path):
                continue
            size = os.path.getsize(path)
            ext = os.path.splitext(name)[1].lstrip(".").lower()
            m = re.match(r"list[_\-\s]?(\d+)", name, re.I)
            list_no = int(m.group(1)) if m else 0
            row = known.get(name)
            if row is None:
                db.add(
                    SourceFile(
                        name=name,
                        ext=ext,
                        size=size,
                        list_no=list_no,
                        imported_by=admin.id if admin else 0,
                        imported_by_name=admin.username if admin else "",
                        created_at=now_str(),
                    )
                )
                continue
            row.ext = ext
            row.size = size
            if list_no:
                row.list_no = list_no
        if admin:
            db.query(SourceFile).filter(
                SourceFile.imported_by == 0,
                SourceFile.imported_by_name == "",
            ).update(
                {SourceFile.imported_by: admin.id, SourceFile.imported_by_name: admin.username},
                synchronize_session=False,
            )
        db.commit()
    finally:
        db.close()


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


def _migrate_generation_tasks(conn) -> None:
    """Additive, idempotent migration for the async generation queue table.

    Fresh databases get the full table from ``create_all``; this only fills in
    columns/indexes for an older partial table and never drops anything.
    """
    tables = inspect(conn).get_table_names()
    if "generation_tasks" not in tables:
        return

    existing_cols = {col["name"] for col in inspect(conn).get_columns("generation_tasks")}
    additions = {
        "task_type": "VARCHAR(24) DEFAULT ''",
        "status": "VARCHAR(12) DEFAULT 'pending'",
        "execution_slot": "VARCHAR(24) NULL",
        "cancel_requested": "INTEGER DEFAULT 0",
        "parent_id": "INTEGER NULL",
        "priority": "INTEGER DEFAULT 100",
        "subject_type": "VARCHAR(16) DEFAULT 'word'",
        "subject_id": "INTEGER NULL",
        "subject_key": "VARCHAR(191) DEFAULT ''",
        "cache_key": "VARCHAR(191) DEFAULT ''",
        "active_key": "VARCHAR(191) NULL",
        "provider": "VARCHAR(16) DEFAULT 'auto'",
        "prompt_version": "VARCHAR(24) DEFAULT ''",
        "input_json": "TEXT NULL",
        "result_json": "TEXT NULL",
        "progress_total": "INTEGER DEFAULT 0",
        "progress_done": "INTEGER DEFAULT 0",
        "attempts": "INTEGER DEFAULT 0",
        "max_attempts": "INTEGER DEFAULT 2",
        "next_run_at": "VARCHAR(32) DEFAULT ''",
        "error_code": "VARCHAR(32) DEFAULT ''",
        "error_message": "VARCHAR(255) DEFAULT ''",
        "worker_id": "VARCHAR(64) DEFAULT ''",
        "lease_until": "VARCHAR(32) DEFAULT ''",
        "model_name": "VARCHAR(128) DEFAULT ''",
        "model_base_url": "VARCHAR(200) DEFAULT ''",
        "created_by": "INTEGER DEFAULT 0",
        "created_at": "VARCHAR(32) DEFAULT ''",
        "started_at": "VARCHAR(32) DEFAULT ''",
        "finished_at": "VARCHAR(32) DEFAULT ''",
        "updated_at": "VARCHAR(32) DEFAULT ''",
    }
    for name, ddl in additions.items():
        if name not in existing_cols:
            conn.execute(text(f"ALTER TABLE generation_tasks ADD COLUMN {name} {ddl}"))

    existing_indexes = {idx["name"] for idx in inspect(conn).get_indexes("generation_tasks")}
    try:
        existing_indexes |= {
            uc["name"] for uc in inspect(conn).get_unique_constraints("generation_tasks")
        }
    except Exception:  # noqa: BLE001 - SQLite/MySQL both expose it, but stay defensive
        pass

    indexes = (
        ("uq_generation_active_key", "active_key", True),
        ("uq_generation_execution_slot", "execution_slot", True),
        ("ix_generation_tasks_type_status", "task_type, status", False),
        ("ix_generation_tasks_status_created", "status, created_at", False),
        ("ix_generation_tasks_parent", "parent_id", False),
        ("ix_generation_tasks_cache", "cache_key", False),
        ("ix_generation_tasks_lease", "status, lease_until", False),
    )
    for name, columns, unique in indexes:
        if name in existing_indexes:
            continue
        if conn.dialect.name == "mysql":
            kind = "UNIQUE INDEX" if unique else "INDEX"
            conn.execute(
                text(f"ALTER TABLE generation_tasks ADD {kind} {name} ({columns})")
            )
        else:
            kind = "UNIQUE INDEX" if unique else "INDEX"
            conn.execute(
                text(f"CREATE {kind} IF NOT EXISTS {name} ON generation_tasks ({columns})")
            )


def init_db():
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        _migrate(conn)
        _migrate_word_marks(conn)
        _migrate_word_marks_review(conn)
        _migrate_identity_and_sessions(conn)
        _migrate_lessons(conn)
        _migrate_word_merge(conn)
        _migrate_source_files(conn)
        _migrate_student_and_assignment_fields(conn)
        _migrate_generation_tasks(conn)
    _ensure_admin_and_claim()
    _backfill_word_lists()
    _backfill_word_merge()
    _backfill_student_profiles()
    _backfill_stage_grade()
    _backfill_source_file_records()
