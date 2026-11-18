# -*- coding: utf-8 -*-
"""Login, logout, current account and password change."""
from typing import Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_user_pending
from ..models import AuthToken, User
from ..schemas import LoginIn, PasswordChangeIn, UserOut
from ..services.auth import (
    COOKIE_NAME,
    SESSION_DAYS,
    future_str,
    hash_password,
    hash_token,
    new_token,
    now_str,
    validate_new_password,
    verify_password,
)
from ..services.audit import log_audit, log_login

router = APIRouter(prefix="/api/auth", tags=["auth"])

_COOKIE_MAX_AGE = SESSION_DAYS * 24 * 3600


@router.post("/login", response_model=UserOut)
def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    username = (payload.username or "").strip()
    user = (
        db.query(User)
        .filter(func.lower(User.username) == username.lower(), User.deleted_at == "")
        .first()
    )
    if not user or not verify_password(payload.password or "", user.password_hash):
        log_login(db, request, username, user, False, "bad_credentials")
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if user.status != "active":
        log_login(db, request, username, user, False, user.status)
        raise HTTPException(status_code=403, detail="账号已停用，请联系老师")

    token = new_token()
    stamp = now_str()
    db.add(
        AuthToken(
            user_id=user.id,
            token_hash=hash_token(token),
            created_at=stamp,
            expires_at=future_str(),
            revoked_at="",
        )
    )
    user.last_login_at = stamp
    db.commit()
    log_login(db, request, username, user, True, "")

    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )
    return user


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    vocab_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
    db: Session = Depends(get_db),
):
    if vocab_session:
        db.query(AuthToken).filter(
            AuthToken.token_hash == hash_token(vocab_session),
            AuthToken.revoked_at == "",
        ).update({AuthToken.revoked_at: now_str()}, synchronize_session=False)
        db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(require_user_pending)):
    return user


@router.post("/password", status_code=204)
def change_password(
    payload: PasswordChangeIn,
    request: Request,
    vocab_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
    db: Session = Depends(get_db),
    user: User = Depends(require_user_pending),
):
    if not verify_password(payload.old_password or "", user.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")
    error = validate_new_password(payload.new_password or "", payload.old_password or "")
    if error:
        raise HTTPException(status_code=400, detail=error)

    was_forced = bool(user.must_change_password)
    user.password_hash = hash_password(payload.new_password)
    user.password_changed_at = now_str()
    user.must_change_password = 0
    current_hash = hash_token(vocab_session or "")
    db.query(AuthToken).filter(
        AuthToken.user_id == user.id,
        AuthToken.token_hash != current_hash,
        AuthToken.revoked_at == "",
    ).update({AuthToken.revoked_at: now_str()}, synchronize_session=False)
    log_audit(
        db,
        user,
        "user.password_change",
        "user",
        user.id,
        user.id,
        {"forced": was_forced},
        request,
    )
    db.commit()
    return Response(status_code=204)
