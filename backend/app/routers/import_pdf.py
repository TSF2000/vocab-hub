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
from ..services.word_merge import (
    loose_key_warnings,
    merge_entries,
    norm_key,
    split_by_pos,
)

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
    if filled and not entry.get("senses") and (entry.get("cn") or "").strip():
        entry["senses"] = split_by_pos(entry["cn"], entry.get("pos") or [])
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

    list_no = parsed.get("list_no")
    if list_no is None:
        list_no = crud.next_list_no(db)

    existing = crud.word_merge_index(db)
    for item in parsed["entries"]:
        key = norm_key(item.get("word", ""))
        item["_existing"] = existing.get(key) if key else None
    entries = merge_entries(parsed["entries"], name, list_no)
    for entry in entries:
        entry.pop("_existing", None)
    with dict_db.connection() as dict_conn:
        for entry in entries:
            _fill_from_dict(entry, dict_conn)
    for entry in entries:
        validate_entry(entry, existing)
        entry["suggested_action"] = "merge" if entry.get("existing_id") else "insert"

    # 不同强键但弱键相同（空格/连字符写法差异）：只提示，不自动合并
    warnings = loose_key_warnings(entries)
    for entry in entries:
        key = entry.get("norm_key") or norm_key(entry.get("word", ""))
        forms = warnings.get(key)
        if forms:
            entry["issues"].append({
                "level": "warn",
                "msg": "疑似同一词的不同写法：" + " / ".join(forms),
            })

    for entry in entries:
        entry["status"] = _entry_status(entry)

    list_no = parsed.get("list_no")
    if list_no is None:
        list_no = crud.next_list_no(db)

    summary = {
        "total": len(parsed["entries"]),
        "ok": sum(1 for e in entries if e["status"] == "ok"),
        "warn": sum(1 for e in entries if e["status"] == "warn"),
        "duplicate": sum(1 for e in entries if e["status"] == "duplicate"),
        "error": sum(1 for e in entries if e["status"] == "error"),
        "importable": sum(1 for e in entries if e["status"] != "error"),
        "merged_groups": sum(1 for e in entries if (e.get("merged_count") or 1) > 1),
        "merged_entries": len(parsed["entries"]) - len(entries),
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
    admin: User = Depends(require_admin),
):
    if not TOKEN_RE.match(payload.token or ""):
        raise HTTPException(status_code=400, detail="无效的上传标识")
    tmp_path = os.path.join(TMP_DIR, f"{payload.token}.pdf")
    if not os.path.isfile(tmp_path):
        raise HTTPException(status_code=400, detail="预览已过期，请重新上传文件")

    name = _safe_pdf_name(payload.file_name)
    inserted = updated = merged = skipped = 0
    created_words: list[str] = []
    created_cns: list[str] = []

    with dict_db.connection() as dict_conn:
        index = crud.word_merge_index(db)
        for entry in payload.entries:
            if entry.action == "skip":
                skipped += 1
                continue
            data = entry.model_dump()
            data["word"] = entry.word.strip()
            data["cn"] = entry.cn.strip()
            _fill_from_dict(data, dict_conn)
            word_text = (data.get("word") or "").strip()
            cn = (data.get("cn") or "").strip()
            if not word_text or not cn:
                skipped += 1
                continue
            data["word"] = word_text
            data["cn"] = cn

            key = norm_key(word_text)
            target = index.get(key)
            if target is None and entry.existing_id:
                # 词被并发改名时仍允许按 id 覆盖
                found = crud.get_word(db, entry.existing_id)
                if found and norm_key(found.word) == key:
                    target = {
                        "id": found.id,
                        "list_no": found.list_no,
                    }
            if target is None:
                created = crud.create_import_word(db, payload.list_no, data, name)
                db.flush()
                crud.record_word_source(
                    db, created, name, payload.list_no, data.get("seq") or 0
                )
                index[key] = {
                    "id": created.id,
                    "list_no": created.list_no,
                    "senses": created.senses,
                }
                created_words.append(word_text)
                created_cns.append(cn)
                inserted += 1
                continue

            existing_word = crud.get_word(db, target["id"])
            if existing_word is None:
                skipped += 1
                continue
            if entry.action == "replace":
                crud.overwrite_import_word(db, existing_word, data, name)
                crud.record_word_source(
                    db, existing_word, name, payload.list_no, data.get("seq") or 0
                )
                index[key] = {
                    "id": existing_word.id,
                    "list_no": existing_word.list_no,
                    "senses": existing_word.senses,
                }
                updated += 1
                continue
            crud.merge_import_word(db, existing_word, data, name, payload.list_no)
            index[key] = {
                "id": existing_word.id,
                "list_no": existing_word.list_no,
                "senses": existing_word.senses,
            }
            merged += 1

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
    crud.upsert_source_file(
        db,
        name,
        size=os.path.getsize(dest),
        list_no=payload.list_no,
        user_id=admin.id,
        user_name=admin.username,
    )
    db.commit()

    return {
        "inserted": inserted,
        "updated": updated,
        "merged": merged,
        "skipped": skipped,
        "list_no": payload.list_no,
        "file_name": name,
    }
