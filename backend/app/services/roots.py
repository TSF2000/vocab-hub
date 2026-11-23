# -*- coding: utf-8 -*-
"""Word root / affix analysis.

Built-in dictionary first, local LM Studio model as the fallback. The output
shape is shared by the preview API, batch filling and the stored
``words.roots_data`` JSON column.

``decomposable`` is part of the stored shape: a word that has no reliable
breakdown is a *successful* result with ``parts=[]`` rather than an error.
"""
import os
import re
import urllib.error

from .. import config
from . import llm_settings, root_dict
from .dictionary import _extract_json, _http_json, _lmstudio_model_name
from .model_errors import ModelError, from_exception

TYPE_LABELS = {"prefix": "前缀", "root": "词根", "suffix": "后缀"}
_TYPES = tuple(TYPE_LABELS)
_KIN_SPLIT = re.compile(r"[,，;；\s]+")
_PART_TEXT = re.compile(r"^[A-Za-z-]+$")
PROMPT_VERSION = "roots-v2"
MAX_PARTS = 6
NOT_DECOMPOSABLE_TEXT = "不可拆解"
NOT_DECOMPOSABLE_EXPLANATION = "暂未找到可靠的词根词缀拆解"

# Bases that rejected ``reasoning_effort`` once; avoid paying the 400 again.
_NO_REASONING_BASES: set[str] = set()

# Productive affixes that are missing from the small built-in dictionary. The
# whitelist is intentionally conservative: an unknown affix makes the whole
# result unusable, because a plausible-looking fake affix is worse than
# "不可拆解".
_CURATED_PREFIXES = {
    "be", "fore", "with", "meta", "arch", "infra", "ultra", "ambi", "amphi",
    "cata", "ana", "pros", "dys", "eu", "hemi", "bio", "photo", "electro",
    "hydro", "geo", "thermo", "neuro", "psycho", "eco", "techno", "cyber",
    "astro", "macro", "micro", "mono", "poly", "multi", "semi", "anti", "auto",
    "co", "com", "con", "contra", "counter", "de", "di", "dia", "dis", "en",
    "em", "epi", "equi", "ex", "extra", "hetero", "homo", "hyper", "hypo",
    "il", "im", "in", "inter", "intra", "ir", "iso", "mal", "mid", "mini",
    "mis", "neo", "non", "ob", "omni", "out", "over", "pan", "para", "peri",
    "post", "pre", "pro", "proto", "pseudo", "quasi", "re", "retro", "sub",
    "super", "supra", "syn", "sym", "tele", "trans", "tri", "un", "under",
    "uni", "up", "vice",
    # Latin assimilation variants (ad-, ex-, sub- change their last letter).
    "a", "ac", "af", "ag", "al", "an", "ap", "ar", "as", "at",
    "e", "ec", "ef", "col", "cor", "suc", "suf", "sup", "sus",
    "se", "per", "sur", "ob", "oc", "of", "op", "ig", "dif", "syl", "sys",
}

_CURATED_SUFFIXES = {
    "s", "es", "ed", "ing", "er", "est", "en", "ly", "y", "al", "ar", "ary",
    "ery", "ory", "ic", "ical", "ically", "ous", "ious", "eous", "ate",
    "ately", "ant", "ent", "ance", "ence", "ancy", "ency", "age", "dom",
    "ure", "ture", "ature", "iture", "ism", "ist", "ity", "ty", "ive",
    "ative", "itive", "less", "ness", "ment", "tion", "sion", "ion", "ation",
    "ition", "ization", "isation", "able", "ible", "ful", "ship", "hood",
    "ward", "wise", "ish", "some", "like", "fold", "esque", "ify", "fy",
    "ize", "ise", "gram", "graph", "graphy", "logy", "logist", "meter",
    "metry", "scope", "scopy", "phone", "phobia", "philia", "mania", "algia",
    "itis", "emia", "ectomy", "otomy", "ostomy", "plasty", "plegia", "rrhea",
    "uria", "genesis", "genic", "genous", "ferous", "vorous", "form", "oid",
    "ose", "osis", "asis", "etic", "otic", "ac", "id", "ile", "ine", "ically",
    "istically", "ation", "ition", "or", "ry", "cy", "ator", "itor", "tive",
    "sive", "atory", "itory", "tory", "ibility", "ability", "ivity", "icity",
    "ality", "iality", "ility", "arian", "it", "acy", "ial", "tude", "oma",
    "aceous", "escent", "itious",
}


