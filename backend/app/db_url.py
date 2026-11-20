# -*- coding: utf-8 -*-
"""MySQL 连接串解析与可读错误提示。

这个模块不创建数据库引擎，部署脚本可以在导入 app.database 之前先用它
做预检，避免把原始驱动异常直接抛给使用者。
"""
import re

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def safe_db_url(url: str) -> str:
    """隐藏密码后的连接串，可安全打印。"""
    try:
        return make_url(url).render_as_string(hide_password=True)
    except Exception:  # noqa: BLE001 - 非法连接串时按原样截断
        return (url or "")[:120]


def parse_mysql_url(url: str):
    """返回 (server_url, database, user, host, port)，非 MySQL 或非法时抛 ValueError。"""
    try:
        parsed = make_url(url)
    except ArgumentError as exc:
        raise ValueError(f"VOCAB_DB_URL 格式不正确：{exc}") from exc
    if not parsed.drivername.startswith("mysql"):
        raise ValueError(f"VOCAB_DB_URL 不是 MySQL 连接串（当前驱动：{parsed.drivername}）")
    if not parsed.database:
        raise ValueError("VOCAB_DB_URL 缺少数据库名，例如 ...:3306/vocab_hub?charset=utf8mb4")
    server_url = parsed._replace(database=None)
    return server_url, parsed.database, parsed.username or "", parsed.host or "127.0.0.1", parsed.port or 3306


def _errno(exc: Exception) -> int | None:
    orig = getattr(exc, "orig", exc)
    args = getattr(orig, "args", ())
    if args and isinstance(args[0], int):
        return args[0]
    match = re.search(r"\((\d{4}),", str(exc))
    return int(match.group(1)) if match else None


def explain_db_error(exc: Exception, url: str, action: str = "连接 MySQL") -> str:
    """把常见数据库异常翻译成可执行的修复建议。"""
    errno = _errno(exc)
    text = str(exc)
    target = safe_db_url(url)
    parsed = None
    try:
        parsed = make_url(url)
    except Exception:  # noqa: BLE001
        pass
    who = ""
    if parsed is not None:
        who = f"{parsed.username or '未指定用户'}@{parsed.host or '127.0.0.1'}:{parsed.port or 3306}"

    if isinstance(exc, ModuleNotFoundError) or "No module named 'pymysql'" in text:
        return (
            "缺少 MySQL 驱动 PyMySQL。请在 backend 目录执行：\n"
            "  python -m pip install -r requirements.txt\n"
            "（requirements.txt 已包含 pymysql 与 cryptography）"
        )
    if "cryptography package is required" in text or "cryptography" in text.lower() and errno == 2059:
        return (
            "当前 MySQL 账号使用 caching_sha2_password，但缺少 cryptography 依赖。\n"
            "请执行：python -m pip install cryptography\n"
            "或改用 mysql_native_password 账号。"
        )
    if errno == 1045:
        return (
            f"{action}失败：账号或密码错误（{who}）。\n"
            "请检查 VOCAB_DB_URL 中的用户名和密码；如果账号只允许本机登录，请确认主机为 127.0.0.1。\n"
            "可在 MySQL 中创建专用账号：\n"
            "  CREATE USER 'vocab'@'127.0.0.1' IDENTIFIED BY '你的密码';\n"
            "  GRANT ALL PRIVILEGES ON vocab_hub.* TO 'vocab'@'127.0.0.1';"
        )
    if errno == 1044:
        return (
            f"{action}失败：账号 {who} 无权访问或创建数据库。\n"
            "请授予权限后重试：\n"
            "  GRANT ALL PRIVILEGES ON vocab_hub.* TO 'vocab'@'127.0.0.1';\n"
            "  FLUSH PRIVILEGES;"
        )
    if errno == 1049:
        return (
            f"{action}失败：数据库不存在，且当前账号无法自动创建。\n"
            "请用有权限的账号先执行：\n"
            "  CREATE DATABASE vocab_hub CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n"
            f"目标：{target}"
        )
    if errno in (2002, 2003):
        return (
            f"{action}失败：无法连接 {who}，MySQL 服务可能未启动或端口不对。\n"
            "请确认 MySQL 已启动、端口正确，并检查防火墙/安全组。\n"
            f"目标：{target}"
        )
    if errno == 1698:
        return (
            f"{action}失败：{who} 使用 auth_socket 认证，不能通过密码登录。\n"
            "请用 sudo mysql 创建专用密码账号，并把 VOCAB_DB_URL 指向该账号。"
        )
    if errno in (1115, 1064) and "charset" in text.lower():
        return (
            f"{action}失败：MySQL 不支持 utf8mb4 字符集，请升级到 MySQL 5.7+。\n"
            f"目标：{target}"
        )
    if errno == 2059 or "Authentication plugin" in text:
        return (
            f"{action}失败：无法加载 MySQL 认证插件，通常是缺少 cryptography。\n"
            "请执行：python -m pip install cryptography"
        )
    return (
        f"{action}失败（{type(exc).__name__}）：{text}\n"
        f"目标：{target}\n"
        "请检查 MySQL 服务、VOCAB_DB_URL 中的账号密码与数据库名。"
    )
