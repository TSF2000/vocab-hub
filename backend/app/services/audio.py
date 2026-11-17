# -*- coding: utf-8 -*-
"""Audio service: edge-tts generation + file serving."""
import os
import re
import asyncio
import hashlib
import threading

from .. import config

os.makedirs(config.AUDIO_DIR, exist_ok=True)

_run_lock = threading.Lock()
_example_run_lock = threading.Lock()


def slug(word: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "_", word.lower()).strip("_") or "word"


def audio_path(word: str) -> str:
    return os.path.join(config.AUDIO_DIR, f"{slug(word)}.mp3")


def has_audio(word: str) -> bool:
    return os.path.isfile(audio_path(word))


async def generate_audio(word: str, voice: str = None) -> bool:
    """Generate audio for a word if not exists. Returns True on success."""
    import edge_tts

    path = audio_path(word)
    if os.path.isfile(path):
        return True

    voice = voice or config.TTS_VOICE
    try:
        communicate = edge_tts.Communicate(word, voice)
        await communicate.save(path)
        return os.path.isfile(path)
    except Exception:
        return False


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
    import edge_tts

    text = (text or "").strip()
    if not text:
        return False
    path = example_audio_path(text)
    if os.path.isfile(path):
        return True

    voice = voice or config.TTS_VOICE
    tmp = f"{path}.{threading.get_ident()}.tmp"
    try:
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(tmp)
        os.replace(tmp, path)
        return os.path.isfile(path)
    except Exception:
        return False
    finally:
        if os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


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
    missing = [t for t in unique if not os.path.isfile(example_audio_path(t))]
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