def _affix_set(entries: list) -> set[str]:
    return {re.sub(r"[^a-z]", "", str(item[0]).lower()) for item in entries if item}


_PREFIX_WHITELIST = _affix_set(root_dict.PREFIXES) | _CURATED_PREFIXES
_SUFFIX_WHITELIST = _affix_set(root_dict.SUFFIXES) | _CURATED_SUFFIXES
_ROOT_WHITELIST = _affix_set(root_dict.ROOTS)

_COMMON_WORDS: set[str] | None = None


def _common_words() -> set[str]:
    """Lazily load CMUdict as a standalone-word set for compound detection."""
    global _COMMON_WORDS
    if _COMMON_WORDS is not None:
        return _COMMON_WORDS
    words: set[str] = set()
    backend_dir = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    path = os.path.join(backend_dir, "data", "cmudict.txt")
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                token = line.split(maxsplit=1)[0] if line.strip() else ""
                token = re.sub(r"\(\d+\)$", "", token.strip().lower())
                token = re.sub(r"[^a-z]", "", token)
                if len(token) >= 3:
                    words.add(token)
    except OSError:
        pass
    _COMMON_WORDS = words
    return words


def affix_violations(parts: list[dict]) -> list[dict]:
    """Return parts whose affix is not in the known prefix/suffix lists.

    Roots shorter than three letters are rejected unless the built-in root
    dictionary knows them; this catches leftovers such as ``et`` or ``di``
    being mislabelled as roots.
    """
    violations: list[dict] = []
    for part in parts or []:
        if not isinstance(part, dict):
            continue
        kind = str(part.get("type") or "").strip().lower()
        text = _alpha(str(part.get("text") or ""))
        if kind == "prefix" and text not in _PREFIX_WHITELIST:
            violations.append(part)
        elif kind == "suffix" and text not in _SUFFIX_WHITELIST:
            violations.append(part)
        elif kind == "root" and len(text) < 3 and text not in _ROOT_WHITELIST:
            violations.append(part)
    return violations


def _relabel_compound(parts: list[dict]) -> bool:
    """Allow ``foot+ball`` style compounds whose members are whole words.

    A part that looks like an unknown affix is only salvaged when *every* part
    is a standalone word of at least three letters. This keeps ``football`` and
    ``waterproof`` while rejecting ``muni+cipal`` and ``cany+on``.
    """
    violations = affix_violations(parts)
    if not violations:
        return True
    if any(str(part.get("type") or "").lower() not in ("prefix", "suffix") for part in violations):
        return False
    words = _common_words()
    if not words:
        return False
    for part in parts:
        text = _alpha(str(part.get("text") or ""))
        if len(text) < 3 or text not in words:
            return False
    for part in violations:
        part["type"] = "root"
    return not affix_violations(parts)

_VOWELS = set("aeiou")
_ASSIMILATIONS = {
    "n": ("l", "m", "r"),
    "d": ("s", "f", "t"),
    "b": ("p",),
    "t": ("s",),
    "c": ("s", "x"),
}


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
        "decomposable": True,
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


def _clean_kin(raw_kin, word: str) -> list[str]:
    if isinstance(raw_kin, str):
        raw_kin = _KIN_SPLIT.split(raw_kin)
    target = _alpha(word)
    kin: list[str] = []
    for item in raw_kin or []:
        value = str(item or "").strip().strip(".,;")
        if not _alpha(value) or _alpha(value) == target:
            continue
        if value.lower() in {k.lower() for k in kin}:
            continue
        kin.append(value)
        if len(kin) >= 3:
            break
    return kin


def _not_decomposable(data: dict, word: str, source: str) -> dict:
    explanation = str((data or {}).get("explanation") or "").strip()
    return {
        "parts": [],
        "explanation": (explanation or NOT_DECOMPOSABLE_EXPLANATION)[:300],
        "kin": _clean_kin((data or {}).get("kin"), word),
        "source": source,
        "decomposable": False,
    }


