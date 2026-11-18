# -*- coding: utf-8 -*-
"""本地离线词典查询（ECDICT + CMUdict，只读）。

查询策略见 docs/superpowers/specs/2026-11-17-local-offline-dictionary-design.md：
- 英文：headword 前缀匹配，按词频排序；
- 中文：FTS5 unicode61 前缀匹配，短词/无结果时回退 LIKE 全表扫描；
- 词形：gave -> give（dict_forms）。
"""
import json
import re
import sqlite3
from typing import Optional

from .. import dict_db

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
FTS_SPECIAL_RE = re.compile(r'["*:()^{}\[\]\-]')
MAX_QUERY = 80
_FIELDS = (
    "id, headword, word, phonetic, phonetic_source, translation, definition,"
    " pos, collins, oxford, tags, bnc_rank, frq_rank, exchange, source"
)


def normalize(word: str) -> str:
    return re.sub(r"\s+", " ", (word or "").strip()).lower()[:MAX_QUERY]


def _row_to_entry(row: sqlite3.Row, matched_form: str = "") -> dict:
    try:
        pos = json.loads(row["pos"] or "[]")
        if not isinstance(pos, list):
            pos = []
    except (json.JSONDecodeError, TypeError):
        pos = []
    return {
        "id": row["id"],
        "word": row["word"],
        "headword": row["headword"],
        "ipa": row["phonetic"] or "",
        "ipa_source": row["phonetic_source"] or "",
        "cn": row["translation"] or "",
        "definition": row["definition"] or "",
        "pos": pos,
        "tags": [t for t in (row["tags"] or "").split() if t],
        "collins": row["collins"] or 0,
        "oxford": row["oxford"] or 0,
        "bnc_rank": row["bnc_rank"] or 0,
        "frq_rank": row["frq_rank"] or 0,
        "exchange": row["exchange"] or "",
        "source": row["source"] or "ecdict",
        "matched_form": matched_form,
    }


def _fetch_entry(conn: sqlite3.Connection, headword: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        f"SELECT {_FIELDS} FROM dict_entries WHERE headword=? LIMIT 1", (headword,)
    ).fetchone()


def lookup(word: str, conn: Optional[sqlite3.Connection] = None) -> Optional[dict]:
    """精确查询；依次尝试原词、词形变化、去空格/连字符写法。"""
    q = normalize(word)
    if not q:
        return None
    own = conn is None
    conn = conn or dict_db.connect()
    try:
        row = _fetch_entry(conn, q)
        if row:
            return _row_to_entry(row)

        form = conn.execute(
            "SELECT headword FROM dict_forms WHERE form=? LIMIT 1", (q,)
        ).fetchone()
        if form:
            row = _fetch_entry(conn, form["headword"])
            if row:
                return _row_to_entry(row, matched_form=q)

        squashed = re.sub(r"[^a-z0-9]", "", q)
        if squashed and squashed != q:
            row = conn.execute(
                f"SELECT {_FIELDS} FROM dict_entries WHERE sw=? LIMIT 1", (squashed,)
            ).fetchone()
            if row:
                return _row_to_entry(row, matched_form=q)
        return None
    finally:
        if own:
            conn.close()


def lookup_ipa(word: str) -> str:
    """给音标补全用：优先 ECDICT，其次构建期写入的 CMUdict。"""
    if not dict_db.available():
        return ""
    try:
        entry = lookup(word)
    except (sqlite3.Error, FileNotFoundError):
        return ""
    return (entry or {}).get("ipa", "")


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fts_query(text: str) -> str:
    cleaned = FTS_SPECIAL_RE.sub(" ", text).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    return f'"{cleaned}"*'


def _search_cn(conn, q, page, page_size):
    """中文检索：FTS 前缀优先，短词/无结果回退 LIKE。"""
    fts = _fts_query(q)
    total = 0
    if fts and len(q) >= 2:
        total = conn.execute(
            "SELECT count(*) FROM dict_fts WHERE dict_fts MATCH ?", (fts,)
        ).fetchone()[0]
    if total:
        rows = conn.execute(
            "SELECT d.id, d.headword, d.word, d.phonetic, d.phonetic_source,"
            " d.translation, d.definition, d.pos, d.collins, d.oxford, d.tags,"
            " d.bnc_rank, d.frq_rank, d.exchange, d.source"
            " FROM dict_fts f JOIN dict_entries d ON d.id=f.rowid"
            " WHERE dict_fts MATCH ?"
            " ORDER BY CASE WHEN d.frq_rank=0 THEN 1 ELSE 0 END, d.frq_rank,"
            " length(d.word), d.word"
            " LIMIT ? OFFSET ?",
            (fts, page_size, (page - 1) * page_size),
        ).fetchall()
        return total, [_row_to_entry(r) for r in rows]

    pattern = f"%{_like_escape(q)}%"
    where = "translation LIKE ? ESCAPE '\\'"
    total = conn.execute(
        f"SELECT count(*) FROM dict_entries WHERE {where}", (pattern,)
    ).fetchone()[0]
    rows = conn.execute(
        f"SELECT {_FIELDS} FROM dict_entries WHERE {where}"
        " ORDER BY CASE WHEN frq_rank=0 THEN 1 ELSE 0 END, frq_rank,"
        " length(word), word"
        " LIMIT ? OFFSET ?",
        (pattern, page_size, (page - 1) * page_size),
    ).fetchall()
    return total, [_row_to_entry(r) for r in rows]


