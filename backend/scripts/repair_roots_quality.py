# -*- coding: utf-8 -*-
"""词根历史数据清理脚本（默认 dry-run，不写库）。

目标：把“整词当词根 / 单成分截断 / 多成分拼不回原词”的词根记录标记为
``decomposable=false``，保留同族词，不再展示伪拆解。

用法：
  # 预览（默认）
  python scripts/repair_roots_quality.py --sample 20

  # 只导出受影响行级 JSON 备份（不写库）
  python scripts/repair_roots_quality.py --backup-only

  # 真正执行（需要第二次确认；必须提供备份）
  python scripts/repair_roots_quality.py --apply --yes --backup <json> --batch 100

  # 从备份回滚
  python scripts/repair_roots_quality.py --restore <json> --yes --batch 100
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from app import config  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Word  # noqa: E402
from app.services.roots import (  # noqa: E402
    NOT_DECOMPOSABLE_EXPLANATION,
    affix_violations,
)

BACKUP_DIR = os.path.join(BACKEND_DIR, "data", "backups")
REPORT_DIR = os.path.join(BACKEND_DIR, "data", "reports")
CLEAN_ROOTS_TEXT = "不可拆解"


def alpha(text: str) -> str:
    return re.sub(r"[^a-z]", "", (text or "").lower())


def load_json(raw: str) -> dict:
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def classify(row: Word) -> tuple[str, list[dict]]:
    data = load_json(row.roots_data)
    parts = [p for p in (data.get("parts") or []) if isinstance(p, dict)]
    if not parts:
        return "empty", parts
    texts = [str(p.get("text") or "") for p in parts]
    whole = (
        len(parts) == 1
        and parts[0].get("type") == "root"
        and alpha(texts[0]) == alpha(row.word)
    )
    reconstruct = alpha("".join(texts)) == alpha(row.word)
    if whole:
        return "a_whole_word_root", parts
    if len(parts) == 1 and not reconstruct:
        return "a_single_truncated", parts
    if not reconstruct:
        return "b_multi_not_reconstruct", parts
    return "valid", parts


def clean_payload(data: dict) -> dict:
    kin = data.get("kin") or []
    if isinstance(kin, str):
        kin = [item.strip() for item in re.split(r"[,，;；\s]+", kin) if item.strip()]
    return {
        "parts": [],
        "explanation": NOT_DECOMPOSABLE_EXPLANATION,
        "kin": kin,
        "source": "cleanup",
        "decomposable": False,
    }


def row_snapshot(row: Word) -> dict:
    return {
        "id": row.id,
        "word": row.word,
        "roots": row.roots or "",
        "kin": row.kin or "",
        "roots_data": row.roots_data or "",
    }


def checksum(rows: list[dict]) -> str:
    payload = "\n".join(
        f"{row['id']}|{row['word']}|{row['roots_data']}"
        for row in sorted(rows, key=lambda item: int(item["id"]))
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def spread(items: list, count: int) -> list:
    if len(items) <= count:
        return items
    step = len(items) / count
    return [items[int(index * step)] for index in range(count)]


def mask_url(url: str) -> str:
    return re.sub(r"//([^:/]+):([^@]+)@", r"//\1:***@", url or "")


def write_json(path: str, payload: dict) -> int:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return os.path.getsize(path)


def load_backup(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def make_report(rows: list[Word]) -> tuple[dict, dict[int, str]]:
    classes: dict[int, str] = {}
    parts_by_id: dict[int, list[dict]] = {}
    counts = {
        "a_whole_word_root": 0,
        "a_single_truncated": 0,
        "b_multi_not_reconstruct": 0,
        "valid": 0,
        "empty": 0,
    }
    for row in rows:
        kind, parts = classify(row)
        classes[row.id] = kind
        parts_by_id[row.id] = parts
        counts[kind] += 1

    whitelist_rows = 0
    whitelist_by_class = {
        "a_whole_word_root": 0,
        "a_single_truncated": 0,
        "b_multi_not_reconstruct": 0,
        "valid": 0,
        "empty": 0,
    }
    whitelist_by_affix: dict[str, int] = {}
    whitelist_examples: list[dict] = []
    for row in rows:
        parts = parts_by_id[row.id]
        violations = affix_violations(parts)
        if not violations:
            continue
        whitelist_rows += 1
        whitelist_by_class[classes[row.id]] += 1
        for part in violations:
            key = f"{part.get('type')}:{part.get('text')}"
            whitelist_by_affix[key] = whitelist_by_affix.get(key, 0) + 1
        if len(whitelist_examples) < 20:
            whitelist_examples.append(
                {
                    "word": row.word,
                    "class": classes[row.id],
                    "parts": [(p.get("type"), p.get("text")) for p in parts],
                    "violations": [
                        (p.get("type"), p.get("text")) for p in violations
                    ],
                }
            )

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "db_url": mask_url(config.DB_URL),
        "total_words": len(rows),
        "counts": counts,
        "affected_total": counts["a_whole_word_root"]
        + counts["a_single_truncated"]
        + counts["b_multi_not_reconstruct"],
        "whitelist": {
            "rows_with_violation": whitelist_rows,
            "by_class": whitelist_by_class,
            "by_affix_top": sorted(
                whitelist_by_affix.items(), key=lambda item: item[1], reverse=True
            )[:20],
            "examples": whitelist_examples,
        },
    }
    return report, classes


def print_summary(report: dict) -> None:
    counts = report["counts"]
    print("数据库:", report["db_url"])
    print("总词数:", report["total_words"])
    print("受影响条数:", report["affected_total"])
    print("  整词当词根:", counts["a_whole_word_root"])
    print("  单成分截断:", counts["a_single_truncated"])
    print("  多成分拼不回:", counts["b_multi_not_reconstruct"])
    print("  结构有效:", counts["valid"])
    print("  空 roots_data:", counts["empty"])
    whitelist = report["whitelist"]
    print("白名单拦截行数:", whitelist["rows_with_violation"])
    print("  按类型:", json.dumps(whitelist["by_class"], ensure_ascii=False))
    print("  Top 违规词缀:", json.dumps(whitelist["by_affix_top"][:10], ensure_ascii=False))


def print_samples(rows: list[Word], classes: dict[int, str], sample: int) -> list[dict]:
    phase_a = [r for r in rows if classes[r.id].startswith("a_")]
    phase_b = [r for r in rows if classes[r.id] == "b_multi_not_reconstruct"]
    picked = spread(phase_a, sample // 2) + spread(phase_b, sample - sample // 2)
    output: list[dict] = []
    print("\n修复前后抽样（%d 条）:" % len(picked))
    for row in picked:
        data = load_json(row.roots_data)
        parts = [
            (p.get("type"), p.get("text"))
            for p in (data.get("parts") or [])
            if isinstance(p, dict)
        ]
        item = {
            "id": row.id,
            "word": row.word,
            "class": classes[row.id],
            "before_roots": row.roots or "",
            "before_parts": parts,
            "before_source": data.get("source"),
            "after_parts": [],
            "after_roots": CLEAN_ROOTS_TEXT,
            "after_decomposable": False,
        }
        output.append(item)
        print(
            f"  {row.word:20s} [{classes[row.id]}] "
            f"before={parts or row.roots} -> after=不可拆解"
        )
    return output


def backup_only(rows: list[Word], path: str) -> None:
    snapshots = [row_snapshot(row) for row in rows]
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "db_url": mask_url(config.DB_URL),
        "count": len(snapshots),
        "sha256": checksum(snapshots),
        "rows": snapshots,
    }
    size = write_json(path, payload)
    saved = load_backup(path)
    saved_rows = saved.get("rows") or []
    ok = (
        len(saved_rows) == len(snapshots)
        and checksum(saved_rows) == payload["sha256"]
    )
    print("行级备份:", path)
    print("  条数:", len(saved_rows), "大小:", size, "bytes")
    print("  sha256:", payload["sha256"])
    print("  可读性校验:", "OK" if ok else "FAILED")
    if not ok:
        raise SystemExit("备份校验失败，停止")


def restore(backup_path: str, batch: int, yes: bool) -> None:
    if not yes:
        raise SystemExit("restore 需要 --yes 确认")
    backup = load_backup(backup_path)
    rows = backup.get("rows") or []
    if not rows:
        raise SystemExit("备份文件没有 rows")
    print("回滚:", backup_path, "条数:", len(rows))
    db = SessionLocal()
    try:
        ids = [int(row["id"]) for row in rows]
        by_id = {int(row["id"]): row for row in rows}
        for start in range(0, len(ids), batch):
            chunk = ids[start : start + batch]
            try:
                for word_id in chunk:
                    word = db.get(Word, word_id)
                    if not word:
                        raise RuntimeError(f"word {word_id} 不存在")
                    source = by_id[word_id]
                    word.roots = source.get("roots") or ""
                    word.kin = source.get("kin") or ""
                    word.roots_data = source.get("roots_data") or ""
                db.commit()
            except Exception:
                db.rollback()
                print(f"回滚失败于批次 {start}-{start + len(chunk) - 1}，之前批次已提交")
                raise
            print(f"  已回滚 {start + len(chunk)}/{len(ids)}")
        print("回滚完成")
    finally:
        db.close()


def apply(rows: list[Word], backup_path: str, batch: int, yes: bool) -> None:
    if not yes:
        raise SystemExit("apply 需要 --yes 确认")
    if not backup_path or not os.path.exists(backup_path):
        raise SystemExit("apply 必须提供存在的 --backup 行级备份")
    backup = load_backup(backup_path)
    backup_rows = backup.get("rows") or []
    backup_ids = {int(row["id"]) for row in backup_rows}
    target_ids = {row.id for row in rows}
    if backup_ids != target_ids:
        raise SystemExit("备份 id 与本次目标不一致，拒绝执行")
    if backup.get("sha256") != checksum(backup_rows):
        raise SystemExit("备份 sha256 校验失败，拒绝执行")

    print("执行清理:", len(rows), "条，批量", batch)
    db = SessionLocal()
    committed_until = -1
    try:
        ids = sorted(target_ids)
        for start in range(0, len(ids), batch):
            chunk = ids[start : start + batch]
            try:
                for word_id in chunk:
                    word = db.get(Word, word_id)
                    if not word:
                        raise RuntimeError(f"word {word_id} 不存在")
                    payload = clean_payload(load_json(word.roots_data))
                    word.roots_data = json.dumps(payload, ensure_ascii=False)
                    word.roots = CLEAN_ROOTS_TEXT
                db.commit()
            except Exception:
                db.rollback()
                print(
                    f"失败于批次 {start}-{start + len(chunk) - 1}；"
                    f"已提交到 id {committed_until}。"
                )
                print("回滚命令：")
                print(
                    f"  python scripts/repair_roots_quality.py --restore {backup_path} "
                    f"--yes --batch {batch}"
                )
                raise
            committed_until = chunk[-1]
            updated = (
                db.query(Word)
                .filter(Word.id.in_(chunk), Word.roots == CLEAN_ROOTS_TEXT)
                .count()
            )
            if updated != len(chunk):
                raise RuntimeError(f"批次校验失败: expected {len(chunk)}, got {updated}")
            print(f"  已提交 {start + len(chunk)}/{len(ids)}，最后 id={committed_until}")
        print("清理完成；最后提交 id =", committed_until)
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="词根历史数据清理（默认 dry-run）")
    parser.add_argument("--apply", action="store_true", help="真正写库")
    parser.add_argument("--backup-only", action="store_true", help="只导出行级备份")
    parser.add_argument("--restore", default="", help="从行级备份回滚")
    parser.add_argument("--backup", default="", help="行级备份 JSON 路径")
    parser.add_argument("--report", default="", help="dry-run 报告 JSON 路径")
    parser.add_argument("--sample", type=int, default=20)
    parser.add_argument("--batch", type=int, default=100)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="", help="逗号分隔的 word id")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    os.makedirs(BACKUP_DIR, exist_ok=True)
    os.makedirs(REPORT_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    if args.restore:
        restore(args.restore, args.batch, args.yes)
        return

    db = SessionLocal()
    try:
        rows = db.query(Word).filter(Word.deleted_at == "").order_by(Word.id).all()
    finally:
        db.close()

    report, classes = make_report(rows)
    targets = [
        row
        for row in rows
        if classes[row.id]
        in ("a_whole_word_root", "a_single_truncated", "b_multi_not_reconstruct")
    ]
    if args.ids:
        wanted = {int(item) for item in args.ids.split(",") if item.strip()}
        targets = [row for row in targets if row.id in wanted]
    if args.limit:
        targets = targets[: args.limit]

    if args.backup_only:
        path = args.backup or os.path.join(BACKUP_DIR, f"words_repair_ids_{stamp}.json")
        backup_only(targets, path)
        return

    if args.apply:
        apply(targets, args.backup, args.batch, args.yes)
        return

    print_summary(report)
    samples = print_samples(rows, classes, args.sample)
    report["target_count"] = len(targets)
    report["target_ids"] = [row.id for row in targets]
    report["sample"] = samples
    report["apply_plan"] = {
        "batch": args.batch,
        "transaction": "每个批次单独事务，失败仅回滚当前批次",
        "backup_required": True,
        "rollback": "使用 --restore <backup.json> --yes",
    }
    path = args.report or os.path.join(REPORT_DIR, f"repair_roots_dryrun_{stamp}.json")
    size = write_json(path, report)
    print("\ndry-run 报告:", path)
    print("报告大小:", size, "bytes")
    print("未写库；确认后再执行 --apply --yes --backup <json>")


if __name__ == "__main__":
    main()