def _surface_variants(text: str) -> list[str]:
    """Spellings a component can take on the surface of the whole word."""
    base = _alpha(text)
    if not base:
        return []
    forms = [base]
    if base.endswith("e"):
        forms.append(base[:-1])  # glaze + ing -> glazing
    if base.endswith("y"):
        forms.append(base[:-1] + "i")  # happy + ness -> happiness
    if base[-1] not in _VOWELS:
        forms.append(base + base[-1])  # slip + y -> slippy
    for repl in _ASSIMILATIONS.get(base[-1], ()):
        forms.append(base[:-1] + repl)  # in + legal -> illegal
    return list(dict.fromkeys(forms))


def _covers_word(word: str, texts: list[str]) -> bool:
    """True when the parts consume the word in order, allowing spelling rules."""
    target = _alpha(word)
    if not target or not texts:
        return False
    memo: dict[tuple[int, int], bool] = {}

    def solve(pos: int, index: int) -> bool:
        if index == len(texts):
            return pos == len(target)
        key = (pos, index)
        cached = memo.get(key)
        if cached is not None:
            return cached
        for form in _surface_variants(texts[index]):
            if target.startswith(form, pos) and solve(pos + len(form), index + 1):
                memo[key] = True
                return True
        memo[key] = False
        return False

    return solve(0, 0)


def _normalize(data: dict, word: str, source: str) -> dict:
    """Validate and normalize one model result. Returns {} when unusable."""
    if not isinstance(data, dict):
        return {}

    parts: list[dict] = []
    for item in data.get("parts") or []:
        if not isinstance(item, dict):
            return {}
        kind = str(item.get("type") or "").strip().lower()
        text = str(item.get("text") or "").strip().strip("-").strip()
        meaning = str(item.get("meaning") or "").strip()
        if not text and not meaning:
            # Local models often emit an empty placeholder for a missing affix.
            # It carries no information, so drop it instead of failing the word.
            continue
        if kind not in _TYPES or not _alpha(text) or not meaning:
            return {}
        if not _PART_TEXT.match(text):
            return {}
        parts.append({"type": kind, "text": text, "meaning": meaning})
        if len(parts) > MAX_PARTS:
            return {}

    if not parts:
        if data.get("decomposable") is False:
            return _not_decomposable(data, word, source)
        return {}

    if (
        len(parts) == 1
        and parts[0]["type"] == "root"
        and _alpha(parts[0]["text"]) == _alpha(word)
    ):
        # A whole word pretending to be a root is not a breakdown.
        return _not_decomposable(data, word, source)

    if affix_violations(parts) and not _relabel_compound(parts):
        return {}

    seen_non_prefix = False
    for part in parts:
        if part["type"] == "prefix":
            if seen_non_prefix:
                return {}
        else:
            seen_non_prefix = True

    seen_non_suffix = False
    for part in reversed(parts):
        if part["type"] == "suffix":
            if seen_non_suffix:
                return {}
        else:
            seen_non_suffix = True

    if not any(part["type"] == "root" for part in parts):
        return {}
    if not _covers_word(word, [part["text"] for part in parts]):
        return {}

    explanation = str(data.get("explanation") or "").strip()
    return {
        "parts": parts,
        "explanation": explanation[:300],
        "kin": _clean_kin(data.get("kin"), word),
        "source": source,
        "decomposable": True,
    }


def _roots_prompt(word: str) -> str:
    return (
        f'Word: "{word}"\n'
        "Return ONE compact JSON object and nothing else.\n"
        'Shape: {"decomposable": true, "parts":[{"type":"prefix|root|suffix",'
        '"text":"...","meaning":"..."}],"explanation":"...","kin":["..."]}\n'
        "Rules:\n"
        "- parts must be contiguous, in word order, and cover the whole word\n"
        "- text is the surface form that actually appears in the word, without hyphens\n"
        "- do not use Latin/Greek dictionary forms that are absent from the word "
        "(write jung, not jungere)\n"
        "- a prefix must start the word; a suffix must end the word; the root is the "
        "remaining stem\n"
        "- spelling changes at boundaries are allowed (happy+ness=happiness, "
        "glaze+ing=glazing)\n"
        "- meaning is Chinese, at most 12 characters; explanation is Chinese, at most "
        "40 characters\n"
        "- kin: up to 3 derivatives sharing the same root; no synonyms or category members\n"
        "- if no reliable decomposition exists, return "
        '{"decomposable":false,"parts":[],"explanation":"...","kin":[...]}\n'
        "No markdown, no reasoning, no extra text."
    )


