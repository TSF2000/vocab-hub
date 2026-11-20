# -*- coding: utf-8 -*-
"""Look up a word in the dictionary and return all auto-fillable fields.

Sources:
- Youdao's public ``jsonapi`` endpoint: ipa (usphone), pos + cn (tr array),
  and word forms (wfs) which can be used as "同族词".
- Local LM Studio model: roots (词根词缀) and kin (同族词) when the user
  picks the local provider.
"""
import json
import re
import urllib.parse
import urllib.request

from .. import config
from . import llm_settings

YOUDao_URL = "https://dict.youdao.com/jsonapi"
TIMEOUT = 10

# POS prefixes that Youdao prepends to translations, e.g. "n. 肠" or "【名】 肠".
_POS_PREFIX_RE = re.compile(
    r"^\s*("
    r"(?:n|v|vt|vi|adj|adv|prep|pron|conj|interj|art|num|aux|modal|abbr|det)\.\s*"
    r"|【[^】]+】\s*"
    r")"
)


def _request_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 vocab-hub/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001 - network / 404 / bad JSON all mean "no data"
        return None


def _clean_ipa(raw: str) -> str:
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


def fetch_dictionary(word: str) -> dict:
    """Return ipa / pos / cn / kin from Youdao.

    Returns a dict with keys: ipa, pos (list), cn, kin. Missing values are
    empty string / empty list.
    """
    word = (word or "").strip()
    if not word:
        return {"ipa": "", "pos": [], "cn": "", "kin": ""}
    data = _request_json(f"{YOUDao_URL}?{urllib.parse.urlencode({'q': word})}")
    if not isinstance(data, dict):
        return {"ipa": "", "pos": [], "cn": "", "kin": ""}

    groups = [
        (data.get("ec") or {}).get("word"),
        (data.get("simple") or {}).get("word"),
    ]
    ipa = ""
    pos_list: list[str] = []
    cn_parts: list[str] = []
    kin_parts: list[str] = []
    for group in groups:
        for item in group or []:
            if not isinstance(item, dict):
                continue
            if not ipa:
                candidate = _clean_ipa(item.get("usphone") or "")
                if candidate and not candidate.startswith(("/ðə ", "/ði ")):
                    ipa = candidate
            for trs in item.get("trs") or []:
                # trs: [{"tr": [{"l": {"i": ["n. 肠；内部的"]}}]}]
                for tr in (trs or {}).get("tr") or []:
                    i_list = ((tr or {}).get("l") or {}).get("i")
                    if not isinstance(i_list, list):
                        continue
                    for raw in i_list:
                        text = (raw or "").strip()
                        if not text:
                            continue
                        m = _POS_PREFIX_RE.match(text)
                        if m:
                            pos = m.group(1).strip()
                            if pos and pos not in pos_list:
                                pos_list.append(pos)
                            meaning = text[m.end():].strip()
                        else:
                            meaning = text
                        if meaning and meaning not in cn_parts:
                            cn_parts.append(meaning)
            for wf in item.get("wfs") or []:
                # wfs: [{"wf": {"name": "复数", "value": "intestines"}}]
                inner = (wf or {}).get("wf") or {}
                name = (inner.get("name") or "").strip()
                value = (inner.get("value") or "").strip()
                if value and value.lower() != word.lower() and value not in kin_parts:
                    kin_parts.append(value)
            if ipa and (pos_list or cn_parts):
                break
        if ipa and (pos_list or cn_parts):
            break

    return {
        "ipa": ipa,
        "pos": pos_list,
        "cn": "；".join(cn_parts),
        "kin": ", ".join(kin_parts),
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
    except Exception:  # noqa: BLE001 - server not running
        return []
    models = data.get("data") if isinstance(data, dict) else None
    return [
        m.get("id")
        for m in (models or [])
        if isinstance(m, dict)
        and m.get("id")
        and "embed" not in m["id"].lower()
    ]


_MODEL_CACHE: dict[str, str] = {}


def _lmstudio_model_name(base: str | None = None) -> str:
    base = base or llm_settings.base_url()
    configured = llm_settings.model()
    if configured:
        return configured
    if _MODEL_CACHE.get(base):
        return _MODEL_CACHE[base]
    ids = _lmstudio_models(base)
    if ids:
        _MODEL_CACHE[base] = ids[0]
    return ids[0] if ids else ""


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
    except Exception:  # noqa: BLE001 - malformed JSON
        return {}
    return obj if isinstance(obj, dict) else {}


def fetch_roots_kin_local(word: str) -> dict:
    """Generate roots (词根词缀) and kin (同族词) via the local LM Studio model.

    Returns {"roots": "", "kin": ""} on any failure.
    """
    base = llm_settings.base_url()
    model = _lmstudio_model_name(base)
    if not model:
        return {"roots": "", "kin": ""}
    prompt = (
        f'Word: "{word}"\n'
        "Analyse this English word:\n"
        "1. roots: its word roots and affixes, e.g. 'intestin-（肠）+ -al'\n"
        "2. kin: 2-3 related words in the same word family, comma-separated, "
        "e.g. 'intestinal, intestines'\n"
        'Reply with JSON only: {"roots": "...", "kin": "..."}'
    )
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are an etymology dictionary. Reply with JSON only.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.5,
        "max_tokens": 400,
        "stream": False,
    }
    try:
        data = _http_json(
            f"{base}/chat/completions",
            payload,
            timeout=config.LOCAL_LLM_TIMEOUT,
        )
    except Exception:  # noqa: BLE001 - server down / timeout
        return {"roots": "", "kin": ""}
    choices = (data or {}).get("choices") or []
    content = ((choices[0] or {}).get("message") or {}).get("content") if choices else ""
    obj = _extract_json(str(content or ""))
    return {
        "roots": str(obj.get("roots") or "").strip(),
        "kin": str(obj.get("kin") or "").strip(),
    }
