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
# 环境变量提供默认值；管理员在数据库中的配置是覆盖层（见 services/llm_settings.py）。
BUILTIN_LLM_BASE_URL = "http://127.0.0.1:1234/v1"
LOCAL_LLM_BASE_URL_ENV = os.environ.get("VOCAB_LOCAL_LLM_BASE_URL", "").rstrip("/")
LOCAL_LLM_BASE_URL = LOCAL_LLM_BASE_URL_ENV or BUILTIN_LLM_BASE_URL
LOCAL_LLM_MODEL = os.environ.get("VOCAB_LOCAL_LLM_MODEL", "")
# 置 1 时环境变量优先于数据库配置，界面只读（多实例各连不同模型机的部署）
LOCAL_LLM_LOCK = os.environ.get("VOCAB_LOCAL_LLM_LOCK", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
LOCAL_LLM_TIMEOUT = int(os.environ.get("VOCAB_LOCAL_LLM_TIMEOUT", "180"))
LOCAL_LLM_MAX_WORKERS = 2
# 每日复习计划：模型只尝试一次，超时后立即规则降级。
# 环境变量非法时不能让应用启动失败，回落到默认值。
try:
    DAILY_PLAN_TIMEOUT = int(os.environ.get("VOCAB_DAILY_PLAN_TIMEOUT", "20"))
except ValueError:
    DAILY_PLAN_TIMEOUT = 20
if DAILY_PLAN_TIMEOUT <= 0:
    DAILY_PLAN_TIMEOUT = 20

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

# Guest access log (public page/API traffic, anonymous visitors only)
ACCESS_LOG_ENABLED = os.environ.get("VOCAB_ACCESS_LOG_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
ACCESS_LOG_SALT = os.environ.get("VOCAB_ACCESS_LOG_SALT", "").strip()
ACCESS_LOG_RETENTION_DAYS = int(os.environ.get("VOCAB_ACCESS_LOG_RETENTION_DAYS", "90"))
ACCESS_LOG_QUEUE_SIZE = int(os.environ.get("VOCAB_ACCESS_LOG_QUEUE_SIZE", "5000"))
ACCESS_LOG_BATCH_SIZE = int(os.environ.get("VOCAB_ACCESS_LOG_BATCH_SIZE", "200"))
ACCESS_LOG_FLUSH_SECONDS = float(os.environ.get("VOCAB_ACCESS_LOG_FLUSH_SECONDS", "2"))
