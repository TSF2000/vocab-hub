# -*- coding: utf-8 -*-
"""Authentication dependencies shared by routers."""
from typing import Optional

from fastapi import Cookie, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .database import get_db
from .models import AuthToken, User
from .services.auth import COOKIE_NAME, hash_token, now_str


def get_optional_user(
    request: Request,
    vocab_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
    db: Session = Depends(get_db),
) -> Optional[User]:
    if not vocab_session:
        request.state.is_guest = True
        return None
    row = (
        db.query(AuthToken)
        .filter(
            AuthToken.token_hash == hash_token(vocab_session),
            AuthToken.revoked_at == "",
            AuthToken.expires_at > now_str(),
        )
        .first()
    )
    if not row:
        request.state.is_guest = True
        return None
    user = (
        db.query(User)
        .filter(
            User.id == row.user_id,
            User.deleted_at == "",
            User.status == "active",
        )
        .first()
    )
    if not user:
        request.state.is_guest = True
    return user


def require_user_pending(user: Optional[User] = Depends(get_optional_user)) -> User:
    """Authenticated user, even when a forced password change is pending."""
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def require_user(user: Optional[User] = Depends(get_optional_user)) -> User:
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    if user.must_change_password:
        raise HTTPException(status_code=403, detail="请先修改初始密码")
    return user


def require_staff(user: User = Depends(require_user)) -> User:
    if user.role not in ("admin", "teacher"):
        raise HTTPException(status_code=403, detail="需要教师或管理员权限")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user

