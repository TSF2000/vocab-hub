# -*- coding: utf-8 -*-
"""校验音频缓存完整性：文件缺失、体积异常或不是有效 MP3 时重新生成。

部署脚本（deploy.ps1 / deploy.sh）会在重启服务前调用本脚本，也可以手动执行：

    python scripts/check_audio.py                 # 校验并补齐单词发音、中文释义、英文例句
    python scripts/check_audio.py --dry-run       # 只检查，不生成、不删除
    python scripts/check_audio.py --limit 20      # 本次最多生成 20 个，便于验证
    python scripts/check_audio.py --concurrency 8 # 覆盖 TTS 并发数（默认 8）
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Word  # noqa: E402
from app.services.audio import (  # noqa: E402
    audio_path,
    example_audio_path,
    generate_missing_audio,
    generate_missing_example_audio,
)

MIN_BYTES = 1024
HEAD_BYTES = 8192
DEFAULT_CONCURRENCY = 8


def is_valid_mp3(path: str) -> bool:
    """存在、体积合理，且头部能找到 MP3 帧同步头。"""
    try:
        if os.path.getsize(path) < MIN_BYTES:
            return False
        with open(path, "rb") as fh:
            head = fh.read(HEAD_BYTES)
    except OSError:
        return False
    if len(head) < 2:
        return False

    start = 0
    if head[:3] == b"ID3" and len(head) >= 10:
        tag_size = (
            ((head[6] & 0x7F) << 21)
            | ((head[7] & 0x7F) << 14)
            | ((head[8] & 0x7F) << 7)
            | (head[9] & 0x7F)
        )
        start = min(10 + tag_size, len(head))

    for i in range(start, len(head) - 1):
        if head[i] != 0xFF:
            continue
        b1 = head[i + 1]
        # 同步码 + 合法版本 / 层，排除保留值
        if (b1 & 0xE0) == 0xE0 and (b1 & 0x18) != 0x08 and (b1 & 0x06) != 0:
            return True
    return False


def collect_expected():
    """按数据库内容算出所有应有音频的 {路径: 文本}，同路径只保留一条。"""
    db = SessionLocal()
    try:
        rows = db.query(Word.word, Word.cn, Word.example_en).all()
    except Exception as exc:  # 首次部署尚未建表 / 数据库暂不可用
        print(f"[音频校验] 读取词库失败（{type(exc).__name__}），跳过本次校验")
        print("[音频校验] 服务首次启动会自动建表，之后重新部署即可补齐音频")
        return {}, {}, {}
    finally:
        db.close()

    words, cns, examples = {}, {}, {}
    for word, cn, example in rows:
        if word:
            words.setdefault(audio_path(word), word)
        if cn:
            cns.setdefault(example_audio_path(cn), cn)
        if example:
            examples.setdefault(example_audio_path(example), example)
    return words, cns, examples


def inspect(mapping):
    missing, corrupt = [], []
    for path in mapping:
        if not os.path.isfile(path):
            missing.append(path)
        elif not is_valid_mp3(path):
            corrupt.append(path)
    return missing, corrupt


def main():
    parser = argparse.ArgumentParser(description="校验并补齐 vocab-hub 音频缓存")
    parser.add_argument("--dry-run", action="store_true", help="只检查，不生成也不删除")
    parser.add_argument("--limit", type=int, default=0, help="本次最多生成多少个文件，0 表示不限制")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        help=f"TTS 并发数，默认 {DEFAULT_CONCURRENCY}",
    )
    args = parser.parse_args()

    if args.concurrency < 1:
        parser.error("--concurrency 必须大于 0")

    words, cns, examples = collect_expected()
    groups = [
        ("单词发音", words, "word"),
        ("中文释义", cns, "cn"),
        ("英文例句", examples, "example"),
    ]

    print(f"[音频校验] 音频目录：{config.AUDIO_DIR}")
    plan = []
    total_expected = 0
    total_bad = 0
    for label, mapping, kind in groups:
        missing, corrupt = inspect(mapping)
        total_expected += len(mapping)
        total_bad += len(missing) + len(corrupt)
        print(
            f"[音频校验] {label}：应有 {len(mapping)} 个，"
            f"缺失 {len(missing)}，损坏 {len(corrupt)}"
        )
        plan.append((label, mapping, kind, missing, corrupt))

    if total_bad == 0:
        print(f"[音频校验] 共 {total_expected} 个文件全部正常，无需生成")
        return 0

    if args.dry_run:
        print(f"[音频校验] dry-run：共需修复 {total_bad} 个，未做任何改动")
        return 0

    removed = 0
    for _, _, _, _, corrupt in plan:
        for path in corrupt:
            try:
                os.remove(path)
                removed += 1
            except OSError:
                pass
    if removed:
        print(f"[音频校验] 已删除 {removed} 个损坏文件，将由 TTS 重新生成")

    remaining_limit = args.limit if args.limit > 0 else None
    total_attempted = 0
    total_generated = 0
    started = time.time()

    for label, mapping, kind, missing, corrupt in plan:
        pending_paths = missing + corrupt
        if remaining_limit is not None:
            pending_paths = pending_paths[:remaining_limit]
        if not pending_paths:
            continue
        texts = [mapping[path] for path in pending_paths]
        if remaining_limit is not None:
            remaining_limit -= len(texts)

        print(f"[音频校验] {label}：开始生成 {len(texts)} 个（并发 {args.concurrency}）...")
        if kind == "word":
            result = generate_missing_audio(texts, concurrency=args.concurrency)
        elif kind == "cn":
            result = generate_missing_example_audio(
                texts, voice=config.TTS_VOICE_ZH, concurrency=args.concurrency
            )
        else:
            result = generate_missing_example_audio(texts, concurrency=args.concurrency)

        generated = result.get("generated", 0)
        total_attempted += len(texts)
        total_generated += generated
        print(f"[音频校验] {label}：成功 {generated}，失败 {len(texts) - generated}")

        if remaining_limit == 0:
            break

    elapsed = time.time() - started
    summary = (
        f"[音频校验] 完成：生成 {total_generated}/{total_attempted} 个，"
        f"用时 {elapsed:.1f} 秒"
    )
    if total_generated < total_bad:
        summary += f"，仍有 {total_bad - total_generated} 个待补齐（下次部署会重试）"
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
