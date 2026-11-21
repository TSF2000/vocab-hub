# -*- coding: utf-8 -*-
"""部署后校验：确认关键表与新列都已存在。

    python scripts/verify_schema.py

必须在 scripts/init_db.py 之后执行；失败时返回 2 并给出明确的修复提示。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REQUIRED_TABLES = {
    "users",
    "student_profiles",
    "assignments",
    "assignment_items",
    "practice_sessions",
    "practice_questions",
    "word_marks",
    "auth_tokens",
    "daily_review_plans",
    "daily_review_plan_items",
}
REQUIRED_COLUMNS = {
    "student_profiles": {"stage_grade", "qq", "wechat", "email", "phone"},
    "assignments": {"mode", "start_at", "cancelled_at"},
}


def main() -> int:
    try:
        from sqlalchemy import inspect

        from app import config
        from app.database import engine
        from app.db_url import explain_db_error
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 无法加载数据库配置：{type(exc).__name__}: {exc}")
        print("[提示] 请检查 backend/.env 与 Python 依赖是否完整。")
        return 2

    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
    except Exception as exc:  # noqa: BLE001
        print("[错误] 无法连接数据库，无法校验表结构。")
        print("[db] " + explain_db_error(exc, config.DB_URL, action="连接数据库").replace("\n", "\n[db] "))
        return 2

    missing_tables = sorted(REQUIRED_TABLES - tables)
    missing_columns = {}
    for table, columns in REQUIRED_COLUMNS.items():
        if table not in tables:
            continue
        existing = {item["name"] for item in inspector.get_columns(table)}
        missing = sorted(columns - existing)
        if missing:
            missing_columns[table] = missing

    if missing_tables or missing_columns:
        if missing_tables:
            print("[schema] 缺少表：" + ", ".join(missing_tables))
        for table, columns in missing_columns.items():
            print(f"[schema] {table} 缺少列：" + ", ".join(columns))
        print("[提示] 请重新执行：python scripts/init_db.py")
        print("[提示] 若仍失败，请确认数据库账号具备 CREATE / ALTER 权限。")
        return 2

    print("[schema] 关键表与新增字段校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
