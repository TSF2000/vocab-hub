# -*- coding: utf-8 -*-
"""Fetch bilingual example sentences.

Primary source: Youdao's public dictionary JSON endpoint, which returns real
sentences paired with Chinese translations. Fallback: dictionaryapi.dev for the
English sentence, then MyMemory for its Chinese translation.
"""
import html
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .. import config
from . import llm_settings
from .model_errors import ModelError, from_exception

YOUDao_URL = "https://dict.youdao.com/jsonapi"
DICT_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
TRANSLATE_URL = "https://api.mymemory.translated.net/get"
TIMEOUT = 10
MAX_WORKERS = 4
MIN_WORDS = 5
TAG_RE = re.compile(r"<[^>]+>")
PROMPT_VERSION = "examples-v1"

_MODEL_CACHE: dict[str, str] = {}


def _request_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 vocab-hub/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001 - network / 404 / bad JSON all mean "no data"
        return None


def _word_pattern(word: str) -> str:
    """Match compound words with either a hyphen or a space (mass-communication)."""
    parts = [re.escape(p) for p in re.split(r"[\s\-]+", word.strip()) if p]
    if not parts:
        return r"(?!)"
    return r"\b" + r"[\s\-]?".join(parts) + r"\w*"


def _is_complete(sentence: str, word: str) -> bool:
    """Keep only real sentences: capitalized, punctuated, long enough, contains the word."""
    text = sentence.strip()
    if len(text.split()) < MIN_WORDS:
        return False
    if not re.search(r"[.!?][\"')\]]?$", text):
        return False
    if not re.match(r"^[\"'(]?[A-Z]", text):
        return False
    return re.search(_word_pattern(word), text, re.I) is not None


def _pick_example(candidates: list[str], word: str) -> str:
    good = [c for c in candidates if _is_complete(c, word)]
    if not good:
        return ""
    exact = re.compile(r"\b" + re.escape(word.strip()) + r"\b", re.I)
    for sentence in good:
        if exact.search(sentence):
            return sentence
    return good[0]


def _youdao_pair(word: str) -> dict:
    """Bilingual sentence pairs from Youdao, complete sentences only."""
    data = _request_json(f"{YOUDao_URL}?{urllib.parse.urlencode({'q': word})}")
    if not isinstance(data, dict):
        return {}
    pairs = (data.get("blng_sents_part") or {}).get("sentence-pair") or []
    for pair in pairs:
        en = html.unescape(TAG_RE.sub("", pair.get("sentence") or pair.get("sentence-eng") or "")).strip()
        zh = html.unescape(pair.get("sentence-translation") or "").strip()
        if en and zh and _is_complete(en, word):
            return {"en": en, "zh": zh}
    return {}


def _dictionary_example(word: str) -> str:
    data = _request_json(DICT_URL.format(word=urllib.parse.quote(word)))
    if not isinstance(data, list):
        return ""
    candidates = [
        (definition.get("example") or "").strip()
        for entry in data
        for meaning in entry.get("meanings", [])
        for definition in meaning.get("definitions", [])
        if (definition.get("example") or "").strip()
    ]
    return _pick_example(candidates, word)


def translate_zh(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    params = urllib.parse.urlencode({"q": text[:450], "langpair": "en|zh-CN"})
    data = _request_json(f"{TRANSLATE_URL}?{params}")
    if not isinstance(data, dict):
        return ""
    if data.get("responseStatus") not in (200, "200"):
        return ""
    translated = (data.get("responseData") or {}).get("translatedText") or ""
    return html.unescape(translated).strip()


def fetch_one(word: str, provider: str = "api") -> dict:
    word = (word or "").strip()
    if not word:
        return {"en": "", "zh": ""}
    if provider == "local":
        return _lmstudio_pair(word)
    pair = _youdao_pair(word)
    if pair:
        return pair
    example = _dictionary_example(word)
    if not example:
        return {"en": "", "zh": ""}
    return {"en": example, "zh": translate_zh(example)}


def fetch_examples(words: list[str], provider: str = "api") -> dict[str, dict]:
    """Map original word -> {"en": sentence, "zh": translation}."""
    unique = list(dict.fromkeys(w for w in words if w and w.strip()))
    if not unique:
        return {}
    workers = config.LOCAL_LLM_MAX_WORKERS if provider == "local" else MAX_WORKERS
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda w: fetch_one(w, provider), unique))
    return {
        word: result
        for word, result in zip(unique, results)
        if result.get("en")
    }


# ---------------- local model (LM Studio, OpenAI-compatible) ----------------


