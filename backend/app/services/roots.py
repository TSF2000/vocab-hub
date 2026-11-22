# -*- coding: utf-8 -*-
"""Word root / affix analysis.

Built-in dictionary first, local LM Studio model as the fallback. The output
shape is shared by the preview API, batch filling and the stored
``words.roots_data`` JSON column.
"""
import re

from .. import config
from . import llm_settings, root_dict
from .dictionary import _extract_json, _http_json, _lmstudio_model_name
from .model_errors import ModelError, from_exception

TYPE_LABELS = {"prefix": "前缀", "root": "词根", "suffix": "后缀"}
_TYPES = tuple(TYPE_LABELS)
_KIN_SPLIT = re.compile(r"[,，;；\s]+")
PROMPT_VERSION = "roots-v1"


def _empty() -> dict:
    return {"parts": [], "explanation": "", "kin": [], "source": ""}


def _alpha(text: str) -> str:
    return re.sub(r"[^a-z]", "", (text or "").lower())


def _display_form(part: dict) -> str:
    text = (part.get("text") or "").strip().strip("-")
    if not text:
        return ""
    kind = part.get("type")
    if kind == "prefix":
        return f"{text}-"
    if kind == "suffix":
        return f"-{text}"
    return text


def _candidates(word: str, entries: list, kind: str) -> list[dict]:
    found: list[dict] = []
    for form, meaning, examples in entries:
        if kind == "prefix":
            if word.startswith(form):
                found.append(_part(0, len(form), kind, form, meaning, examples))
        elif kind == "suffix":
            if len(word) > len(form) and word.endswith(form):
                found.append(
                    _part(len(word) - len(form), len(word), kind, form, meaning, examples)
                )
        else:
            start = 0
            while True:
                idx = word.find(form, start)
                if idx < 0:
                    break
                found.append(_part(idx, idx + len(form), kind, form, meaning, examples))
                start = idx + 1
    return found


def _part(start: int, end: int, kind: str, form: str, meaning: str, examples: list) -> dict:
    return {
        "start": start,
        "end": end,
        "type": kind,
        "text": form,
        "meaning": meaning,
        "examples": examples,
    }


def _pick(candidates: list[dict], word_len: int) -> list[dict]:
    """Choose the non-overlapping combination with the best coverage.

    Score order: covered letters, longest root, number of parts, total root
    length. Skipped letters are allowed, so the parser can still pick a prefix
    and a suffix even when the middle is not in the dictionary.
    """
    by_start: dict[int, list[dict]] = {}
    for item in candidates:
        by_start.setdefault(item["start"], []).append(item)
    memo: dict[int, tuple] = {}

    def solve(pos: int) -> tuple:
        if pos >= word_len:
            return (0, 0, 0, [])
        if pos in memo:
            return memo[pos]
        best = solve(pos + 1)
        for item in by_start.get(pos, []):
            nxt = solve(item["end"])
            covered = (item["end"] - item["start"]) + nxt[0]
            max_root = max(
                len(item["text"]) if item["type"] == "root" else 0, nxt[1]
            )
            parts = 1 + nxt[2]
            score = (covered, max_root, parts)
            if score > best[:3]:
                best = (*score, [item] + nxt[3])
        memo[pos] = best
        return best

    return solve(0)[3]


def parse_builtin(word: str) -> dict:
    """Try the built-in dictionary. Returns an empty result when unsure."""
    raw = (word or "").strip()
    if not raw or " " in raw:
        return _empty()
    text = _alpha(raw)
    if len(text) < 3:
        return _empty()

    candidates = (
        _candidates(text, root_dict.PREFIXES, "prefix")
        + _candidates(text, root_dict.ROOTS, "root")
        + _candidates(text, root_dict.SUFFIXES, "suffix")
    )
    if not candidates:
        return _empty()
    picked = _pick(candidates, len(text))
    if not picked:
        return _empty()

    covered = sum(item["end"] - item["start"] for item in picked)
    coverage = covered / len(text)
    roots = [item for item in picked if item["type"] == "root"]
    max_root_len = max((len(item["text"]) for item in roots), default=0)
    two_parts = (
        len(picked) >= 2
        and coverage >= 0.85
        and (
            max_root_len >= 4
            or (max_root_len >= 3 and len(picked) >= 3 and coverage >= 0.9)
        )
    )
    one_root = (
        len(picked) == 1
        and picked[0]["type"] == "root"
        and len(picked[0]["text"]) >= 4
        and coverage >= 0.85
    )
    if not (two_parts or one_root):
        return _empty()

    parts = [
        {
            "type": item["type"],
            "text": item["text"],
            "meaning": item["meaning"],
        }
        for item in picked
    ]
    kin: list[str] = []
    lowered = text
    # Same-family words come from root examples; suffix examples are only a fallback.
    kin_sources = [item for item in picked if item["type"] == "root"]
    if not kin_sources:
        kin_sources = [item for item in picked if item["type"] == "suffix"]
    for item in kin_sources:
        for example in item.get("examples") or []:
            value = str(example).strip()
            if not value or _alpha(value) == lowered:
                continue
            if value.lower() in {k.lower() for k in kin}:
                continue
            kin.append(value)
            if len(kin) >= 3:
                break
        if len(kin) >= 3:
            break

    return {
        "parts": parts,
        "explanation": _explain(parts),
        "kin": kin,
        "source": "builtin",
    }


