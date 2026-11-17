# -*- coding: utf-8 -*-
"""Administrator-only account management."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_admin
from ..models import AuthToken, PracticeSession, User
from ..schemas import AdminUserCreate, UserOut
from ..services.auth import INITIAL_PASSWORD, hash_password, now_str

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/users")
def list_users(
    include_deleted: bool = Query(False),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    query = db.query(User)
    if not include_deleted:
        query = query.filter(User.deleted_at == "")
    users = query.order_by(User.id).all()
    return {"items": [UserOut.model_validate(u).model_dump() for u in users]}


@router.post("/users", response_model=UserOut)
def create_user(
    payload: AdminUserCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    username = (payload.username or "").strip()
    if len(username) < 2 or len(username) > 32:
        raise HTTPException(status_code=400, detail="用户名长度需为 2-32 个字符")
    role = payload.role if payload.role in ("admin", "user") else None
    if not role:
        raise HTTPException(status_code=400, detail="角色只能是 admin 或 user")
    exists = (
        db.query(User.id)
        .filter(func.lower(User.username) == username.lower())
        .first()
    )
    if exists:
        raise HTTPException(status_code=409, detail="用户名已存在")

    user = User(
        username=username,
        password_hash=hash_password(INITIAL_PASSWORD),
        role=role,
        created_at=now_str(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.delete("/users/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="不能删除自己的账号")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="账号不存在")
    if user.deleted_at:
        return
    if user.role == "admin":
        active_admins = (
            db.query(User)
            .filter(User.role == "admin", User.deleted_at == "")
            .count()
        )
        if active_admins <= 1:
            raise HTTPException(status_code=400, detail="不能删除最后一个管理员")

    stamp = now_str()
    user.deleted_at = stamp
    db.query(AuthToken).filter(
        AuthToken.user_id == user.id, AuthToken.revoked_at == ""
    ).update({AuthToken.revoked_at: stamp}, synchronize_session=False)
    db.query(PracticeSession).filter(
        PracticeSession.user_id == user.id,
        PracticeSession.status == "interrupted",
        PracticeSession.superseded_at == "",
    ).update(
        {
            PracticeSession.status: "abandoned",
            PracticeSession.finished_at: stamp,
            PracticeSession.last_activity_at: stamp,
        },
        synchronize_session=False,
    )
    db.commit()
