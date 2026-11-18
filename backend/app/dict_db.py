# -*- coding: utf-8 -*-
"""只读词典库连接（backend/data/dict.db）。

词典与用户数据（SQLite/MySQL）完全分离：它由 scripts/build_dict.py 生成，
可随时重建，不参与业务事务。
"""
import os
import sqlite3
from contextlib import contextmanager
from typing import Optional

from . import config

DICT_DB_PATH = os.path.join(config.DATA_DIR, "dict.db")


def available() -> bool:
    return os.path.isfile(DICT_DB_PATH)


def _uri() -> str:
    path = DICT_DB_PATH.replace("\\", "/")
    return f"file:{path}?mode=ro"


def connect() -> sqlite3.Connection:
    """打开一个只读连接；调用方负责 close。"""
    if not available():
        raise FileNotFoundError(f"词典库不存在：{DICT_DB_PATH}")
    conn = sqlite3.connect(
        _uri(), uri=True, check_same_thread=False, timeout=3
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA cache_size=-32768")
    conn.execute("PRAGMA mmap_size=134217728")
    return conn


@contextmanager
def connection():
    """with dict_db.connection() as conn: ...；库不存在时 yield None。"""
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = connect()
    except FileNotFoundError:
        yield None
        return
    try:
        yield conn
    finally:
        conn.close()
