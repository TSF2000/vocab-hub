# -*- coding: utf-8 -*-
"""Source file router: list / preview / download materials."""
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import config, crud
from ..database import get_db
from ..deps import require_admin
from ..models import User
from ..services.audit import log_audit

router = APIRouter(prefix="/api/files", tags=["files"])

MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".json": "application/json",
}


def _safe_path(name: str) -> str:
    if not name or os.path.basename(name) != name:
        raise HTTPException(status_code=400, detail="Invalid file name")
    path = os.path.join(config.FILES_DIR, name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found")
    return path


def _media_type(name: str) -> str:
    return MEDIA_TYPES.get(os.path.splitext(name)[1].lower(), "application/octet-stream")


def _describe(name: str) -> dict:
    path = os.path.join(config.FILES_DIR, name)
    ext = os.path.splitext(name)[1].lstrip(".").lower()
    return {
        "name": name,
        "ext": ext,
        "size": os.path.getsize(path),
        "preview_url": f"/api/files/{name}",
        "download_url": f"/api/files/{name}/download",
    }


@router.get("")
def list_files(db: Session = Depends(get_db)):
    """List material files: disk holds the bytes, source_files holds metadata."""
    if not os.path.isdir(config.FILES_DIR):
        return []
    records = crud.source_files_by_name(db)
    items = []
    for name in sorted(os.listdir(config.FILES_DIR)):
        path = os.path.join(config.FILES_DIR, name)
        if name.startswith(".") or not os.path.isfile(path):
            continue
        info = _describe(name)
        record = records.get(name)
        if record is not None:
            info["list_no"] = record.list_no or 0
            info["imported_by"] = record.imported_by or 0
            info["imported_by_name"] = record.imported_by_name or ""
        else:
            info["list_no"] = 0
            info["imported_by"] = 0
            info["imported_by_name"] = ""
        items.append(info)
    return items


@router.get("/{name}")
def preview_file(name: str):
    path = _safe_path(name)
    return FileResponse(path, media_type=_media_type(name))


@router.get("/{name}/download")
def download_file(name: str):
    path = _safe_path(name)
    return FileResponse(path, media_type=_media_type(name), filename=name)


@router.delete("/{name}")
def delete_file(
    name: str,
    request: Request,
    confirm: bool = False,
    with_words: bool = False,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    # The UI asks the user to confirm first; the backend requires the same flag
    # so an accidental bare DELETE cannot remove files or words.
    if not confirm:
        raise HTTPException(status_code=400, detail="缺少删除确认参数")
    path = _safe_path(name)
    deleted_words = 0
    if with_words:
        ids = crud.word_ids_by_source(db, name)
        blocked = crud.word_ids_in_open_assignments(db, ids)
        if blocked:
            raise HTTPException(
                status_code=409,
                detail=f"该文件中的单词仍被未完成作业引用，不能删除：{blocked[:10]}",
            )
        deleted_words = crud.delete_words(db, ids)
    os.remove(path)
    crud.delete_source_file(db, name)
    log_audit(
        db,
        admin,
        "file.delete",
        "file",
        None,
        None,
        {"name": name, "with_words": bool(with_words), "deleted_words": deleted_words},
        request,
    )
    db.commit()
    return {"deleted": True, "deleted_words": deleted_words}
