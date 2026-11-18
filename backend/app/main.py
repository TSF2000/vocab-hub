# -*- coding: utf-8 -*-
"""FastAPI application entry point."""
import os
import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from . import config
from .database import init_db
from .routers import (
    words,
    lists,
    quiz,
    files,
    marks,
    import_pdf,
    auth,
    admin,
    practice,
    stats,
    dict as dict_router,
)

app = FastAPI(title="vocab-hub", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Compress text assets (JS/CSS ~1.4MB -> ~400KB) for slow mobile networks
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def cache_headers(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/assets/"):
        # hashed filenames: safe to cache forever
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path.startswith("/audio/"):
        response.headers["Cache-Control"] = "public, max-age=604800"
    elif path == "/" or path.endswith(".html"):
        response.headers["Cache-Control"] = "no-cache"
    return response

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(practice.router)
app.include_router(stats.router)
app.include_router(lists.router)
app.include_router(words.router)
app.include_router(quiz.router)
app.include_router(files.router)
app.include_router(marks.router)
app.include_router(import_pdf.router)
app.include_router(dict_router.router)


@app.on_event("startup")
def startup():
    init_db()
    threading.Thread(target=_prewarm_audio, daemon=True).start()
    threading.Thread(target=_prewarm_ipa, daemon=True).start()


def _prewarm_audio():
    """Generate mp3s for words and Chinese meanings that have none, so the
    first tap is instant (English first, then zh-CN to avoid TTS throttling)."""
    from .database import SessionLocal
    from .models import Word
    from .services.audio import generate_missing_audio, generate_missing_example_audio

    db = SessionLocal()
    try:
        words = [row[0] for row in db.query(Word.word).all()]
        cns = [row[0] for row in db.query(Word.cn).all()]
    finally:
        db.close()
    generate_missing_audio(words)
    generate_missing_example_audio(cns, voice=config.TTS_VOICE_ZH)


def _prewarm_ipa():
    """Fill missing phonetic transcriptions so cards never show an empty slot."""
    from .database import SessionLocal
    from .services.phonetic import backfill_missing_ipa

    db = SessionLocal()
    try:
        backfill_missing_ipa(db)
    finally:
        db.close()


# Serve audio files
if os.path.isdir(config.AUDIO_DIR):
    app.mount("/audio", StaticFiles(directory=config.AUDIO_DIR), name="audio")


# Serve frontend dist if present (for single-exe deployment)
_DIST_DIR = os.path.join(config.BASE_DIR, "dist")
if os.path.isdir(_DIST_DIR):
    app.mount("/assets", StaticFiles(directory=os.path.join(_DIST_DIR, "assets")), name="assets")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        file_path = os.path.join(_DIST_DIR, full_path)
        if full_path and os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(_DIST_DIR, "index.html"))


@app.get("/")
def root():
    if os.path.isdir(_DIST_DIR):
        return FileResponse(os.path.join(_DIST_DIR, "index.html"))
    return {"name": "vocab-hub", "version": "1.0.0"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=True)
