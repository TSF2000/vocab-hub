# -*- coding: utf-8 -*-
"""本地离线词典接口（公开，游客可查）。"""
import re

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from ..services import dict_local
from ..services.audio import audio_path, ensure_word_audio
from ..schemas import DictEntryOut, DictSearchOut, DictStatsOut

router = APIRouter(prefix="/api/dict", tags=["dict"])

_WORD_RE = re.compile(r"^[A-Za-z][A-Za-z'’.\- ]{0,63}$")


@router.get("/lookup", response_model=DictEntryOut)
def lookup(word: str = Query(..., min_length=1, max_length=80)):
    entry = dict_local.lookup(word)
    if not entry:
        raise HTTPException(status_code=404, detail="本地词典未收录该词")
    return entry


@router.get("/search", response_model=DictSearchOut)
def search(
    q: str = Query(..., min_length=1, max_length=80),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
):
    return dict_local.search(q, page=page, page_size=page_size)


@router.get("/suggest")
def suggest(q: str = Query(..., min_length=1, max_length=80), limit: int = Query(10, ge=1, le=20)):
    return dict_local.suggest(q, limit=limit)


@router.get("/stats", response_model=DictStatsOut)
def stats():
    return dict_local.stats()


@router.get("/audio")
def audio(word: str = Query(..., min_length=1, max_length=80)):
    """按需合成并缓存；不预生成任何词典音频。"""
    entry = dict_local.lookup(word)
    if not entry:
        raise HTTPException(status_code=404, detail="本地词典未收录该词")
    spoken = entry["word"]
    if not _WORD_RE.match(spoken):
        raise HTTPException(status_code=400, detail="该词条不支持发音")
    if not ensure_word_audio(spoken):
        raise HTTPException(status_code=503, detail="音频生成失败，请稍后重试")
    return FileResponse(
        audio_path(spoken), media_type="audio/mpeg", filename=f"{spoken}.mp3"
    )
