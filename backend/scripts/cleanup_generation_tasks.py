# -*- coding: utf-8 -*-
"""清理异步生成任务快照：默认只统计，不删除任何行。

    python scripts/cleanup_generation_tasks.py
    python scripts/cleanup_generation_tasks.py --delete
    python scripts/cleanup_generation_tasks.py --delete --failed-days 90 --succeeded-days 180

只删除终态任务；``words`` 中已生成的内容不受影响。
"""
import argparse
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal  # noqa: E402
from app.models import GenerationTask  # noqa: E402
from app.timeutil import now  # noqa: E402

TERMINAL = ("succeeded", "failed", "skipped", "cancelled")


def _cutoff(days: int) -> str:
    return (now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def main() -> int:
    parser = argparse.ArgumentParser(description="生成任务快照清理（默认只统计）")
    parser.add_argument("--failed-days", type=int, default=90, help="失败/跳过/取消任务保留天数")
    parser.add_argument("--succeeded-days", type=int, default=180, help="成功任务保留天数")
    parser.add_argument("--delete", action="store_true", help="确认删除到期行")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不删除（默认行为）")
    parser.add_argument("--batch-size", type=int, default=2000, help="每批删除行数")
    args = parser.parse_args()

    failed_cutoff = _cutoff(args.failed_days)
    succeeded_cutoff = _cutoff(args.succeeded_days)
    db = SessionLocal()
    try:
        failed_query = db.query(GenerationTask).filter(
            GenerationTask.status.in_(("failed", "skipped", "cancelled")),
            GenerationTask.finished_at < failed_cutoff,
        )
        succeeded_query = db.query(GenerationTask).filter(
            GenerationTask.status == "succeeded",
            GenerationTask.finished_at < succeeded_cutoff,
        )
        failed_total = failed_query.count()
        succeeded_total = succeeded_query.count()
        if not args.delete or args.dry_run:
            print(f"[只统计] 失败/跳过/取消任务 {failed_total} 行早于 {failed_cutoff}")
            print(f"[只统计] 成功任务 {succeeded_total} 行早于 {succeeded_cutoff}")
            print("未删除任何数据；确认后加 --delete 执行清理。")
            return 0

        deleted = 0
        for query in (failed_query, succeeded_query):
            while True:
                ids = [
                    row[0]
                    for row in query.with_entities(GenerationTask.id)
                    .limit(args.batch_size)
                    .all()
                ]
                if not ids:
                    break
                deleted += (
                    db.query(GenerationTask)
                    .filter(GenerationTask.id.in_(ids))
                    .delete(synchronize_session=False)
                )
                db.commit()
        print(f"已删除 {deleted} 行终态任务（words 内容不受影响）")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
