# -*- coding: utf-8 -*-
"""Copy local SQLite data into MySQL.

Usage:
    $env:VOCAB_DB_URL = "mysql+pymysql://root:password@127.0.0.1:3306/vocab_hub?charset=utf8mb4"
    python scripts/migrate_sqlite_to_mysql.py

Optional arguments:
    --sqlite PATH     source SQLite file, defaults to backend/data/vocab.db
    --mysql-url URL   target MySQL URL, defaults to VOCAB_DB_URL

The target database and tables are created when missing. Rows are matched by
primary key (words.id) or unique key (word_marks.word_id + kind), so the script
can be re-run safely: existing rows are updated instead of duplicated.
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
from app.database import Base
from app.models import (
    PracticeQuestion,
    PracticeSession,
    User,
    Word,
    WordMark,
)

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


def main() -> None:
    args = parse_args()
    if not args.mysql_url:
        sys.exit("请先设置 VOCAB_DB_URL，或通过 --mysql-url 指定目标 MySQL 地址")
    if not os.path.isfile(args.sqlite):
        sys.exit(f"找不到源数据库：{args.sqlite}")

    ensure_database(args.mysql_url)

    engine = create_engine(args.mysql_url, pool_pre_ping=True)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()

    try:
        users = read_sqlite(args.sqlite, "users", User)
        words = read_sqlite(args.sqlite, "words", Word)
        marks = read_sqlite(args.sqlite, "word_marks", WordMark)
        sessions = read_sqlite(args.sqlite, "practice_sessions", PracticeSession)
        questions = read_sqlite(args.sqlite, "practice_questions", PracticeQuestion)
        print(
            f"读取 SQLite：users {len(users)} 行，words {len(words)} 行，"
            f"word_marks {len(marks)} 行，practice_sessions {len(sessions)} 行，"
            f"practice_questions {len(questions)} 行"
        )

        u_new, u_upd = upsert(session, User, users, ["id"])
        w_new, w_upd = upsert(session, Word, words, ["id"])
        for mark in marks:
            mark.setdefault("user_id", 0)
        m_new, m_upd = upsert(session, WordMark, marks, ["user_id", "word_id", "kind"])
        s_new, s_upd = upsert(session, PracticeSession, sessions, ["id"])
        q_new, q_upd = upsert(session, PracticeQuestion, questions, ["id"])
        print(f"users              新增 {u_new}，更新 {u_upd}")
        print(f"words              新增 {w_new}，更新 {w_upd}")
        print(f"word_marks         新增 {m_new}，更新 {m_upd}")
        print(f"practice_sessions  新增 {s_new}，更新 {s_upd}")
        print(f"practice_questions 新增 {q_new}，更新 {q_upd}")

        total_words = session.query(Word).count()
        total_marks = session.query(WordMark).count()
        print(f"MySQL 当前合计：words {total_words} 行，word_marks {total_marks} 行")
        print("登录令牌不会迁移，用户需要在目标环境重新登录。")
        print("音频文件和导入资料仍在原目录，未复制。")
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    main()