def _post_completion(base: str, payload: dict, timeout: int) -> dict:
    try:
        return _http_json(f"{base}/chat/completions", payload, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if int(exc.code or 0) == 400 and "reasoning_effort" in payload:
            # Older/other OpenAI-compatible servers reject unknown fields.
            _NO_REASONING_BASES.add(base)
            payload = {key: value for key, value in payload.items() if key != "reasoning_effort"}
            try:
                return _http_json(f"{base}/chat/completions", payload, timeout=timeout)
            except Exception as retry_exc:  # noqa: BLE001
                raise from_exception(retry_exc) from retry_exc
        raise from_exception(exc) from exc
    except ModelError:
        raise
    except Exception as exc:  # noqa: BLE001 - map to a stable code
        raise from_exception(exc) from exc


def fetch_roots_local_strict(
    word: str, timeout: int | None = None, allow_fallback: bool = False
) -> dict:
    """One local-model attempt that raises ``ModelError`` instead of hiding it.

    ``allow_fallback`` turns a semantically invalid answer into a successful
    ``decomposable=false`` result; the queue uses it on the final attempt so a
    difficult word never ends as a user-facing error.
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
        "max_tokens": config.LOCAL_LLM_ROOTS_MAX_TOKENS,
        "stream": False,
    }
    if base not in _NO_REASONING_BASES:
        payload["reasoning_effort"] = "none"

    data = _post_completion(base, payload, timeout or config.LOCAL_LLM_TIMEOUT)

    choices = (data or {}).get("choices") or []
    choice = (choices[0] or {}) if choices else {}
    content = ((choice.get("message") or {}).get("content") or "") if choice else ""
    finish = choice.get("finish_reason") or ""
    usage = (data or {}).get("usage") or {}
    reasoning_tokens = int(
        ((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
    )
    if finish == "length" and not content:
        raise ModelError("truncated")
    parsed = _extract_json(str(content or ""))
    if not parsed:
        if finish == "length" or (not content and reasoning_tokens > 0):
            raise ModelError("truncated")
        raise ModelError("invalid_json")
    normalized = _normalize(parsed, word, "local")
    if normalized:
        return normalized
    if allow_fallback:
        # The model described a breakdown that did not validate. Keep any useful
        # family words, but do not repeat its (wrong) explanation.
        return _not_decomposable({"kin": parsed.get("kin")}, word, "local")
    raise ModelError("invalid_schema", "模型返回的拆解未通过校验，可重试")


def fetch_roots_local(word: str, timeout: int | None = None) -> dict:
    """Legacy wrapper: failures still collapse to an empty result."""
    try:
        return fetch_roots_local_strict(word, timeout=timeout, allow_fallback=True)
    except ModelError:
        return _empty()


def roots_has_content(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    return bool(data.get("parts")) or data.get("decomposable") is False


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
        if (data or {}).get("decomposable") is False:
            return NOT_DECOMPOSABLE_TEXT
        return ""
    pieces = []
    for part in parts:
        form = _display_form(part)
        meaning = (part.get("meaning") or "").strip()
        pieces.append(f"{form}（{meaning}）" if meaning else form)
    return " + ".join(pieces)


def kin_to_text(kin: list) -> str:
    return ", ".join(str(item).strip() for item in kin or [] if str(item).strip())


def warmup_model(timeout: int | None = None) -> bool:
    """Load the local model once so the first real task does not pay for it."""
    base = llm_settings.base_url()
    if not base:
        return False
    model = _lmstudio_model_name(base)
    if not model:
        return False
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "temperature": 0,
        "max_tokens": 1,
        "stream": False,
    }
    if base not in _NO_REASONING_BASES:
        payload["reasoning_effort"] = "none"
    try:
        _post_completion(base, payload, timeout or config.LOCAL_LLM_TIMEOUT)
        return True
    except ModelError:
        return False
