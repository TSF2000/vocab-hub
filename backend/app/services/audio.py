# -*- coding: utf-8 -*-
"""Audio service: edge-tts generation + validation + file serving."""
import asyncio
import hashlib
import logging
import os
import re
import threading
import uuid

from .. import config

logger = logging.getLogger("vocab.audio")

os.makedirs(config.AUDIO_DIR, exist_ok=True)

_run_lock = threading.Lock()
_example_run_lock = threading.Lock()

# 同一路径的 single-flight：接口、启动预热、PDF 导入共用
_inflight: dict[str, threading.Event] = {}
_inflight_guard = threading.Lock()

MIN_AUDIO_BYTES = 1024
RETRY_ATTEMPTS = 3
RETRY_DELAYS = (0.6, 1.5)

# MPEG Layer III 码率表（kbps）与采样率表
_BITRATES_V1 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_BITRATES_V2 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
_SAMPLE_RATES = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def slug(word: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "_", word.lower()).strip("_") or "word"


def audio_path(word: str) -> str:
    return os.path.join(config.AUDIO_DIR, f"{slug(word)}.mp3")


def is_valid_mp3(path: str) -> bool:
    """逐帧解析到文件末尾，能识别 0 字节、截断和交叉写入的坏文件。"""
    try:
        if os.path.getsize(path) < MIN_AUDIO_BYTES:
            return False
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return False

    size = len(data)
    pos = 0
    if size >= 10 and data[:3] == b"ID3":
        tag_size = (
            ((data[6] & 0x7F) << 21)
            | ((data[7] & 0x7F) << 14)
            | ((data[8] & 0x7F) << 7)
            | (data[9] & 0x7F)
        )
        pos = 10 + tag_size
        if data[5] & 0x10:  # ID3v2 footer
            pos += 10
    end = size
    if end >= 128 and data[end - 128 : end - 125] == b"TAG":  # ID3v1
        end -= 128

    frames = 0
    while pos + 4 <= end:
        b0, b1, b2 = data[pos], data[pos + 1], data[pos + 2]
        if b0 != 0xFF or (b1 & 0xE0) != 0xE0:
            return False
        version = (b1 >> 3) & 0x03  # 3=MPEG1, 2=MPEG2, 0=MPEG2.5, 1=保留
        layer = (b1 >> 1) & 0x03  # 1=Layer III
        if version == 1 or layer != 1:
            return False
        bitrate_idx = (b2 >> 4) & 0x0F
        sr_idx = (b2 >> 2) & 0x03
        if bitrate_idx in (0, 15) or sr_idx == 3:
            return False
        if version == 3:
            bitrate = _BITRATES_V1[bitrate_idx] * 1000
            length = 144 * bitrate // _SAMPLE_RATES[3][sr_idx] + ((b2 >> 1) & 1)
        else:
            bitrate = _BITRATES_V2[bitrate_idx] * 1000
            length = 72 * bitrate // _SAMPLE_RATES[version][sr_idx] + ((b2 >> 1) & 1)
        if length <= 4 or pos + length > end:
            return False
        frames += 1
        pos += length

    return frames > 0 and pos == end


def has_audio(word: str) -> bool:
    return is_valid_mp3(audio_path(word))


def audio_index() -> dict[str, int]:
    """一次目录扫描得到 ``slug -> size``，供批量筛选与统计使用。"""
    try:
        names = os.listdir(config.AUDIO_DIR)
    except OSError:
        return {}
    index: dict[str, int] = {}
    for name in names:
        if not name.lower().endswith(".mp3"):
            continue
        path = os.path.join(config.AUDIO_DIR, name)
        try:
            index[os.path.splitext(name)[0]] = os.path.getsize(path)
        except OSError:
            continue
    return index


def has_audio_fast(word: str, index: dict[str, int] | None = None) -> bool:
    """快速判断缓存是否存在且大小达标；完整校验留给实际生成时。"""
    if index is not None:
        return index.get(slug(word), 0) >= MIN_AUDIO_BYTES
    try:
        return os.path.getsize(audio_path(word)) >= MIN_AUDIO_BYTES
    except OSError:
        return False


def _drop_invalid(path: str) -> None:
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass


async def _synthesize(text: str, path: str, voice: str, label: str) -> bool:
    """写临时文件 -> 校验 -> 原子替换；失败重试并记录原始异常。"""
    import edge_tts

    voice = voice or config.TTS_VOICE
    last_error = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        tmp = f"{path}.{uuid.uuid4().hex}.tmp"
        try:
            await edge_tts.Communicate(text, voice).save(tmp)
            if not is_valid_mp3(tmp):
                raise ValueError("生成的音频未通过完整性校验")
            os.replace(tmp, path)
            return True
        except Exception as exc:  # noqa: BLE001 - 网络/服务端异常统一重试
            last_error = exc
            logger.warning(
                "[audio] %s 合成失败 text=%r attempt=%d/%d error=%s: %s",
                label,
                text[:80],
                attempt,
                RETRY_ATTEMPTS,
                type(exc).__name__,
                exc,
            )
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        if attempt < RETRY_ATTEMPTS:
            await asyncio.sleep(RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)])

    logger.error(
        "[audio] %s 合成放弃 text=%r error=%s: %s",
        label,
        text[:80],
        type(last_error).__name__,
        last_error,
    )
    return False


