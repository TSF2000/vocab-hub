# -*- coding: utf-8 -*-
"""审计日志保留期清理：只删除到期行，绝不改写历史（不做就地脱敏）。

    python scripts/cleanup_audit_logs.py              # 按默认保留期删除
    python scripts/cleanup_audit_logs.py --dry-run    # 只统计，不删除
    python scripts/cleanup_audit_logs.py --login-days 180 --audit-days 730 --access-days 90

脱敏在查询层动态完成（services.audit.mask_ip），历史行保持原样。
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
    parser = argparse.ArgumentParser(description="清理过期登录/操作日志")
    parser.add_argument("--login-days", type=int, default=180, help="登录日志保留天数")
    parser.add_argument("--audit-days", type=int, default=730, help="操作日志保留天数（24 个月）")
    parser.add_argument("--access-days", type=int, default=90, help="访客日志保留天数")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不删除")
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
        if args.dry_run:
            print(f"[dry-run] 登录日志将删除 {login_total} 行（< {login_cutoff}）")
            print(f"[dry-run] 操作日志将删除 {audit_total} 行（< {audit_cutoff}）")
            print(f"[dry-run] 访客日志将删除 {access_total} 行（< {access_cutoff}）")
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
            f"登录日志删除 {login_deleted} 行（保留 {args.login_days} 天），"
            f"操作日志删除 {audit_deleted} 行（保留 {args.audit_days} 天），"
            f"访客日志删除 {access_deleted} 行（保留 {args.access_days} 天）"
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
