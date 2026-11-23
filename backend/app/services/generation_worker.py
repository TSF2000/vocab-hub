# -*- coding: utf-8 -*-
"""In-process generation executor.

One thread per execution slot claims tasks from the database. The unique
``execution_slot`` index is the real guarantee that only one task of each type
runs, so this same class can also be started from ``app.worker`` later without
changing queue semantics.
"""
import json
import os
import socket
import threading
import uuid

from .. import config
from ..database import SessionLocal
from ..models import Word
from . import generation_handlers, generation_queue


def _load_word_row(snapshot: dict) -> dict:
    word_id = snapshot.get("subject_id")
    if word_id:
        db = SessionLocal()
        try:
            word = db.get(Word, word_id)
            if not word or word.deleted_at:
                return {}
            return {
                "id": word.id,
                "word": word.word or "",
                "roots": word.roots or "",
                "kin": word.kin or "",
                "example_hw": word.example_hw or "",
            }
        finally:
            db.close()
    try:
        payload = json.loads(snapshot.get("input_json") or "{}")
    except (TypeError, ValueError):
        payload = {}
    return {
        "word": (payload.get("word") or "").strip(),
        "roots": "",
        "kin": "",
        "example_hw": "",
    }


class GenerationExecutor:
    def __init__(self, worker_id: str | None = None, types: list[str] | None = None):
        self.worker_id = worker_id or (
            f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        )
        self.types = types or list(generation_queue.TYPE_INFO)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._active: dict[int, str] = {}
        self._active_lock = threading.Lock()
        self._last_parent: dict[str, int] = {}

    def is_running(self) -> bool:
        return bool(self._threads) and any(t.is_alive() for t in self._threads)

    def start(self) -> None:
        if self.is_running():
            return
        db = SessionLocal()
        try:
            generation_queue.reclaim(db)
        except Exception as exc:  # noqa: BLE001 - startup reclaim is best effort
            print(f"[generation] 启动回收失败：{exc}")
        finally:
            db.close()

        for task_type in self.types:
            for _ in range(generation_queue.type_concurrency(task_type)):
                thread = threading.Thread(
                    target=self._work_loop,
                    args=(task_type,),
                    name=f"generation-{task_type}",
                    daemon=True,
                )
                thread.start()
                self._threads.append(thread)

        self._start_warmup()

        for target in (self._heartbeat_loop, self._reclaim_loop):
            thread = threading.Thread(target=target, name=target.__name__, daemon=True)
            thread.start()
            self._threads.append(thread)
        print(f"[generation] 执行器已启动：{self.worker_id}")

    def _start_warmup(self) -> None:
        """Load the local model in the background; failures are harmless."""

        def run() -> None:
            try:
                from .roots import warmup_model

                warmup_model()
            except Exception as exc:  # noqa: BLE001 - warmup must never break startup
                print(f"[generation] 模型预热失败（不影响生成）：{exc}")

        threading.Thread(target=run, name="generation-warmup", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=5)
        self._threads = []
        print("[generation] 执行器已停止")

    # ------------------------------------------------------------ internals

    def _work_loop(self, task_type: str) -> None:
        error_streak = 0
        while not self._stop.is_set():
            snapshot = None
            claim_error = None
            db = SessionLocal()
            try:
                snapshot = generation_queue.claim_one(
                    db, task_type, self.worker_id, self._last_parent.get(task_type)
                )
            except Exception as exc:  # noqa: BLE001 - a bad loop must not kill the thread
                claim_error = exc
            finally:
                db.close()

            if claim_error is not None:
                error_streak += 1
                # Log the first failure and then once every 20 attempts (~10 min at
                # the capped backoff) instead of flooding the log every 0.5 s.
                if error_streak == 1 or error_streak % 20 == 0:
                    print(
                        f"[generation] 领取 {task_type} 任务失败"
                        f"（第 {error_streak} 次）：{claim_error}"
                    )
                self._stop.wait(min(30.0, 0.5 * (2 ** min(error_streak, 6))))
                continue
            error_streak = 0

            if not snapshot:
                self._stop.wait(0.5)
                continue

            task_id = snapshot["id"]
            with self._active_lock:
                self._active[task_id] = snapshot.get("lease_until") or ""
            try:
                word_row = _load_word_row(snapshot)
                outcome = generation_handlers.run_task(snapshot, word_row)
                self._apply(snapshot, outcome)
            except Exception as exc:  # noqa: BLE001 - never leave a slot occupied
                print(f"[generation] 任务 {task_id} 执行异常：{exc}")
                db = SessionLocal()
                try:
                    generation_queue.fail_or_retry(
                        db, task_id, self.worker_id, "unreachable", "生成异常，可重试", True
                    )
                finally:
                    db.close()
            finally:
                with self._active_lock:
                    self._active.pop(task_id, None)
            if snapshot.get("parent_id"):
                self._last_parent[task_type] = snapshot["parent_id"]

    def _apply(self, snapshot: dict, outcome: dict) -> None:
        task_id = snapshot["id"]
        parent_id = snapshot.get("parent_id")
        db = SessionLocal()
        try:
            if outcome["status"] == generation_queue.FAILED:
                generation_queue.fail_or_retry(
                    db,
                    task_id,
                    self.worker_id,
                    outcome.get("error_code") or "empty_result",
                    outcome.get("error_message") or "生成失败，可重试",
                    bool(outcome.get("retryable")),
                )
            else:
                generation_queue.finish(
                    db,
                    task_id,
                    self.worker_id,
                    status=outcome["status"],
                    result=outcome.get("result"),
                    error_code=outcome.get("error_code") or "",
                    error_message=outcome.get("error_message") or "",
                    projection=outcome.get("projection"),
                )
        finally:
            db.close()

    def _heartbeat_loop(self) -> None:
        interval = max(5, config.GENERATION_HEARTBEAT)
        while not self._stop.wait(interval):
            with self._active_lock:
                active = list(self._active.items())
            if not active:
                continue
            db = SessionLocal()
            try:
                for task_id, lease in active:
                    if lease:
                        generation_queue.heartbeat(db, task_id, self.worker_id, lease)
            except Exception as exc:  # noqa: BLE001
                print(f"[generation] 心跳失败：{exc}")
            finally:
                db.close()

    def _reclaim_loop(self) -> None:
        interval = max(5, config.GENERATION_RECLAIM_INTERVAL)
        while not self._stop.wait(interval):
            db = SessionLocal()
            try:
                generation_queue.reclaim(db)
            except Exception as exc:  # noqa: BLE001
                print(f"[generation] 回收失败：{exc}")
            finally:
                db.close()


_executor: GenerationExecutor | None = None
_executor_lock = threading.Lock()


def start_inline() -> GenerationExecutor | None:
    global _executor
    if config.GENERATION_EXECUTOR != "inline":
        return None
    with _executor_lock:
        if _executor is None or not _executor.is_running():
            _executor = GenerationExecutor()
            _executor.start()
        return _executor


def stop_inline() -> None:
    global _executor
    with _executor_lock:
        if _executor is not None:
            _executor.stop()
            _executor = None
