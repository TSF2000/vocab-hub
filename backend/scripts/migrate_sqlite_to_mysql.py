# -*- coding: utf-8 -*-
"""Copy local SQLite data into MySQL.

Usage:
    $env:VOCAB_DB_URL = "mysql+pymysql://root:password@127.0.0.1:3306/vocab_hub?charset=utf8mb4"
    python scripts/migrate_sqlite_to_mysql.py

Optional arguments:
    --sqlite PATH     source SQLite file, defaults to backend/data/vocab.db
    --mysql-url URL   target MySQL URL, defaults to VOCAB_DB_URL

The target database and tables are created when missing. Rows are matched by
primary key (words.id), username (users), unique key (word_marks.user_id +
word_id + kind) or token hash (auth_tokens), so the script can be re-run safely:
existing rows are updated instead of duplicated.

SQLite 的旧版 word_marks 没有 user_id 时，会归到目标库 id 最小的未删除管理员，
与后端启动时的认领逻辑保持一致。
Audio files and imported materials stay on disk and are not copied.
"""
import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app import config
from app.db_url import explain_db_error

# app.database 在导入时就会建立引擎；目标库不存在时导入即失败。
# 因此模型与 Base 延迟到 ensure_database() 之后再导入（见 main / 各 upsert 函数）。

BATCH_SIZE = 200


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrate vocab-hub data to MySQL")
    parser.add_argument("--sqlite", default=config.DB_PATH, help="source SQLite file")
    parser.add_argument(
        "--mysql-url",
        default=os.environ.get("VOCAB_DB_URL", ""),
        help="target MySQL URL, e.g. mysql+pymysql://user:pass@127.0.0.1:3306/vocab_hub",
    )
    return parser.parse_args()


def ensure_database(mysql_url: str) -> None:
    """Create the target database with utf8mb4 when it does not exist yet."""
    url = make_url(mysql_url)
    db_name = url.database
    if not db_name:
        sys.exit("MySQL URL 必须包含数据库名，例如 ...:3306/vocab_hub")
    if not url.drivername.startswith("mysql"):
        sys.exit(f"--mysql-url 需要是 MySQL 地址，当前为：{url.drivername}")

    # URL.set() 会忽略 None，这里需要显式去掉库名才能连接到 MySQL 服务本身
    server_url = url._replace(database=None)
    engine = create_engine(server_url, pool_pre_ping=True)
    quoted = db_name.replace("`", "``")
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{quoted}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            )
    finally:
        engine.dispose()


def read_sqlite(path: str, table: str, model) -> list[dict]:
    """Read rows whose columns also exist in the target model."""
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as src:
        src.row_factory = sqlite3.Row
        existing = {row[1] for row in src.execute(f"PRAGMA table_info({table})")}
        columns = [col.name for col in model.__table__.columns if col.name in existing]
        if not columns:
            return []
        sql = f"SELECT {', '.join(columns)} FROM {table}"
        return [dict(row) for row in src.execute(sql).fetchall()]


def upsert(session, model, rows: list[dict], key_cols: list[str]) -> tuple[int, int]:
    inserted = updated = 0
    for index, data in enumerate(rows, 1):
        query = session.query(model)
        for col in key_cols:
            query = query.filter(getattr(model, col) == data.get(col))
        obj = query.first()
        if obj is None:
            session.add(model(**data))
            inserted += 1
        else:
            for key, value in data.items():
                if key != "id":
                    setattr(obj, key, value)
            updated += 1
        if index % BATCH_SIZE == 0:
            session.commit()
    session.commit()
    return inserted, updated


def upsert_users(session, rows: list[dict]) -> tuple[int, int, dict[int, int]]:
    """按 username 幂等写入，返回 SQLite 用户 id -> MySQL 用户 id 的映射。"""
    from app.models import User

    inserted = updated = 0
    id_map: dict[int, int] = {}
    for data in rows:
        obj = session.query(User).filter(User.username == data.get("username")).first()
        if obj is None:
            obj = User(**data)
            session.add(obj)
            session.flush()
            inserted += 1
        else:
            for key, value in data.items():
                if key not in ("id", "username"):
                    setattr(obj, key, value)
            updated += 1
        if data.get("id") is not None:
            id_map[data["id"]] = obj.id
    session.commit()
    return inserted, updated, id_map


def upsert_tokens(session, rows: list[dict], user_map: dict[int, int]) -> tuple[int, int]:
    """按 token_hash 幂等写入；id 交给目标库自增，避免与已有令牌主键冲突。"""
    from app.models import AuthToken

    inserted = updated = 0
    for row in rows:
        data = dict(row)
        data.pop("id", None)
        uid = data.get("user_id")
        if uid in user_map:
            data["user_id"] = user_map[uid]
        obj = session.query(AuthToken).filter(AuthToken.token_hash == data.get("token_hash")).first()
        if obj is None:
            session.add(AuthToken(**data))
            inserted += 1
        else:
            for key, value in data.items():
                if key != "token_hash":
                    setattr(obj, key, value)
            updated += 1
    session.commit()
    return inserted, updated


