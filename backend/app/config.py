# -*- coding: utf-8 -*-
"""Application configuration."""
import os
import sys


def _base_dir() -> str:
    """Return base dir: exe dir when frozen, else backend/ dir."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()

# Database
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "vocab.db")
DB_URL = f"sqlite:///{DB_PATH.replace(os.sep, '/')}"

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

# CORS
CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
