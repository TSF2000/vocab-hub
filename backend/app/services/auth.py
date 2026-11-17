# -*- coding: utf-8 -*-
"""Password hashing, opaque session tokens and password policy."""
import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

INITIAL_PASSWORD = "123456"
PBKDF2_ITERATIONS = 260000
COOKIE_NAME = "vocab_session"
SESSION_DAYS = 30


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def future_str(days: int = SESSION_DAYS) -> str:
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(digest).decode("ascii")
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt_b64}${hash_b64}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iterations, salt_b64, hash_b64 = (encoded or "").split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(digest, expected)
    except (ValueError, TypeError):
        return False


def validate_new_password(password: str, old_password: str) -> str:
    """Return an error message, or an empty string when the password is acceptable."""
    if not isinstance(password, str):
        return "新密码格式不正确"
    if len(password) < 8 or len(password) > 64:
        return "新密码长度需为 8-64 个字符"
    if password == old_password:
        return "新密码不能与原密码相同"
    has_letter = any(ch.isalpha() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_letter and has_digit):
        return "新密码需同时包含字母和数字"
    return ""


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()
