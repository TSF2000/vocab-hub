# -*- coding: utf-8 -*-
"""FastAPI application entry point."""
import os
import time
import uuid

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from . import config
from .services import access_log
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
    teacher,
    assignments,
    lessons,
    audit,
    daily_plan,
    dict as dict_router,
    settings as settings_router,
    generation,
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
async def request_id_middleware(request, call_next):
    """Attach a request id to logs and echo it in the response."""
    rid = (request.headers.get("x-request-id") or "")[:36] or uuid.uuid4().hex
    request.state.request_id = rid
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    return response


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


# Registered last so it wraps every other middleware and can time the request.
@app.middleware("http")
async def guest_access_log(request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    access_log.record_request(
        request,
        response.status_code,
        int((time.perf_counter() - started) * 1000),
    )
    return response

@app.on_event("startup")
def _warn_missing_dict() -> None:
    from . import dict_db

    if not dict_db.available():
        print(
            "[dict] 未找到本地词典库 backend/data/dict.db，单词补全与词典查询将为空。\n"
            "[dict] 请执行：python scripts/build_dict.py --if-missing"
        )


@app.on_event("startup")
def _start_generation_executor() -> None:
    from .services import generation_worker

    try:
        generation_worker.start_inline()
    except Exception as exc:  # noqa: BLE001 - generation must not block startup
        print(f"[generation] 执行器启动失败，API 仍可用：{exc}")


@app.on_event("shutdown")
def _stop_generation_executor() -> None:
    from .services import generation_worker

    generation_worker.stop_inline()


@app.on_event("shutdown")
def _flush_access_log() -> None:
    access_log.shutdown()


app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(teacher.router)
app.include_router(assignments.router)
app.include_router(lessons.router)
app.include_router(audit.router)
app.include_router(daily_plan.router)
app.include_router(settings_router.router)
app.include_router(generation.router)
app.include_router(practice.router)
app.include_router(stats.router)
app.include_router(lists.router)
app.include_router(words.router)
app.include_router(quiz.router)
app.include_router(files.router)
app.include_router(marks.router)
app.include_router(import_pdf.router)
app.include_router(dict_router.router)


# 表结构迁移与缓存预热已拆到部署步骤，启动前需执行：
#   python scripts/init_db.py
#   python scripts/prewarm.py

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