def _search_en(conn, q, page, page_size):
    """英文检索：headword 前缀，精确匹配优先，再按词频。"""
    pattern = _like_escape(q) + "%"
    where = "headword LIKE ? ESCAPE '\\'"
    total = conn.execute(
        f"SELECT count(*) FROM dict_entries WHERE {where}", (pattern,)
    ).fetchone()[0]
    rows = conn.execute(
        f"SELECT {_FIELDS} FROM dict_entries WHERE {where}"
        " ORDER BY CASE WHEN headword=? THEN 0 ELSE 1 END,"
        " CASE WHEN frq_rank=0 THEN 1 ELSE 0 END, frq_rank, length(headword)"
        " LIMIT ? OFFSET ?",
        (pattern, q, page_size, (page - 1) * page_size),
    ).fetchall()
    return total, [_row_to_entry(r) for r in rows]


def search(
    q: str,
    page: int = 1,
    page_size: int = 20,
    conn: Optional[sqlite3.Connection] = None,
) -> dict:
    """英文前缀 / 中文释义检索。返回 {total, page, page_size, items}。"""
    query = normalize(q)
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 20), 50))
    if not query or not dict_db.available():
        return {"total": 0, "page": page, "page_size": page_size, "items": []}
    own = conn is None
    conn = conn or dict_db.connect()
    try:
        if CJK_RE.search(query):
            total, items = _search_cn(conn, query, page, page_size)
        else:
            total, items = _search_en(conn, query, page, page_size)
        return {"total": total, "page": page, "page_size": page_size, "items": items}
    finally:
        if own:
            conn.close()


def suggest(q: str, limit: int = 10, conn: Optional[sqlite3.Connection] = None) -> list[dict]:
    query = normalize(q)
    if not query or not dict_db.available():
        return []
    limit = max(1, min(int(limit or 10), 20))
    own = conn is None
    conn = conn or dict_db.connect()
    try:
        rows = conn.execute(
            "SELECT word, headword, phonetic, translation, tags FROM dict_entries"
            " WHERE headword LIKE ? ESCAPE '\\'"
            " ORDER BY CASE WHEN headword=? THEN 0 ELSE 1 END,"
            " CASE WHEN substr(exchange,1,length(?)+3)='0:'||?||'/' THEN 0 ELSE 1 END,"
            " CASE WHEN frq_rank>0 OR bnc_rank>0 THEN 0 ELSE 1 END,"
            " MIN(CASE WHEN frq_rank>0 THEN frq_rank ELSE 999999 END,"
            "     CASE WHEN bnc_rank>0 THEN bnc_rank ELSE 999999 END),"
            " length(headword), headword"
            " LIMIT ?",
            (_like_escape(query) + "%", query, query, query, limit),
        ).fetchall()
        return [
            {
                "word": row["word"],
                "ipa": row["phonetic"] or "",
                "cn": (row["translation"] or "").splitlines()[0] if row["translation"] else "",
                "tags": [t for t in (row["tags"] or "").split() if t],
            }
            for row in rows
        ]
    finally:
        if own:
            conn.close()


def fill_fields(word: str, conn: Optional[sqlite3.Connection] = None) -> dict:
    """PDF 导入补全：只返回词典能提供的字段，由调用方决定是否覆盖。"""
    try:
        entry = lookup(word, conn=conn)
    except (sqlite3.Error, FileNotFoundError):
        entry = None
    if not entry:
        return {"ipa": "", "pos": [], "cn": ""}
    return {
        "ipa": entry["ipa"],
        "pos": entry["pos"],
        "cn": entry["cn"],
        "tags": entry["tags"],
    }


def stats(conn: Optional[sqlite3.Connection] = None) -> dict:
    if not dict_db.available():
        return {"available": False, "entries": 0, "forms": 0, "meta": {}}
    own = conn is None
    conn = conn or dict_db.connect()
    try:
        entries = conn.execute("SELECT count(*) FROM dict_entries").fetchone()[0]
        forms = conn.execute("SELECT count(*) FROM dict_forms").fetchone()[0]
        ipa = conn.execute(
            "SELECT count(*) FROM dict_entries WHERE phonetic<>''"
        ).fetchone()[0]
        meta = {row["key"]: row["value"] for row in conn.execute("SELECT * FROM dict_meta")}
        return {
            "available": True,
            "entries": entries,
            "forms": forms,
            "with_ipa": ipa,
            "meta": meta,
        }
    finally:
        if own:
            conn.close()
