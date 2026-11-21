# -*- coding: utf-8 -*-
"""建表与幂等迁移，供部署流程在启动服务前调用。

    python scripts/init_db.py

应用启动时不再自动建表/迁移；数据库不可用时本脚本会直接失败，避免带着
错误配置启动服务。失败信息只输出可读原因，不打印原始异常堆栈。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _ensure_database() -> int:
    """Create the MySQL database first when it does not exist yet."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from prepare_db import main as prepare_main
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 无法加载数据库预检脚本：{type(exc).__name__}: {exc}")
        return 2
    return prepare_main()


def main() -> int:
    code = _ensure_database()
    if code != 0:
        print("[提示] 数据库未就绪，已停止建表。请按上方提示修复后重试。")
        return code

    try:
        from app.database import init_db
    except RuntimeError:
        print("[错误] 数据库连接失败，未能初始化表结构（原因见上方 [db] 输出）。")
        print("[提示] 请先执行 python scripts/prepare_db.py 检查并创建数据库。")
        return 2
    except ModuleNotFoundError as exc:
        print(f"[错误] 缺少模块“{exc.name}”，部署文件不完整或依赖未安装。")
        print("[提示] 请重新拉取代码，并执行 python -m pip install -r requirements.txt")
        return 2
    except Exception as exc:  # noqa: BLE001 - 配置错误时给出原因而非堆栈
        print(f"[错误] 加载数据库配置失败：{type(exc).__name__}: {exc}")
        print("[提示] 请检查 backend/.env 中的 VOCAB_DB_URL。")
        return 2

    try:
        init_db()
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 建表或迁移失败：{type(exc).__name__}: {exc}")
        print("[提示] 请确认数据库账号有建表/改表权限，或先执行 scripts/prepare_db.py。")
        return 2
    print("数据库初始化/迁移完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
