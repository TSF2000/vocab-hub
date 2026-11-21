# -*- coding: utf-8 -*-
"""Source file router: library listing, logical folders, move/rename, download.

Directories are logical: only `source_files.dir_id` changes, the bytes stay
flat in `config.FILES_DIR`. That keeps moves atomic and leaves Git/deploy alone.
"""
import os
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config, crud
from ..database import get_db
from ..deps import require_admin
from ..models import SourceFile, User
from ..schemas import FileBatchMoveIn, FileDirIn, FileUpdateIn
from ..services import file_names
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

_LIST_NO_RE = re.compile(r"list[_\-\s]?(\d+)", re.I)


def _safe_path(name: str) -> str:
    if not name or os.path.basename(name) != name:
        raise HTTPException(status_code=400, detail="Invalid file name")
    path = os.path.join(config.FILES_DIR, name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found")
    return path


def _media_type(name: str) -> str:
    return MEDIA_TYPES.get(os.path.splitext(name)[1].lower(), "application/octet-stream")


def _disk_names() -> set[str]:
    """Top-level material files on disk (hidden files excluded)."""
    if not os.path.isdir(config.FILES_DIR):
        return set()
    names = set()
    for name in os.listdir(config.FILES_DIR):
        if name.startswith("."):
            continue
        if os.path.isfile(os.path.join(config.FILES_DIR, name)):
            names.add(name)
    return names


def _disk_name_index() -> dict[str, str]:
    """casefold 后的名字 -> 磁盘上的真实名字。"""
    return {file_names.name_key(name): name for name in _disk_names()}


def _describe(name: str, record: SourceFile | None, dir_name: str = "") -> dict:
    path = os.path.join(config.FILES_DIR, name)
    ext = os.path.splitext(name)[1].lstrip(".").lower()
    return {
        "id": record.id if record is not None else None,
        "name": name,
        "ext": ext,
        "size": os.path.getsize(path),
        "dir_id": record.dir_id if record is not None else 0,
        "dir_name": dir_name,
        "list_no": (record.list_no or 0) if record is not None else 0,
        "imported_by": (record.imported_by or 0) if record is not None else 0,
        "imported_by_name": (record.imported_by_name or "") if record is not None else "",
        "preview_url": f"/api/files/{name}",
        "download_url": f"/api/files/{name}/download",
    }


def _bad_name(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _register_disk_file(db: Session, name: str, admin: User) -> SourceFile:
    """磁盘上已有、表里没有的文件，先补登记再移动/改名。"""
    m = _LIST_NO_RE.match(name)
    crud.upsert_source_file(
        db,
        name,
        size=os.path.getsize(os.path.join(config.FILES_DIR, name)),
        list_no=int(m.group(1)) if m else 0,
        user_id=admin.id,
        user_name=admin.username,
        dir_id=0,
    )
    db.flush()
    row = crud.get_source_file(db, name)
    if row is None:  # pragma: no cover - 仅在并发删除等异常情况下出现
        raise HTTPException(status_code=404, detail="File not found")
    return row


@router.get("")
def list_files(db: Session = Depends(get_db)):
    """List material files: disk holds the bytes, source_files holds metadata."""
    records = crud.source_files_by_name(db)
    dirs = {row.id: row.name for row in crud.list_file_dirs(db)}
    items = []
    for name in sorted(_disk_names()):
        record = records.get(name)
        dir_id = record.dir_id if record is not None else 0
        items.append(_describe(name, record, dirs.get(dir_id, "")))
    return items


# ---- 目录：必须声明在 /{name} 之前，否则会被通配路由吃掉 ----


@router.get("/dirs")
def list_dirs(db: Session = Depends(get_db)):
    names = _disk_names()
    counts: dict[int, int] = {}
    for row in db.query(SourceFile).all():
        if row.name in names:
            counts[row.dir_id or 0] = counts.get(row.dir_id or 0, 0) + 1
    return [
        {
            "id": row.id,
            "name": row.name,
            "file_count": counts.get(row.id, 0),
            "created_at": row.created_at or "",
        }
        for row in crud.list_file_dirs(db)
    ]


@router.post("/dirs")
def create_dir(
    payload: FileDirIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    try:
        name = file_names.validate_dir_name(payload.name)
    except ValueError as exc:
        raise _bad_name(exc) from exc
    if crud.file_dir_by_name_key(db, name):
        raise HTTPException(status_code=409, detail=f"目录「{name}」已存在")
    row = crud.create_file_dir(db, name, admin.id, admin.username)
    try:
        db.flush()
        log_audit(
            db, admin, "dir.create", "file_dir", row.id, None, {"name": name}, request
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"目录「{name}」已存在") from exc
    db.refresh(row)
    return {"id": row.id, "name": row.name, "file_count": 0, "created_at": row.created_at or ""}


@router.patch("/dirs/{dir_id}")
def rename_dir(
    dir_id: int,
    payload: FileDirIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    row = crud.get_file_dir(db, dir_id)
    if row is None:
        raise HTTPException(status_code=404, detail="目录不存在")
    try:
        name = file_names.validate_dir_name(payload.name)
    except ValueError as exc:
        raise _bad_name(exc) from exc
    if crud.file_dir_by_name_key(db, name, exclude_id=dir_id):
        raise HTTPException(status_code=409, detail=f"目录「{name}」已存在")
    old = row.name
    row.name = name
    try:
        log_audit(
            db, admin, "dir.rename", "file_dir", row.id, None, {"old": old, "new": name}, request
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"目录「{name}」已存在") from exc
    return {"id": row.id, "name": row.name}


@router.delete("/dirs/{dir_id}")
def delete_dir(
    dir_id: int,
    request: Request,
    confirm: bool = False,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if not confirm:
        raise HTTPException(status_code=400, detail="缺少删除确认参数")
    row = crud.get_file_dir(db, dir_id)
    if row is None:
        raise HTTPException(status_code=404, detail="目录不存在")
    names = _disk_names()
    used = [
        item.name for item in crud.source_files_in_dir(db, dir_id) if item.name in names
    ]
    if used:
        raise HTTPException(
            status_code=409,
            detail=f"目录「{row.name}」还有 {len(used)} 个文件，请先移动或删除这些文件",
        )
    name = row.name
    # 文件已不在磁盘的残留记录挪回未分类，避免指向已删除目录
    crud.move_orphan_files_out(db, dir_id)
    db.delete(row)
    log_audit(db, admin, "dir.delete", "file_dir", dir_id, None, {"name": name}, request)
    db.commit()
    return {"deleted": True}


@router.get("/name-check")
def check_name(
    name: str = "",
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """导入前查名：不落盘、不解析，只回答"能不能用、建议叫什么"。"""
    if not (name or "").strip():
        raise HTTPException(status_code=400, detail="文件名不能为空")
    try:
        normalized = file_names.pdf_name(name)
    except ValueError as exc:
        raise _bad_name(exc) from exc
    record = crud.source_file_by_name_key(db, normalized)
    disk = _disk_name_index()
    available = record is None and file_names.name_key(normalized) not in disk
    taken = {row.name for row in db.query(SourceFile).all()} | _disk_names()
    existing = None
    if record is not None:
        dir_row = crud.get_file_dir(db, record.dir_id or 0)
        existing = {
            "id": record.id,
            "name": record.name,
            "dir_id": record.dir_id or 0,
            "dir_name": dir_row.name if dir_row else "",
        }
    return {
        "available": available,
        "normalized_name": normalized,
        "suggested_name": file_names.suggest_file_name(normalized, taken),
        "existing": existing,
    }


@router.post("/batch-move")
def batch_move(
    payload: FileBatchMoveIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """移动一批文件到同一个目录；逐条返回结果，部分失败不影响其余文件。"""
    names: list[str] = []
    seen: set[str] = set()
    for raw in payload.names:
        name = (raw or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    if not names:
        raise HTTPException(status_code=400, detail="请至少选择一个文件")
    if len(names) > 200:
        raise HTTPException(status_code=400, detail="单次最多移动 200 个文件")

    dir_row = crud.get_file_dir(db, payload.dir_id) if payload.dir_id else None
    if payload.dir_id and dir_row is None:
        raise HTTPException(status_code=404, detail="目标目录不存在")
    dir_id = payload.dir_id or 0
    dir_name = dir_row.name if dir_row else "未分类"

    disk = _disk_names()
    results: list[dict] = []
    moved = unchanged = 0
    for name in names:
        if name not in disk:
            results.append(
                {
                    "name": name,
                    "ok": False,
                    "moved": False,
                    "dir_id": None,
                    "dir_name": "",
                    "error": "文件不存在，可能已被删除或改名",
                }
            )
            continue
        try:
            if not os.path.isfile(os.path.join(config.FILES_DIR, name)):
                raise FileNotFoundError(name)
            record = crud.get_source_file(db, name) or _register_disk_file(db, name, admin)
            if (record.dir_id or 0) == dir_id:
                db.commit()
                unchanged += 1
                results.append(
                    {
                        "name": name,
                        "ok": True,
                        "moved": False,
                        "dir_id": dir_id,
                        "dir_name": dir_name,
                        "error": "",
                    }
                )
                continue
            record.dir_id = dir_id
            db.commit()
            moved += 1
            results.append(
                {
                    "name": name,
                    "ok": True,
                    "moved": True,
                    "dir_id": dir_id,
                    "dir_name": dir_name,
                    "error": "",
                }
            )
        except FileNotFoundError:
            db.rollback()
            results.append(
                {
                    "name": name,
                    "ok": False,
                    "moved": False,
                    "dir_id": None,
                    "dir_name": "",
                    "error": "文件不存在，可能已被删除或改名",
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单个文件失败不能影响整批
            db.rollback()
            results.append(
                {
                    "name": name,
                    "ok": False,
                    "moved": False,
                    "dir_id": None,
                    "dir_name": "",
                    "error": f"移动失败：{type(exc).__name__}",
                }
            )

    failed = len(names) - moved - unchanged
    log_audit(
        db,
        admin,
        "file.batch_move",
        "file",
        None,
        None,
        {
            "to_dir": dir_id,
            "to_dir_name": dir_name,
            "names": names,
            "moved": moved,
            "unchanged": unchanged,
            "failed": failed,
        },
        request,
    )
    db.commit()
    return {
        "dir_id": dir_id,
        "dir_name": dir_name,
        "total": len(names),
        "moved": moved,
        "unchanged": unchanged,
        "failed": failed,
        "skipped_duplicates": len(payload.names) - len(names),
        "results": results,
    }


@router.get("/{name}")
def preview_file(name: str):
    path = _safe_path(name)
    return FileResponse(path, media_type=_media_type(name))


@router.get("/{name}/download")
def download_file(name: str):
    path = _safe_path(name)
    return FileResponse(path, media_type=_media_type(name), filename=name)


@router.patch("/{name}")
def update_file(
    name: str,
    payload: FileUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """移动文件到其它目录和/或改名；两个字段至少给一个。"""
    if name not in _disk_names():
        raise HTTPException(status_code=404, detail="File not found")
    if payload.dir_id is None and payload.new_name is None:
        raise HTTPException(status_code=400, detail="没有需要修改的内容")

    record = crud.get_source_file(db, name) or _register_disk_file(db, name, admin)
    old_dir_id = record.dir_id or 0
    new_name = name
    if payload.new_name is not None:
        try:
            new_name = file_names.validate_file_name(payload.new_name)
        except ValueError as exc:
            raise _bad_name(exc) from exc
        if new_name != name:
            if crud.source_file_by_name_key(db, new_name, exclude_name=name):
                raise HTTPException(status_code=409, detail=f"文件名「{new_name}」已存在")
            disk = _disk_name_index()
            hit = disk.get(file_names.name_key(new_name))
            if hit and hit != name:
                raise HTTPException(status_code=409, detail=f"文件名「{new_name}」已存在")
            if crud.source_name_in_use(db, new_name):
                raise HTTPException(
                    status_code=409,
                    detail=f"「{new_name}」曾被历史词源使用，请换一个文件名",
                )

    dir_id = record.dir_id or 0
    if payload.dir_id is not None:
        if payload.dir_id != 0 and crud.get_file_dir(db, payload.dir_id) is None:
            raise HTTPException(status_code=404, detail="目录不存在")
        dir_id = payload.dir_id

    synced = {"words": 0, "word_sources": 0, "word_lists": 0}
    old_path = os.path.join(config.FILES_DIR, name)
    new_path = os.path.join(config.FILES_DIR, new_name)
    disk_renamed = False
    if new_name != name:
        # 预览/下载按文件名寻址，所以改名必须同步磁盘文件；移动目录则不用。
        try:
            os.replace(old_path, new_path)
            disk_renamed = True
        except OSError as exc:
            raise HTTPException(
                status_code=409, detail=f"文件正在被使用或无法重命名：{exc}"
            ) from exc
        synced = crud.rename_source_references(db, name, new_name)
    record.name = new_name
    record.dir_id = dir_id
    record.ext = os.path.splitext(new_name)[1].lstrip(".").lower()

    if new_name != name:
        log_audit(
            db,
            admin,
            "file.rename",
            "file",
            record.id,
            None,
            {
                "old": name,
                "new": new_name,
                "synced_words": synced["words"],
                "synced_sources": synced["word_sources"],
                "synced_lists": synced["word_lists"],
            },
            request,
        )
    if dir_id != old_dir_id:
        log_audit(
            db,
            admin,
            "file.move",
            "file",
            record.id,
            None,
            {"name": new_name, "from_dir": old_dir_id, "to_dir": dir_id},
            request,
        )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if disk_renamed:
            try:
                os.replace(new_path, old_path)
            except OSError:
                pass
        raise HTTPException(status_code=409, detail=f"文件名「{new_name}」已存在") from exc
    except Exception:
        db.rollback()
        if disk_renamed:
            try:
                os.replace(new_path, old_path)
            except OSError:
                pass
        raise
    db.refresh(record)

    dir_row = crud.get_file_dir(db, dir_id)
    return _describe(new_name, record, dir_row.name if dir_row else "")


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
    record = crud.get_source_file(db, name)
    dir_id = (record.dir_id or 0) if record is not None else 0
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
        {
            "name": name,
            "dir_id": dir_id,
            "with_words": bool(with_words),
            "deleted_words": deleted_words,
        },
        request,
    )
    db.commit()
    return {"deleted": True, "deleted_words": deleted_words}
