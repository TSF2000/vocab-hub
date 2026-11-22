# -*- coding: utf-8 -*-
"""Standalone generation worker entry point.

V1 keeps the Web process inline by default. This entry exists so the same
queue can later run in a separate process without code changes:

    python -m app.worker
    python -m app.worker --types roots,examples
"""
import argparse
import sys
import threading

from .services.generation_queue import TYPE_INFO
from .services.generation_worker import GenerationExecutor


def main() -> int:
    parser = argparse.ArgumentParser(description="vocab-hub 异步生成 worker")
    parser.add_argument(
        "--types",
        default=",".join(TYPE_INFO),
        help="要处理的类型，逗号分隔（roots,examples）",
    )
    args = parser.parse_args()
    types = [item.strip() for item in args.types.split(",") if item.strip() in TYPE_INFO]
    if not types:
        print("[generation] 没有可处理的类型")
        return 2

    executor = GenerationExecutor(types=types)
    executor.start()
    stop = threading.Event()
    try:
        stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        executor.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
