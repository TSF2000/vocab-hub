# -*- coding: utf-8 -*-
"""Import vocab-hub JSON seed data into the configured database.

Usage:
    python scripts/import_data.py

Optional arguments:
    --seed PATH    JSON file to import, defaults to vocab_seed.json next to
                   this script
    --db-url URL   target database URL; defaults to VOCAB_DB_URL or the local
                   SQLite file (same resolution as the backend:
                   environment > backend/.env > SQLite)

Rows are matched by primary key (words.id) or unique key (word_marks.word_id +
kind), so the script can be re-run safely: existing rows are updated instead
of duplicated. Tables and the MySQL database itself are created when missing.
After writing, row counts are checked against the seed and reported.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app import config
from app.database import Base
from app.models import Word, WordMark

BATCH_SIZE = 200

DEFAULT_SEED = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "vocab_seed.json"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import vocab-hub JSON seed data")
    parser.add_argument("--seed", default=DEFAULT_SEED, help="seed JSON file")
    parser.add_argument(
        "--db-url",
        default=config.DB_URL,
        help="target database URL, defaults to the backend configuration",
    )
    return parser.parse_args()


def ensure_database(mysql_url: str) -> None:
    """Create the target MySQL database with utf8mb4 when it does not exist."""
    url = make_url(mysql_url)
    db_name = url.database
    if not db_name:
        sys.exit("MySQL URL 必须包含数据库名，例如 ...:3306/vocab_hub")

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


def build_engine(db_url: str):
    url = make_url(db_url)
    if url.drivername.startswith("mysql"):
        ensure_database(db_url)
        return create_engine(db_url, pool_pre_ping=True)
    db_file = url.database
    if db_file and db_file != ":memory:":
        parent = os.path.dirname(os.path.abspath(db_file))
        if parent:
            os.makedirs(parent, exist_ok=True)
    return create_engine(db_url, connect_args={"check_same_thread": False})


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
    if not os.path.isfile(args.seed):
        sys.exit(f"找不到种子文件：{args.seed}（先在新机器上拉取仓库，或用 --seed 指定路径）")

    with open(args.seed, encoding="utf-8") as f:
        payload = json.load(f)
    words = payload.get("words") or []
    marks = payload.get("word_marks") or []
    print(f"种子文件：{args.seed}")
    print(f"待写入：words {len(words)} 行，word_marks {len(marks)} 行")

    engine = build_engine(args.db_url)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()

    try:
        w_new, w_upd = upsert(session, Word, words, ["id"])
        m_new, m_upd = upsert(session, WordMark, marks, ["word_id", "kind"])
        print(f"words       新增 {w_new}，更新 {w_upd}")
        print(f"word_marks  新增 {m_new}，更新 {m_upd}")

        total_words = session.query(Word).count()
        total_marks = session.query(WordMark).count()
        print(f"目标库当前合计：words {total_words} 行，word_marks {total_marks} 行")

        expected = payload.get("counts") or {}
        if expected.get("words") == total_words and expected.get("word_marks") == total_marks:
            print("校验通过：目标库行数与种子文件一致。")
        else:
            sys.exit(
                "校验失败：目标库行数与种子文件不一致 "
                f"（期望 words {expected.get('words')} / word_marks {expected.get('word_marks')}）"
            )
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    main()