def _http_json(url: str, payload=None, timeout: int = 10):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if payload is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def _lmstudio_models(base: str | None = None) -> list[str]:
    base = base or llm_settings.base_url()
    try:
        data = _http_json(f"{base}/models", timeout=3)
    except Exception:  # noqa: BLE001 - server not running / bad response
        return []
    models = data.get("data") if isinstance(data, dict) else None
    ids = [
        m.get("id")
        for m in (models or [])
        if isinstance(m, dict)
        and m.get("id")
        and "embed" not in m["id"].lower()
    ]
    if ids:
        _MODEL_CACHE[base] = ids[0]
    return ids


def _lmstudio_model_name(base: str | None = None) -> str:
    base = base or llm_settings.base_url()
    configured = llm_settings.model()
    if configured:
        return configured
    if _MODEL_CACHE.get(base):
        return _MODEL_CACHE[base]
    ids = _lmstudio_models(base)
    return ids[0] if ids else ""


def local_model_status() -> dict:
    snap = llm_settings.snapshot()
    base = snap["base_url"]
    ids = _lmstudio_models(base)
    return {
        "available": bool(ids),
        "configured": llm_settings.is_configured(),
        "model": snap["model"] or (ids[0] if ids else ""),
        "base_url": base,
        "source": snap["source"],
        "updated_at": snap["updated_at"],
    }


def _extract_json(text: str) -> dict:
    if not text:
        return {}
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", text.strip())
    cleaned = re.sub(r"```$", "", cleaned).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        obj = json.loads(cleaned[start : end + 1])
    except Exception:  # noqa: BLE001 - model may return malformed JSON
        return {}
    return obj if isinstance(obj, dict) else {}


def _lmstudio_pair(word: str, attempt: int = 0) -> dict:
    base = llm_settings.base_url()
    model = _lmstudio_model_name(base)
    if not model:
        return {}
    strict = (
        " Start with a capital letter, end with a period, keep the sentence "
        "short (8-15 words), and make sure the JSON is complete."
        if attempt
        else ""
    )
    prompt = (
        f'Word: "{word}"\n'
        "Write one natural English example sentence that uses this word "
        "(or its inflected form). Then translate it into Simplified Chinese."
        f"{strict}\n"
        'Reply with JSON only: {"en": "...", "zh": "..."}'
    )
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are a bilingual learner dictionary. Reply with JSON only.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.6,
        "max_tokens": 800 if attempt == 0 else 1200,
        "stream": False,
    }
    try:
        data = _http_json(
            f"{base}/chat/completions",
            payload,
            timeout=config.LOCAL_LLM_TIMEOUT,
        )
    except Exception:  # noqa: BLE001 - server down, timeout, model unloaded
        return {}
    choices = (data or {}).get("choices") or []
    content = ((choices[0] or {}).get("message") or {}).get("content") if choices else ""
    obj = _extract_json(str(content or ""))
    en = str(obj.get("en") or "").strip()
    zh = str(obj.get("zh") or "").strip()
    if en and zh and _is_complete(en, word):
        return {"en": en, "zh": zh}
    if attempt == 0:
        return _lmstudio_pair(word, 1)
    return {}


def _lmstudio_pair_once(word: str, timeout: int | None = None) -> dict:
    """One local-model attempt; failures raise ``ModelError``.

    The async worker owns retries, so this function never retries internally.
    """
    base = llm_settings.base_url()
    if not base:
        raise ModelError("model_unconfigured")
    model = _lmstudio_model_name(base)
    if not model:
        raise ModelError("model_unavailable")
    prompt = (
        f'Word: "{word}"\n'
        "Write one natural English example sentence that uses this word "
        "(or its inflected form). Then translate it into Simplified Chinese.\n"
        'Reply with JSON only: {"en": "...", "zh": "..."}'
    )
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are a bilingual learner dictionary. Reply with JSON only.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.6,
        "max_tokens": 800,
        "stream": False,
    }
    try:
        data = _http_json(
            f"{base}/chat/completions",
            payload,
            timeout=timeout or config.LOCAL_LLM_TIMEOUT,
        )
    except ModelError:
        raise
    except Exception as exc:  # noqa: BLE001 - map to a stable code
        raise from_exception(exc) from exc

    choices = (data or {}).get("choices") or []
    content = ((choices[0] or {}).get("message") or {}).get("content") if choices else ""
    obj = _extract_json(str(content or ""))
    if not obj:
        raise ModelError("invalid_json")
    en = str(obj.get("en") or "").strip()
    zh = str(obj.get("zh") or "").strip()
    if not en or not zh:
        raise ModelError("empty_result")
    if not _is_complete(en, word):
        raise ModelError("invalid_schema")
    return {"en": en, "zh": zh}


def fetch_example_local_once(word: str, timeout: int | None = None) -> dict:
    """Public single-attempt entry used by the generation handlers."""
    return _lmstudio_pair_once(word, timeout=timeout)
