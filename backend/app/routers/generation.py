# -*- coding: utf-8 -*-
"""Async generation task API (admin only)."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_admin
from ..models import User
from ..services import generation_queue
from ..services.audit import log_audit

router = APIRouter(prefix="/api/generation", tags=["generation"])

TASK_TYPES = ("roots", "examples", "audio")
PROVIDERS = {
    "roots": ("auto", "builtin", "local"),
    "examples": ("local", "api"),
    "audio": ("auto", "edge"),
}
DEFAULT_PROVIDER = {"roots": "auto", "examples": "local", "audio": "auto"}


class TargetIn(BaseModel):
    word_id: int | None = None
    word: str = ""


class TaskSubmitIn(BaseModel):
    type: str
    targets: list[TargetIn] = Field(default_factory=list)
    provider: str = ""
    force: bool = False


class BatchIn(BaseModel):
    type: str
    scope: str = "missing"
    ids: list[int] = Field(default_factory=list)
    search: str = ""
    sources: list[str] = Field(default_factory=list)
    letter: str = ""
    limit: int = 200
    provider: str = ""
    force: bool = False


def _provider(task_type: str, value: str) -> str:
    allowed = PROVIDERS[task_type]
    return value if value in allowed else DEFAULT_PROVIDER[task_type]


def _task_type(value: str) -> str:
    if value not in TASK_TYPES:
        raise HTTPException(status_code=400, detail="不支持的任务类型")
    return value


def _task_or_404(db: Session, task_id: int):
    task = db.get(generation_queue.GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.post("/tasks")
def submit_tasks(
    payload: TaskSubmitIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    task_type = _task_type(payload.type)
    if task_type == "audio":
        # 读音统一走批量接口，保证全局单活与进度聚合。
        raise HTTPException(status_code=400, detail="读音任务请使用批量接口")
    if not payload.targets:
        raise HTTPException(status_code=400, detail="请至少提供一个单词")
    if len(payload.targets) > 50:
        raise HTTPException(status_code=400, detail="单次最多提交 50 个单词")
    provider = _provider(task_type, payload.provider)

    items = []
    created_ids = []
    for target in payload.targets:
        try:
            outcome = generation_queue.enqueue_single(
                db,
                task_type=task_type,
                word=target.word,
                word_id=target.word_id,
                provider=provider,
                force=bool(payload.force),
                created_by=admin.id,
            )
        except ValueError as exc:
            code = str(exc)
            if code == "word_missing":
                items.append(
                    {
                        "id": None,
                        "type": task_type,
                        "status": "failed",
                        "reused": False,
                        "queue_position": 0,
                        "type_busy": False,
                        "progress": None,
                        "result": None,
                        "error_code": "word_missing",
                        "error_message": "单词不存在",
                    }
                )
                continue
            raise HTTPException(status_code=400, detail="参数不合法") from exc

        task = outcome["task"]
        if task is None:
            items.append(
                {
                    "id": None,
                    "type": task_type,
                    "status": "succeeded",
                    "reused": True,
                    "queue_position": 0,
                    "type_busy": False,
                    "progress": None,
                    "result": outcome.get("result"),
                    "error_code": "",
                    "error_message": "",
                }
            )
            continue
        created_ids.append(task.id)
        item = generation_queue.serialize_task(db, task)
        item["reused"] = bool(outcome["reused"])
        items.append(item)

    if created_ids:
        log_audit(
            db,
            admin,
            "generation.submit",
            "generation_task",
            created_ids[0],
            None,
            {"ids": created_ids[:50], "type": task_type, "provider": provider},
            request,
        )
        db.commit()
    return {"tasks": items}


@router.post("/batches")
def submit_batch(
    payload: BatchIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    task_type = _task_type(payload.type)
    provider = _provider(task_type, payload.provider)
    try:
        outcome = generation_queue.enqueue_batch(
            db,
            task_type=task_type,
            scope=payload.scope,
            ids=payload.ids,
            search=payload.search,
            sources=payload.sources,
            letter=payload.letter,
            limit=payload.limit,
            provider=provider,
            force=bool(payload.force),
            created_by=admin.id,
        )
    except ValueError as exc:
        if str(exc) == "too_many_batches":
            raise HTTPException(
                status_code=409, detail="同时最多保留 2 个未完成的批量任务"
            ) from exc
        raise HTTPException(status_code=400, detail="参数不合法") from exc

    task = outcome["task"]
    item = generation_queue.serialize_task(db, task)
    item["reused"] = bool(outcome["reused"])
    if not outcome["reused"]:
        log_audit(
            db,
            admin,
            "generation.batch",
            "generation_task",
            task.id,
            None,
            {
                "type": task_type,
                "scope": payload.scope,
                "total": task.progress_total,
                "provider": provider,
            },
            request,
        )
        db.commit()
    return {"task": item}


@router.get("/tasks")
def list_tasks(
    ids: str = Query("", description="Comma-separated task ids, max 200"),
    parent_id: int | None = Query(None),
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    id_list = []
    if ids:
        id_list = [int(part) for part in ids.split(",") if part.strip().isdigit()]
        if len(id_list) > 200:
            raise HTTPException(status_code=400, detail="单次最多查询 200 个任务")
    return generation_queue.list_tasks(
        db,
        ids=id_list,
        parent_id=parent_id,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.get("/status")
def status(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    return generation_queue.type_status(db)


@router.get("/tasks/{task_id}")
def get_task(
    task_id: int,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    task = _task_or_404(db, task_id)
    return generation_queue.serialize_task(db, task)


@router.post("/tasks/{task_id}/retry")
def retry_task(
    task_id: int,
    request: Request,
    force: bool = Query(False),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    _task_or_404(db, task_id)
    try:
        task = generation_queue.retry(db, task_id, force=force)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="任务已完成，需强制重试") from exc
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    log_audit(
        db,
        admin,
        "generation.retry",
        "generation_task",
        task.id,
        None,
        {"force": bool(force)},
        request,
    )
    db.commit()
    return generation_queue.serialize_task(db, task)


@router.post("/batches/{batch_id}/cancel")
def cancel_batch(
    batch_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    task = _task_or_404(db, batch_id)
    if task.subject_type != "batch":
        raise HTTPException(status_code=400, detail="不是批量任务")
    task = generation_queue.cancel(db, batch_id)
    log_audit(
        db,
        admin,
        "generation.cancel",
        "generation_task",
        batch_id,
        None,
        {},
        request,
    )
    db.commit()
    return generation_queue.serialize_task(db, task)
