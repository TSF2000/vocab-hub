# -*- coding: utf-8 -*-
"""Fetch US phonetic transcriptions (IPA) for words.

Primary source: Youdao's public dictionary JSON endpoint, which exposes the
American transcription as ``usphone``. Fallback: dictionaryapi.dev, preferring
the phonetics entry that ships an American audio sample.
"""
import json
import re
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .. import config
from ..models import Word

YOUDao_URL = "https://dict.youdao.com/jsonapi"
DICT_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
TIMEOUT = 10
MAX_WORKERS = 4

_run_lock = threading.Lock()


def _request_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 vocab-hub/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001 - network / 404 / bad JSON all mean "no data"
        return None


def _clean(raw: str) -> str:
    """Normalise a transcription to the ``/.../`` form used across the app."""
    text = (raw or "").strip()
    if not text:
        return ""
    text = text.strip("/[]")
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace(":", "ː")
    if not text or not re.search(r"[a-zæɑɒɔəɜɛɪʊʌθðʃʒŋɡɹɾˈˌː]", text, re.I):
        return ""
    return f"/{text}/"


def _youdao_ipa(word: str) -> str:
    data = _request_json(f"{YOUDao_URL}?{urllib.parse.urlencode({'q': word})}")
    if not isinstance(data, dict):
        return ""
    groups = [
        (data.get("ec") or {}).get("word"),
        (data.get("simple") or {}).get("word"),
    ]
    for group in groups:
        for item in group or []:
            if not isinstance(item, dict):
                continue
            ipa = _clean(item.get("usphone") or "")
            # Youdao sometimes stores the article "the" in the transcription
            # (e.g. "avant-garde" -> "ði ˌævɑ̃ː ˈɡɑːrd"); ignore such entries.
            if ipa and not ipa.startswith(("/ðə ", "/ði ")):
                return ipa
    return ""


def _dictionary_ipa(word: str) -> str:
    data = _request_json(DICT_URL.format(word=urllib.parse.quote(word)))
    if not isinstance(data, list):
        return ""
    fallback = ""
    for entry in data:
        if not isinstance(entry, dict):
            continue
        for item in entry.get("phonetics") or []:
            text = _clean((item or {}).get("text") or "")
            if not text:
                continue
            audio = ((item or {}).get("audio") or "").lower()
            if "-us." in audio or "_us." in audio:
                return text
            fallback = fallback or text
        fallback = fallback or _clean(entry.get("phonetic") or "")
    return fallback


def fetch_ipa(word: str) -> str:
    """Return the American IPA for a word, or "" when no source knows it."""
    raw = (word or "").strip()
    if not raw:
        return ""
    candidates = [raw]
    if " " in raw:
        candidates.append(raw.replace(" ", "-"))
    squashed = raw.replace("-", "").replace(" ", "")
    if squashed != raw:
        candidates.append(squashed)  # race-course -> racecourse
    if " " in raw:
        candidates.append(raw.split(" ")[0])
    for candidate in candidates:
        ipa = _youdao_ipa(candidate) or _dictionary_ipa(candidate)
        if ipa:
            return ipa
    return ""


def _ipa_for(word: str) -> str:
    """本地词典（ECDICT → CMUdict）优先，缺失时才走在线音源。"""
    try:
        from .dict_local import lookup_ipa

        local = lookup_ipa(word)
    except Exception:  # noqa: BLE001 - 词典缺失/损坏时不影响在线补全
        local = ""
    return local or fetch_ipa(word)


def backfill_missing_ipa(db, words: list[str] | None = None) -> dict:
    """Fill empty ``ipa`` columns. Existing values (manual edits) are kept."""
    query = db.query(Word).filter((Word.ipa.is_(None)) | (Word.ipa == ""))
    if words:
        names = list(dict.fromkeys(w for w in words if w and w.strip()))
        if not names:
            return {"checked": 0, "filled": 0, "missing": 0}
        query = query.filter(Word.word.in_(names))
    rows = query.all()
    if not rows:
        return {"checked": 0, "filled": 0, "missing": 0}
    if not _run_lock.acquire(blocking=False):
        return {"checked": len(rows), "filled": 0, "missing": len(rows), "skipped": True}
    try:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            results = list(pool.map(_ipa_for, [row.word for row in rows]))
        filled = 0
        for row, ipa in zip(rows, results):
            if ipa and not row.ipa:
                row.ipa = ipa
                filled += 1
        db.commit()
    finally:
        _run_lock.release()
    missing = len(rows) - filled
    print(f"[ipa] filled {filled}/{len(rows)} missing transcriptions")
    return {"checked": len(rows), "filled": filled, "missing": missing}


def backfill_words_ipa(words: list[str]) -> dict:
    """Thread entry point: open a session, fill the given words, close."""
    from ..database import SessionLocal

    db = SessionLocal()
    try:
        return backfill_missing_ipa(db, words)
    except Exception:  # noqa: BLE001 - background best effort
        return {"checked": 0, "filled": 0, "missing": 0}
    finally:
        db.close()
