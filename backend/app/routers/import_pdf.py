# -*- coding: utf-8 -*-
"""PDF import: preview (parse + validate) and commit (save file + insert words)."""
import os
import re
import shutil
import threading
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .. import config, crud, dict_db
from ..database import get_db
from ..deps import require_admin
from ..models import User
from ..schemas import ImportCommit
from ..services import dict_local
from ..services.audio import generate_missing_audio, generate_missing_example_audio
from ..services.pdf_import import parse_pdf, validate_entry
from ..services.phonetic import backfill_words_ipa

router = APIRouter(prefix="/api/import", tags=["import"])

TMP_DIR = os.path.join(config.DATA_DIR, "tmp_import")
TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_SIZE = 30 * 1024 * 1024


def _safe_pdf_name(name: str) -> str:
    name = os.path.basename((name or "").strip()) or "import.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name


def _entry_status(entry: dict) -> str:
    if any(i["level"] == "error" for i in entry["issues"]):
        return "error"
    if entry.get("existing_id"):
        return "duplicate"
    if any(i["level"] == "warn" for i in entry["issues"]):
        return "warn"
    return "ok"


def _fill_from_dict(entry: dict, conn) -> list[str]:
    """用本地词典补空字段；绝不覆盖 PDF 已解析出的内容。"""
    word = (entry.get("word") or "").strip()
    if not word or conn is None:
        return []
    info = dict_local.fill_fields(word, conn=conn)
    filled: list[str] = []
    if not (entry.get("ipa") or "").strip() and info.get("ipa"):
        entry["ipa"] = info["ipa"]
        filled.append("ipa")
    if not entry.get("pos") and info.get("pos"):
        entry["pos"] = info["pos"]
        filled.append("pos")
    if not (entry.get("cn") or "").strip() and info.get("cn"):
        entry["cn"] = info["cn"]
        filled.append("cn")
    if filled:
        entry["dict_filled"] = filled
    return filled


def _cleanup_tmp(max_age: float = 24 * 3600) -> None:
    """Drop preview files that were never committed."""
    now = time.time()
    for name in os.listdir(TMP_DIR):
        path = os.path.join(TMP_DIR, name)
        try:
            if os.path.isfile(path) and now - os.path.getmtime(path) > max_age:
                os.remove(path)
        except OSError:
            pass


@router.post("/pdf/preview")
async def preview_pdf(
    request: Request,
    file_name: str = Query("import.pdf"),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="没有收到文件内容")
    if len(data) > MAX_SIZE:
        raise HTTPException(status_code=413, detail="文件超过 30MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="仅支持 PDF 文件")

    name = _safe_pdf_name(file_name)
    os.makedirs(TMP_DIR, exist_ok=True)
    _cleanup_tmp()
    token = uuid.uuid4().hex
    tmp_path = os.path.join(TMP_DIR, f"{token}.pdf")
    with open(tmp_path, "wb") as f:
        f.write(data)

    try:
        parsed = parse_pdf(tmp_path)
    except Exception as exc:  # noqa: BLE001
        if os.path.isfile(tmp_path):
            os.remove(tmp_path)
        raise HTTPException(status_code=500, detail=f"PDF 解析失败：{exc}") from exc

    existing = crud.word_index(db)
    entries = parsed["entries"]
    with dict_db.connection() as dict_conn:
        for entry in entries:
            _fill_from_dict(entry, dict_conn)
    for entry in entries:
        validate_entry(entry, existing)

    # duplicate words inside the same file are always errors
    seen: dict[str, int] = {}
    for entry in entries:
        key = (entry.get("word") or "").strip().lower()
        if not key:
            continue
        if key in seen:
            entry["issues"].append({
                "level": "error",
                "msg": f"与本文件第 {seen[key]} 条单词重复",
            })
        else:
            seen[key] = entry.get("seq") or 0

    for entry in entries:
        entry["status"] = _entry_status(entry)

    list_no = parsed.get("list_no")
    if list_no is None:
        list_no = crud.next_list_no(db)

    summary = {
        "total": len(entries),
        "ok": sum(1 for e in entries if e["status"] == "ok"),
        "warn": sum(1 for e in entries if e["status"] == "warn"),
        "duplicate": sum(1 for e in entries if e["status"] == "duplicate"),
        "error": sum(1 for e in entries if e["status"] == "error"),
    }

    return {
        "token": token,
        "file_name": name,
        "list_no": list_no,
        "entries": entries,
        "summary": summary,
        "problems": parsed["problems"],
    }


@router.post("/pdf/commit")
def commit_pdf(
    payload: ImportCommit,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    if not TOKEN_RE.match(payload.token or ""):
        raise HTTPException(status_code=400, detail="无效的上传标识")
    tmp_path = os.path.join(TMP_DIR, f"{payload.token}.pdf")
    if not os.path.isfile(tmp_path):
        raise HTTPException(status_code=400, detail="预览已过期，请重新上传文件")

    name = _safe_pdf_name(payload.file_name)
    inserted = updated = skipped = 0
    created_words: list[str] = []
    created_cns: list[str] = []

    with dict_db.connection() as dict_conn:
        for entry in payload.entries:
            if entry.action == "skip":
                skipped += 1
                continue
            data = entry.model_dump()
            data["word"] = entry.word.strip()
            data["cn"] = entry.cn.strip()
            _fill_from_dict(data, dict_conn)
            word = (data.get("word") or "").strip()
            cn = (data.get("cn") or "").strip()
            if not word or not cn:
                skipped += 1
                continue
            data["cn"] = cn
            if entry.action == "overwrite" and entry.existing_id:
                target = crud.get_word(db, entry.existing_id)
                if target:
                    crud.overwrite_import_word(db, target, data, name)
                    updated += 1
                    continue
            if crud.get_word_by_word(db, word):
                skipped += 1
                continue
            crud.create_import_word(db, payload.list_no, data, name)
            created_words.append(word)
            created_cns.append(cn)
            inserted += 1

    db.commit()

    if created_words:
        threading.Thread(
            target=generate_missing_audio, args=(created_words,), daemon=True
        ).start()
        threading.Thread(
            target=backfill_words_ipa, args=(created_words,), daemon=True
        ).start()
        threading.Thread(
            target=generate_missing_example_audio,
            args=(created_cns,),
            kwargs={"voice": config.TTS_VOICE_ZH},
            daemon=True,
        ).start()

    os.makedirs(config.FILES_DIR, exist_ok=True)
    dest = os.path.join(config.FILES_DIR, name)
    shutil.copyfile(tmp_path, dest)
    os.remove(tmp_path)

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "list_no": payload.list_no,
        "file_name": name,
    }
