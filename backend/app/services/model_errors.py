# -*- coding: utf-8 -*-
"""Typed errors for local model calls.

The async generation worker needs to distinguish "cannot retry" from
"model is down / slow" so it can choose between ``failed``, ``pending`` and
``skipped``. Legacy synchronous callers keep swallowing these errors.
"""
import socket
import urllib.error

RETRYABLE_CODES = {
    "model_unavailable",
    "timeout",
    "unreachable",
    "http_error",
    "invalid_json",
    "invalid_schema",
    "truncated",
    "empty_result",
    "lease_expired",
}

MESSAGES = {
    "model_unconfigured": "未配置本地模型",
    "model_unavailable": "本地模型不可达，可重试",
    "timeout": "生成超时，可重试",
    "unreachable": "本地模型不可达，可重试",
    "http_error": "模型服务报错，可重试",
    "invalid_json": "模型返回格式异常，可重试",
    "invalid_schema": "模型返回内容不完整，可重试",
    "truncated": "模型输出被截断，可重试",
    "empty_result": "未生成有效内容，可重试",
    "word_missing": "单词不存在",
    "builtin_miss": "内置词典未收录，需配置本地模型",
    "lease_expired": "生成中断，已重新排队",
    "cancelled": "已取消",
}


class ModelError(Exception):
    """A model-call failure with a machine-readable ``code``."""

    def __init__(self, code: str, message: str = "", retryable: bool | None = None):
        self.code = code
        self.message = message or MESSAGES.get(code, "生成失败")
        self.retryable = RETRYABLE_CODES.__contains__(code) if retryable is None else retryable
        super().__init__(self.message)


def from_exception(exc: Exception) -> ModelError:
    """Map urllib/socket failures onto stable error codes."""
    if isinstance(exc, urllib.error.HTTPError):
        retryable = 500 <= int(exc.code or 0) < 600
        return ModelError("http_error", f"模型服务返回 {exc.code}", retryable=retryable)
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return ModelError("timeout")
        return ModelError("unreachable")
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return ModelError("timeout")
    text = str(exc or "").lower()
    if "timed out" in text or "timeout" in text:
        return ModelError("timeout")
    return ModelError("unreachable")
