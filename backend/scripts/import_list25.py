# -*- coding: utf-8 -*-
"""Import List 25 from list25-words.html into the database.

Usage:
    python scripts/import_list25.py
"""
import os
import re
import json
import sys
import shutil

# Add backend to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal, init_db
from app import crud
from app import config

SRC_HTML = r"D:\Documents\Trae-CN\temp_20261026_01\list25-words.html"
SRC_AUDIO = r"D:\Documents\Trae-CN\temp_20261026_01\audio\word"
LIST_NO = 25


def extract_words(html_path: str) -> list[dict]:
    with open(html_path, encoding="utf-8") as f:
        content = f.read()
    # Extract const WORDS = [...]
    m = re.search(r"const WORDS\s*=\s*(\[.*?\]);", content, re.DOTALL)
    if not m:
        raise ValueError("WORDS array not found")
    words = json.loads(m.group(1))
    return words


def split_pos(pos_str: str) -> list:
    if not pos_str:
        return []
    # e.g. "n., v." -> ["n.", "v."]
    parts = re.split(r"[,，]\s*", pos_str)
    return [p.strip() for p in parts if p.strip()]


def main():
    init_db()
    words = extract_words(SRC_HTML)
    print(f"Extracted {len(words)} words from List {LIST_NO}")

    db = SessionLocal()
    inserted = 0
    for i, w in enumerate(words, 1):
        data = {
            "list_no": LIST_NO,
            "seq": i,
            "word": w.get("w", ""),
            "ipa": w.get("ipa", ""),
            "pos": split_pos(w.get("pos", "")),
            "cn": w.get("cn", ""),
            "roots": w.get("roots", ""),
            "kin": w.get("kin", ""),
            "example_en": w.get("en", ""),
            "example_zh": w.get("zh", ""),
            "example_hw": w.get("hw", ""),
        }
        crud.upsert_word(db, data)
        inserted += 1
    db.close()
    print(f"Imported {inserted} words into database")

    # Copy audio files
    os.makedirs(config.AUDIO_DIR, exist_ok=True)
    copied = 0
    for w in words:
        word = w.get("w", "")
        if not word:
            continue
        slug = re.sub(r"[^a-z0-9-]+", "_", word.lower()).strip("_") or "word"
        src = os.path.join(SRC_AUDIO, f"{slug}.mp3")
        dst = os.path.join(config.AUDIO_DIR, f"{slug}.mp3")
        if os.path.isfile(src) and not os.path.isfile(dst):
            shutil.copy2(src, dst)
            copied += 1
    print(f"Copied {copied} audio files to {config.AUDIO_DIR}")


if __name__ == "__main__":
    main()
