# -*- coding: utf-8 -*-
"""Application time helpers.

All user-facing dates use Asia/Shanghai. China has no DST, so a fixed +08:00
offset avoids a dependency on the optional tzdata package on Windows.
"""
from datetime import datetime, timedelta, timezone

APP_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")
STAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


def now() -> datetime:
    return datetime.now(APP_TZ)


def now_str() -> str:
    return now().strftime(STAMP_FORMAT)


def future_str(days: int = 0, minutes: int = 0) -> str:
    return (now() + timedelta(days=days, minutes=minutes)).strftime(STAMP_FORMAT)


def today_str() -> str:
    return now().date().isoformat()
