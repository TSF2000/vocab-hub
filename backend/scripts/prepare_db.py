# -*- coding: utf-8 -*-
"""部署前数据库预检：自动创建 MySQL 库并给出可读错误。

    python scripts/prepare_db.py

- 未配置 VOCAB_DB_URL：使用 SQLite，仅创建 data 目录。
- 配置了 MySQL：检查驱动、账号、端口，自动创建 utf8mb4 数据库，并校验字符集。
- 失败时退出码为 2，输出具体缺什么以及修复命令，不打印原始异常堆栈。

本脚本必须在 scripts/init_db.py 之前执行，重复执行安全。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text  # noqa: E402

from app import config  # noqa: E402
from app.db_url import explain_db_error, parse_mysql_url, safe_db_url  # noqa: E402


def _prepare_mysql(url: str) -> int:
    try:
        server_url, database, user, host, port = parse_mysql_url(url)
    except ValueError as exc:
        print(f"[db] {exc}")
        return 2

    print(f"[db] 目标 MySQL：{safe_db_url(url)}")
    print(f"[db] 账号：{user or '未指定'}，主机：{host}:{port}")

    try:
        import pymysql  # noqa: F401
    except ModuleNotFoundError:
        print(
            "[db] 缺少 MySQL 驱动 PyMySQL。\n"
            "[db] 请在 backend 目录执行：python -m pip install -r requirements.txt"
        )
        return 2

    engine = create_engine(server_url, pool_pre_ping=True, connect_args={"connect_timeout": 8})
    try:
        with engine.connect() as conn:
            version = conn.execute(text("SELECT VERSION()")).scalar()
            print(f"[db] 已连接 MySQL {version}")
            quoted = database.replace("`", "``")
            conn.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{quoted}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            )
            conn.commit()
    except Exception as exc:  # noqa: BLE001 - 部署阶段输出可读原因
        print("[db] " + explain_db_error(exc, url, action="连接 MySQL").replace("\n", "\n[db] "))
        return 2
    finally:
        engine.dispose()

    # 再连一次目标库，确认库可用、字符集正确
    target = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 8})
    try:
        with target.connect() as conn:
            charset = conn.execute(text("SELECT @@character_set_database")).scalar()
            collation = conn.execute(text("SELECT @@collation_database")).scalar()
            print(f"[db] 数据库 {database} 已就绪（{charset} / {collation}）")
            if (charset or "").lower() != "utf8mb4":
                print(
                    "[db] 警告：现有数据库字符集不是 utf8mb4，中文可能显示异常。\n"
                    f"[db] 可执行：ALTER DATABASE `{database}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                )
    except Exception as exc:  # noqa: BLE001
        print("[db] " + explain_db_error(exc, url, action="打开目标数据库").replace("\n", "\n[db] "))
        return 2
    finally:
        target.dispose()

    return 0


def main() -> int:
    url = (os.environ.get("VOCAB_DB_URL") or "").strip()
    if not url or url.startswith("sqlite"):
        print(f"[db] 未配置 MySQL，使用 SQLite：{config.SQLITE_URL}")
        print("[db] 如需 MySQL，请在 backend/.env 写入 VOCAB_DB_URL 后重新部署。")
        return 0
    return _prepare_mysql(url)


if __name__ == "__main__":
    sys.exit(main())
