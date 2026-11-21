# -*- coding: utf-8 -*-
"""日志手工清理：默认只统计，不删除任何行。

日志不再按天数自动清理；下面的天数参数只在显式加 --delete 时用于手工清理。

    python scripts/cleanup_audit_logs.py                    # 只统计，不删除
    python scripts/cleanup_audit_logs.py --delete           # 按默认阈值手工删除
    python scripts/cleanup_audit_logs.py --delete --login-days 180 --audit-days 730 --access-days 90

删除只按整行到期执行，绝不改写历史内容。
"""
import argparse
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal  # noqa: E402
from app.models import AccessLog, AuditLog, LoginLog  # noqa: E402
from app.timeutil import now  # noqa: E402


def _cutoff(days: int) -> str:
    return (now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def main() -> int:
    parser = argparse.ArgumentParser(description="日志手工清理（默认只统计，不删除）")
    parser.add_argument("--login-days", type=int, default=180, help="登录日志清理阈值（天）")
    parser.add_argument("--audit-days", type=int, default=730, help="操作日志清理阈值（天）")
    parser.add_argument("--access-days", type=int, default=90, help="访客日志清理阈值（天）")
    parser.add_argument(
        "--delete",
        action="store_true",
        help="确认删除到期行；不加时只统计，不做任何删除",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计，不删除（默认行为）")
    parser.add_argument("--batch-size", type=int, default=2000, help="每批删除行数")
    args = parser.parse_args()

    login_cutoff = _cutoff(args.login_days)
    audit_cutoff = _cutoff(args.audit_days)
    access_cutoff = (now() - timedelta(days=args.access_days)).strftime("%Y-%m-%d")
    db = SessionLocal()
    try:
        login_query = db.query(LoginLog).filter(LoginLog.created_at < login_cutoff)
        audit_query = db.query(AuditLog).filter(AuditLog.created_at < audit_cutoff)
        access_query = db.query(AccessLog).filter(AccessLog.stat_date < access_cutoff)
        login_total = login_query.count()
        audit_total = audit_query.count()
        access_total = access_query.count()
        if not args.delete or args.dry_run:
            print(f"[只统计] 登录日志 {login_total} 行早于 {login_cutoff}")
            print(f"[只统计] 操作日志 {audit_total} 行早于 {audit_cutoff}")
            print(f"[只统计] 访客日志 {access_total} 行早于 {access_cutoff}")
            print("未删除任何数据；确认后加 --delete 执行手工清理。")
            return 0

        login_deleted = 0
        while True:
            ids = [
                row[0]
                for row in login_query.with_entities(LoginLog.id)
                .limit(args.batch_size)
                .all()
            ]
            if not ids:
                break
            login_deleted += (
                db.query(LoginLog).filter(LoginLog.id.in_(ids)).delete(synchronize_session=False)
            )
            db.commit()

        audit_deleted = 0
        while True:
            ids = [
                row[0]
                for row in audit_query.with_entities(AuditLog.id)
                .limit(args.batch_size)
                .all()
            ]
            if not ids:
                break
            audit_deleted += (
                db.query(AuditLog).filter(AuditLog.id.in_(ids)).delete(synchronize_session=False)
            )
            db.commit()

        access_deleted = 0
        while True:
            ids = [
                row[0]
                for row in access_query.with_entities(AccessLog.id)
                .limit(args.batch_size)
                .all()
            ]
            if not ids:
                break
            access_deleted += (
                db.query(AccessLog).filter(AccessLog.id.in_(ids)).delete(synchronize_session=False)
            )
            db.commit()

        print(
            f"登录日志删除 {login_deleted} 行（阈值 {args.login_days} 天），"
            f"操作日志删除 {audit_deleted} 行（阈值 {args.audit_days} 天），"
            f"访客日志删除 {access_deleted} 行（阈值 {args.access_days} 天）"
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
