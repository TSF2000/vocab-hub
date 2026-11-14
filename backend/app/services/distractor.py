# -*- coding: utf-8 -*-
"""Quiz distractor generation.

Ported from build_quiz.py:
1. Same-part-of-speech priority (pos set intersection)
2. Spelling similarity (difflib.SequenceMatcher)
3. Chinese meaning conflict removal (shared synonyms or >=3 char substring)
"""
import json
import random
import re
import difflib


def _parse_pos(pos_str: str) -> set:
    try:
        return set(json.loads(pos_str)) if pos_str else set()
    except (json.JSONDecodeError, TypeError):
        return set()


def _cn_terms(cn: str) -> list[str]:
    """Split Chinese meaning into terms."""
    if not cn:
        return []
    parts = re.split(r"[；;,，。、\s]+", cn)
    return [p.strip() for p in parts if p.strip()]


def _conflict(cn_a: str, cn_b: str) -> bool:
    """Two words conflict if their Chinese meanings overlap too much."""
    terms_a = _cn_terms(cn_a)
    terms_b = _cn_terms(cn_b)
    if not terms_a or not terms_b:
        return False
    set_a = set(terms_a)
    set_b = set(terms_b)
    if set_a & set_b:
        return True
    for a in terms_a:
        for b in terms_b:
            if len(a) >= 3 and a in b:
                return True
            if len(b) >= 3 and b in a:
                return True
    return False


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def generate_distractors(word: str, cn: str, pos_str: str, pool: list[dict]) -> list[str]:
    """Pick 3 distractors for a word from pool.

    pool: list of dicts with keys {word, cn, pos}.
    Returns list of 3 distractor words.
    """
    pos = _parse_pos(pos_str)
    same_pos = []
    other = []
    for item in pool:
        if item["word"].lower() == word.lower():
            continue
        if _conflict(cn, item["cn"]):
            continue
        item_pos = _parse_pos(item["pos"])
        if pos and item_pos and (pos & item_pos):
            same_pos.append(item)
        else:
            other.append(item)

    candidates = same_pos if len(same_pos) >= 3 else (same_pos + other)
    if len(candidates) < 3:
        return [c["word"] for c in candidates[:3]]

    # sort by spelling similarity desc
    candidates.sort(key=lambda c: _similarity(word, c["word"]), reverse=True)
    # take top ~10, randomly pick 3
    top = candidates[: min(10, len(candidates))]
    chosen = random.sample(top, 3)
    return [c["word"] for c in chosen]


def build_quiz(words: list[dict], mode: str = "mix", count: int = 20) -> list[dict]:
    """Build a list of quiz questions.

    words: list of dicts {id, word, ipa, pos, cn, example_en, example_zh}.
    mode: mix | en2zh | zh2en
    count: number of questions (0 = all).
    """
    pool = [{"word": w["word"], "cn": w["cn"], "pos": w["pos"]} for w in words]

    questions = []
    for w in words:
        distractors = generate_distractors(w["word"], w["cn"], w["pos"], pool)
        # en2zh: show English word, choose Chinese meaning
        cn_options = [w["cn"]] + [
            next((p["cn"] for p in pool if p["word"] == d), d) for d in distractors
        ]
        random.shuffle(cn_options)
        en2zh = {
            "id": f"en2zh-{w['id']}",
            "type": "en2zh",
            "word": w["word"],
            "cn": w["cn"],
            "stem": w["word"],
            "ipa": w["ipa"],
            "pos": w["pos"],
            "options": cn_options,
            "answer_idx": cn_options.index(w["cn"]),
            "example": w.get("example_en", ""),
            "example_zh": w.get("example_zh", ""),
            "roots": w.get("roots", ""),
            "roots_data": w.get("roots_data", "{}"),
            "kin": w.get("kin", ""),
        }
        questions.append(en2zh)

        # zh2en: show Chinese meaning, choose English word
        en_options = [w["word"]] + distractors
        random.shuffle(en_options)
        zh2en = {
            "id": f"zh2en-{w['id']}",
            "type": "zh2en",
            "word": w["word"],
            "cn": w["cn"],
            "stem": w["cn"],
            "ipa": w["ipa"],
            "pos": w["pos"],
            "options": en_options,
            "answer_idx": en_options.index(w["word"]),
            "example": w.get("example_en", ""),
            "example_zh": w.get("example_zh", ""),
            "roots": w.get("roots", ""),
            "roots_data": w.get("roots_data", "{}"),
            "kin": w.get("kin", ""),
        }
        questions.append(zh2en)

    # filter by mode
    if mode == "en2zh":
        questions = [q for q in questions if q["type"] == "en2zh"]
    elif mode == "zh2en":
        questions = [q for q in questions if q["type"] == "zh2en"]
    # mix: keep all

    random.shuffle(questions)
    if count > 0:
        questions = questions[:count]
    return questions