def _explain(parts: list[dict]) -> str:
    if not parts:
        return ""
    pieces = [
        f"{TYPE_LABELS.get(part.get('type'), '成分')} {_display_form(part)}"
        f"（{part.get('meaning') or '含义待补充'}）"
        for part in parts
    ]
    return "由" + "、".join(pieces) + "构成"


def _normalize(data: dict, word: str, source: str) -> dict:
    if not isinstance(data, dict):
        return _empty()

    parts: list[dict] = []
    for item in data.get("parts") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").strip().lower()
        text = str(item.get("text") or "").strip()
        meaning = str(item.get("meaning") or "").strip()
        if kind not in _TYPES or not text or not meaning:
            continue
        parts.append({"type": kind, "text": text, "meaning": meaning})
        if len(parts) >= 5:
            break
    if not parts:
        return _empty()

    raw_kin = data.get("kin") or []
    if isinstance(raw_kin, str):
        raw_kin = _KIN_SPLIT.split(raw_kin)
    kin: list[str] = []
    target = _alpha(word)
    for item in raw_kin:
        value = str(item).strip()
        if not value or _alpha(value) == target:
            continue
        if value.lower() in {k.lower() for k in kin}:
            continue
        kin.append(value)
        if len(kin) >= 3:
            break

    explanation = str(data.get("explanation") or "").strip()
    return {
        "parts": parts,
        "explanation": explanation[:300],
        "kin": kin,
        "source": source,
    }


def _roots_prompt(word: str) -> str:
    return (
        f'Word: "{word}"\n'
        "Break the word into prefixes, roots and suffixes.\n"
        "Rules:\n"
        "- type must be one of: prefix, root, suffix\n"
        "- text is the component (hyphen is optional)\n"
        "- meaning is a short Chinese explanation\n"
        "- parts must follow the order they appear in the word\n"
        "- use established etymology; never invent components or meanings\n"
        "- if the word cannot be decomposed sensibly, use the whole word as one root\n"
        "- explanation is a concise Chinese explanation of how the parts relate to the word\n"
        "- kin: up to 3 derivatives sharing the same root; no synonyms or category members\n"
        'Reply with JSON only: {"parts":[{"type":"prefix","text":"...",'
        '"meaning":"..."}],"explanation":"...","kin":["..."]}'
    )


def fetch_roots_local_strict(word: str, timeout: int | None = None) -> dict:
    """One local-model attempt that raises ``ModelError`` instead of hiding it.

    The async worker relies on the error code to decide retry / skip / fail.
    """
    base = llm_settings.base_url()
    if not base:
        raise ModelError("model_unconfigured")
    model = _lmstudio_model_name(base)
    if not model:
        raise ModelError("model_unavailable")

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are an etymology dictionary. Reply with JSON only.",
            },
            {"role": "user", "content": _roots_prompt(word)},
        ],
        "temperature": 0.3,
        "max_tokens": 1600,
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
    parsed = _extract_json(str(content or ""))
    if not parsed:
        raise ModelError("invalid_json")
    normalized = _normalize(parsed, word, "local")
    if not normalized["parts"]:
        raise ModelError("empty_result")
    return normalized


def fetch_roots_local(word: str, timeout: int | None = None) -> dict:
    """Legacy wrapper: failures still collapse to an empty result."""
    try:
        return fetch_roots_local_strict(word, timeout=timeout)
    except ModelError:
        return _empty()


def roots_has_content(data: dict) -> bool:
    return bool(isinstance(data, dict) and (data.get("parts") or []))



def generate_roots(
    word: str, provider: str = "auto", local_timeout: int | None = None
) -> dict:
    """Generate a structured breakdown for one word.

    provider: auto (built-in first, local fallback) | builtin | local
    """
    used = provider if provider in ("auto", "builtin", "local") else "auto"
    if used in ("auto", "builtin"):
        builtin = parse_builtin(word)
        if builtin["parts"]:
            return builtin
    if used in ("auto", "local"):
        return fetch_roots_local(word, timeout=local_timeout)
    return _empty()


def roots_to_text(data: dict) -> str:
    parts = (data or {}).get("parts") or []
    if not parts:
        return ""
    pieces = []
    for part in parts:
        form = _display_form(part)
        meaning = (part.get("meaning") or "").strip()
        pieces.append(f"{form}（{meaning}）" if meaning else form)
    return " + ".join(pieces)


def kin_to_text(kin: list) -> str:
    return ", ".join(str(item).strip() for item in kin or [] if str(item).strip())
