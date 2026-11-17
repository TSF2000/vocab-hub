# -*- coding: utf-8 -*-
"""Application configuration."""
import os
import sys

from dotenv import load_dotenv


def _base_dir() -> str:
    """Return base dir: exe dir when frozen, else backend/ dir."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()

# 本地配置：backend/.env（打包后为 exe 同目录下的 .env），已加入 .gitignore
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Database
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "vocab.db")
SQLITE_URL = f"sqlite:///{DB_PATH.replace(os.sep, '/')}"

# 默认使用本地 SQLite；设置 VOCAB_DB_URL 可切换到 MySQL，例如：
# mysql+pymysql://user:password@127.0.0.1:3306/vocab_hub?charset=utf8mb4
DB_URL = os.environ.get("VOCAB_DB_URL") or SQLITE_URL

# Audio
AUDIO_DIR = os.path.join(BASE_DIR, "audio", "word")

# Source files (per-list HTML/PDF materials, downloadable)
FILES_DIR = os.path.join(BASE_DIR, "data", "files")

# TTS
TTS_VOICE = "en-US-AriaNeural"
TTS_VOICE_ZH = "zh-CN-XiaoxiaoNeural"
TTS_CONCURRENCY = 4

# Local LLM (LM Studio OpenAI-compatible server)
LOCAL_LLM_BASE_URL = os.environ.get(
    "VOCAB_LOCAL_LLM_BASE_URL", "http://127.0.0.1:1234/v1"
).rstrip("/")
LOCAL_LLM_MODEL = os.environ.get("VOCAB_LOCAL_LLM_MODEL", "")
LOCAL_LLM_TIMEOUT = int(os.environ.get("VOCAB_LOCAL_LLM_TIMEOUT", "180"))
LOCAL_LLM_MAX_WORKERS = 2

# Server
HOST = "0.0.0.0"
PORT = 8000

# Bootstrap administrator (created only when the users table is empty)
ADMIN_USERNAME = os.environ.get("VOCAB_ADMIN_USERNAME", "admin")

# CORS
CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