async def generate_audio(word: str, voice: str = None) -> bool:
    """Generate audio for a word if missing/invalid. Returns True on success."""
    word = (word or "").strip()
    if not word:
        return False
    path = audio_path(word)

    # single-flight：同一路径只允许一个写入者，其余等待并复用结果
    while True:
        if is_valid_mp3(path):
            return True
        with _inflight_guard:
            event = _inflight.get(path)
            owner = event is None
            if owner:
                event = threading.Event()
                _inflight[path] = event
        if owner:
            break
        await asyncio.to_thread(event.wait)

    try:
        if is_valid_mp3(path):
            return True
        _drop_invalid(path)
        return await _synthesize(word, path, voice, "word")
    finally:
        with _inflight_guard:
            _inflight.pop(path, None)
        event.set()


async def generate_audio_batch(words: list[str], voice: str = None, concurrency: int = None) -> dict:
    """Generate audio for multiple words with concurrency control.
    Returns {word: success_bool}.
    """
    sem = asyncio.Semaphore(concurrency or config.TTS_CONCURRENCY)

    async def _gen(w):
        async with sem:
            ok = await generate_audio(w, voice)
        return w, ok

    results = await asyncio.gather(*(_gen(w) for w in words))
    return dict(results)


def example_audio_path(text: str) -> str:
    """Cache path for a sentence; keyed by its content hash."""
    digest = hashlib.md5(text.strip().encode("utf-8")).hexdigest()[:16]
    folder = os.path.join(config.AUDIO_DIR, "examples")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{digest}.mp3")


async def generate_example_audio(text: str, voice: str = None) -> bool:
    """Generate audio for a sentence if not cached. Returns True on success."""
    text = (text or "").strip()
    if not text:
        return False
    path = example_audio_path(text)
    if is_valid_mp3(path):
        return True
    _drop_invalid(path)
    return await _synthesize(text, path, voice, "example")


async def generate_example_audio_batch(texts: list[str], voice: str = None, concurrency: int = None) -> dict:
    """Generate audio for multiple sentences with concurrency control.
    Returns {text: success_bool}.
    """
    sem = asyncio.Semaphore(concurrency or config.TTS_CONCURRENCY)

    async def _gen(t):
        async with sem:
            ok = await generate_example_audio(t, voice)
        return t, ok

    results = await asyncio.gather(*(_gen(t) for t in texts))
    return dict(results)


def generate_missing_example_audio(texts: list[str], voice: str = None, concurrency: int = None) -> dict:
    """Generate mp3 files for sentences not cached yet (blocking, best effort)."""
    unique = [t.strip() for t in dict.fromkeys(texts) if t and t.strip()]
    missing = [t for t in unique if not is_valid_mp3(example_audio_path(t))]
    if not missing:
        return {"total": 0, "generated": 0}
    if not _example_run_lock.acquire(blocking=False):
        return {"total": len(missing), "generated": 0, "skipped": True}
    try:
        try:
            results = asyncio.run(generate_example_audio_batch(missing, voice, concurrency))
        except Exception:  # noqa: BLE001 - offline / TTS failure
            results = {}
    finally:
        _example_run_lock.release()
    generated = sum(1 for ok in results.values() if ok)
    print(f"[audio] generated {generated}/{len(missing)} missing sentence files")
    return {"total": len(missing), "generated": generated}


def generate_missing_audio(words: list[str], concurrency: int = None) -> dict:
    """Generate mp3 files for words that have none yet (blocking, best effort)."""
    missing = [w for w in dict.fromkeys(words) if w and not has_audio(w)]
    if not missing:
        return {"total": 0, "generated": 0}
    if not _run_lock.acquire(blocking=False):
        return {"total": len(missing), "generated": 0, "skipped": True}
    try:
        results = asyncio.run(generate_audio_batch(missing, concurrency=concurrency))
    except Exception:  # noqa: BLE001 - offline / TTS failure
        results = {}
    finally:
        _run_lock.release()
    generated = sum(1 for ok in results.values() if ok)
    print(f"[audio] generated {generated}/{len(missing)} missing files")
    return {"total": len(missing), "generated": generated}


def ensure_word_audio(word: str, voice: str = None) -> bool:
    """同步校验并补齐单词音频；坏文件先删除再重新生成。"""
    if is_valid_mp3(audio_path(word)):
        return True
    return asyncio.run(generate_audio(word, voice))


def ensure_example_audio(text: str, voice: str = None) -> bool:
    """同步校验并补齐例句/中文释义音频；坏文件先删除再重新生成。"""
    text = (text or "").strip()
    if not text:
        return False
    if is_valid_mp3(example_audio_path(text)):
        return True
    return asyncio.run(generate_example_audio(text, voice))
