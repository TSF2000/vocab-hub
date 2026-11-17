# -*- coding: utf-8 -*-
"""Export vocab-hub data (words + word_marks) to a JSON seed file.

Usage:
    python scripts/export_data.py

Optional arguments:
    --sqlite PATH   source SQLite file, defaults to backend/data/vocab.db
    --out PATH      output JSON, defaults to vocab_seed.json next to this script

The JSON seed is committed to the repo so a new server can pull it and run
import_data.py to restore the same data (words, marks and their IDs).
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config
from app.models import Word, WordMark

DEFAULT_OUT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "vocab_seed.json"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export vocab-hub data to JSON seed")
    parser.add_argument("--sqlite", default=config.DB_PATH, help="source SQLite file")
    parser.add_argument("--out", default=DEFAULT_OUT, help="output JSON path")
    return parser.parse_args()


def read_table(path: str, table: str, model) -> list[dict]:
    """Read rows whose columns exist in the source table, ordered by id."""
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as src:
        src.row_factory = sqlite3.Row
        existing = {row[1] for row in src.execute(f"PRAGMA table_info({table})")}
        columns = [col.name for col in model.__table__.columns if col.name in existing]
        if not columns:
            return []
        sql = f"SELECT {', '.join(columns)} FROM {table} ORDER BY id"
        return [dict(row) for row in src.execute(sql).fetchall()]


def main() -> None:
    args = parse_args()
    if not os.path.isfile(args.sqlite):
        sys.exit(f"找不到源数据库：{args.sqlite}")

    words = read_table(args.sqlite, "words", Word)
    marks = read_table(args.sqlite, "word_marks", WordMark)

    payload = {
        "format": 1,
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": os.path.basename(args.sqlite),
        "counts": {"words": len(words), "word_marks": len(marks)},
        "words": words,
        "word_marks": marks,
    }
    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    size_kb = os.path.getsize(args.out) / 1024
    print(f"words {len(words)} 行，word_marks {len(marks)} 行 -> {args.out}（{size_kb:.1f} KB）")


if __name__ == "__main__":
    main()
