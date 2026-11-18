# -*- coding: utf-8 -*-
"""建表与幂等迁移，供部署流程在启动服务前调用。

    python scripts/init_db.py

应用启动时不再自动建表/迁移；数据库不可用时本脚本会直接失败，避免带着
错误配置启动服务。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import init_db  # noqa: E402


def main() -> int:
    init_db()
    print("数据库初始化/迁移完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