def main() -> None:
    args = parse_args()
    if not args.mysql_url:
        print("[migrate] 未配置 VOCAB_DB_URL，跳过迁移；应用将使用 SQLite。")
        print("[migrate] 如需迁移，请在 backend/.env 里设置 MySQL 连接串后重试。")
        return
    if str(args.mysql_url).startswith("sqlite"):
        print("[migrate] VOCAB_DB_URL 指向 SQLite，无需迁移。")
        return

    safe_url = make_url(args.mysql_url).render_as_string(hide_password=True)
    print(f"[migrate] 目标 MySQL：{safe_url}")

    # 先确保目标库存在：全新设备没有 SQLite 源文件时也要能建库。
    try:
        ensure_database(args.mysql_url)
    except Exception as exc:  # noqa: BLE001
        print("[migrate] " + explain_db_error(exc, args.mysql_url, action="准备 MySQL 数据库").replace("\n", "\n[migrate] "))
        sys.exit(1)

    if not os.path.isfile(args.sqlite):
        print(f"[migrate] 未找到 SQLite 源文件：{args.sqlite}，跳过数据迁移。")
        print("[migrate] 全新环境：目标库已就绪，稍后由 scripts/init_db.py 建表并创建初始管理员。")
        return

    print(f"[migrate] 源 SQLite：{args.sqlite}")

    engine = None
    session = None
    try:
        from app.database import Base
        from app.models import (
            AuthToken,
            PracticeQuestion,
            PracticeSession,
            User,
            Word,
            WordMark,
        )

        engine = create_engine(args.mysql_url, pool_pre_ping=True)
        Base.metadata.create_all(bind=engine)
        session = sessionmaker(bind=engine)()

        users = read_sqlite(args.sqlite, "users", User)
        tokens = read_sqlite(args.sqlite, "auth_tokens", AuthToken)
        words = read_sqlite(args.sqlite, "words", Word)
        marks = read_sqlite(args.sqlite, "word_marks", WordMark)
        sessions = read_sqlite(args.sqlite, "practice_sessions", PracticeSession)
        questions = read_sqlite(args.sqlite, "practice_questions", PracticeQuestion)
        print(
            f"读取 SQLite：users {len(users)} 行，auth_tokens {len(tokens)} 行，"
            f"words {len(words)} 行，word_marks {len(marks)} 行，"
            f"practice_sessions {len(sessions)} 行，practice_questions {len(questions)} 行"
        )

        u_new, u_upd, user_map = upsert_users(session, users)
        t_new, t_upd = upsert_tokens(session, tokens, user_map)
        w_new, w_upd = upsert(session, Word, words, ["id"])
        admin = (
            session.query(User)
            .filter(User.deleted_at == "", User.role == "admin")
            .order_by(User.id)
            .first()
        )
        legacy_owner = admin.id if admin else 0
        for mark in marks:
            uid = mark.get("user_id") or 0
            if uid == 0:
                mark["user_id"] = legacy_owner
            elif uid in user_map:
                mark["user_id"] = user_map[uid]
        m_new, m_upd = upsert(session, WordMark, marks, ["user_id", "word_id", "kind"])
        s_new, s_upd = upsert(session, PracticeSession, sessions, ["id"])
        q_new, q_upd = upsert(session, PracticeQuestion, questions, ["id"])
        print(f"users              新增 {u_new}，更新 {u_upd}")
        print(f"auth_tokens        新增 {t_new}，更新 {t_upd}")
        print(f"words              新增 {w_new}，更新 {w_upd}")
        print(f"word_marks         新增 {m_new}，更新 {m_upd}（旧标记归属 user_id={legacy_owner}）")
        print(f"practice_sessions  新增 {s_new}，更新 {s_upd}")
        print(f"practice_questions 新增 {q_new}，更新 {q_upd}")

        total_words = session.query(Word).count()
        total_marks = session.query(WordMark).count()
        print(f"MySQL 当前合计：words {total_words} 行，word_marks {total_marks} 行")
        print("登录令牌按 token_hash 迁移；源库没有 auth_tokens 表时自动跳过。")
        print("音频文件和导入资料仍在原目录，未复制。")
    except Exception as exc:  # noqa: BLE001 - 部署阶段需要明确报错
        print("[migrate] " + explain_db_error(exc, args.mysql_url, action="迁移数据").replace("\n", "\n[migrate] "))
        print("[migrate] 现有 MySQL 数据不会被清空；修复配置后重新部署即可。")
        sys.exit(1)
    finally:
        if session is not None:
            session.close()
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
