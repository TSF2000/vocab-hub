# -*- coding: utf-8 -*-
"""同词条目合并：判重键、义项切分、按词性分桶汇总。

规则见 docs/plans/2026-11-20-pdf-import-duplicate-merge-design.md：

- L1 强键（NFKC、全角转半角、弯引号/连字符统一、空白折叠、小写）自动合并；
- L2 弱键（再去掉空格与连字符）只提示，不自动合并；
- 词形变化不自动合并；
- 义项按词性分桶，桶内按原子去重，不跨词性合并。
"""
import re
import unicodedata

POS_ALIASES = {"adj.": "a.", "adv.": "ad.", "noun": "n.", "verb": "v."}
MAX_SENSES_PER_POS = 8
MAX_SENSES_TOTAL = 20

_OPEN_BRACKETS = "（(<[【「『"
_CLOSE_BRACKETS = "）)>]】」』"
_GROUP_SEPS = "；;"
_ATOM_SEPS = "，,、/；;"
_EDGE_CHARS = "，,、；;。.：:"

_LOOSE_RE = re.compile(r"[\s'\-]")


def normalize_word(text: str) -> str:
    """NFKC + 引号/连字符统一 + 空白折叠，保留大小写。"""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("’", "'").replace("‘", "'").replace("`", "'")
    for ch in "‐‑‒–—−":
        text = text.replace(ch, "-")
    text = re.sub(r"\s+", " ", text).strip()
    while len(text) > 1 and text.endswith("."):
        text = text[:-1].rstrip()
    return text


def norm_key(text: str) -> str:
    """L1 强键：自动合并的依据。"""
    return normalize_word(text).lower()


def loose_key(text: str) -> str:
    """L2 弱键：仅用于提示写法差异，不参与自动合并。"""
    return _LOOSE_RE.sub("", norm_key(text))


def norm_pos(pos: str) -> str:
    p = (pos or "").strip().lower()
    if not p:
        return ""
    if not p.endswith("."):
        p += "."
    return POS_ALIASES.get(p, p)


def _split_keep(text: str, seps: str) -> list[str]:
    """按分隔符切分，括号内的分隔符不切。"""
    out: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text or "":
        if ch in _OPEN_BRACKETS:
            depth += 1
        elif ch in _CLOSE_BRACKETS:
            depth = max(0, depth - 1)
        if depth == 0 and ch in seps:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf))
    return out


def _clean_atom(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").strip()
    return text.strip(_EDGE_CHARS)


def split_atoms(text: str) -> list[str]:
    """把一段释义切成原子义项。"""
    atoms = []
    for raw in _split_keep(text, _ATOM_SEPS):
        atom = _clean_atom(raw)
        if atom:
            atoms.append(atom)
    return atoms


def _atom_key(atom: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", atom or "")).lower()


def split_by_pos(cn: str, pos_list) -> list[dict]:
    """从扁平的 cn + pos 回推词性分组（存量数据与旧 payload 用）。"""
    groups = [_clean_atom(g) for g in _split_keep(cn, _GROUP_SEPS)]
    groups = [g for g in groups if g]
    if not groups:
        return []

    poses = [norm_pos(p) for p in (pos_list or [])]
    if not poses:
        return [{"pos": "", "cn": split_atoms("；".join(groups))}]
    if len(poses) == 1:
        return [{"pos": poses[0], "cn": split_atoms("；".join(groups))}]

    pairs = list(zip(poses, groups))
    if len(groups) > len(poses):
        pairs.append(("", "；".join(groups[len(poses):])))

    senses = []
    for pos, group in pairs:
        atoms = split_atoms(group)
        if atoms:
            senses.append({"pos": pos, "cn": atoms})
    return senses


def senses_of(entry: dict) -> list[dict]:
    """优先用条目自带的 senses，缺失时从 cn + pos 回推。"""
    senses = entry.get("senses")
    if isinstance(senses, list) and senses:
        cleaned = []
        for item in senses:
            if not isinstance(item, dict):
                continue
            atoms = item.get("cn")
            if isinstance(atoms, str):
                atoms = split_atoms(atoms)
            atoms = [_clean_atom(a) for a in (atoms or []) if _clean_atom(a)]
            if atoms:
                cleaned.append({"pos": norm_pos(item.get("pos")), "cn": atoms})
        if cleaned:
            return cleaned
    return split_by_pos(entry.get("cn", ""), entry.get("pos") or [])


def _covers(longer: str, shorter: str) -> bool:
    """longer 作为一个完整义项包含 shorter（不是任意子串）。"""
    shorter_key = _atom_key(shorter)
    if not shorter_key:
        return False
    return shorter_key in {_atom_key(a) for a in split_atoms(longer)}


def _add_atom(atoms: list[str], atom: str, notes: list[str]) -> None:
    key = _atom_key(atom)
    if any(_atom_key(a) == key for a in atoms):
        return
    for existing in atoms:
        if _covers(existing, atom):
            notes.append(f"已省略被覆盖的短义项：{atom}")
            return
    kept: list[str] = []
    for existing in atoms:
        if _covers(atom, existing):
            notes.append(f"已省略被覆盖的短义项：{existing}")
        else:
            kept.append(existing)
    kept.append(atom)
    atoms[:] = kept


def merge_sense_groups(groups: list[list[dict]]) -> tuple[list[dict], list[str]]:
    """把多条来源的 senses 合并成按词性分桶的结果。"""
    buckets: list[dict] = []
    notes: list[str] = []
    for senses in groups:
        for sense in senses:
            pos = norm_pos(sense.get("pos"))
            bucket = next((b for b in buckets if b["pos"] == pos), None)
            if bucket is None:
                bucket = {"pos": pos, "cn": []}
                buckets.append(bucket)
            for atom in sense.get("cn") or []:
                _add_atom(bucket["cn"], atom, notes)

    buckets = [b for b in buckets if b["cn"]]
    trimmed = 0
    total = 0
    for bucket in buckets:
        if len(bucket["cn"]) > MAX_SENSES_PER_POS:
            trimmed += len(bucket["cn"]) - MAX_SENSES_PER_POS
            bucket["cn"] = bucket["cn"][:MAX_SENSES_PER_POS]
        total += len(bucket["cn"])
    if total > MAX_SENSES_TOTAL:
        budget = MAX_SENSES_TOTAL
        for bucket in buckets:
            keep = min(len(bucket["cn"]), budget)
            trimmed += len(bucket["cn"]) - keep
            bucket["cn"] = bucket["cn"][:keep]
            budget -= keep
    if trimmed:
        notes.append(f"义项过多，已截断 {trimmed} 条")
    return buckets, notes


def render_cn(senses: list[dict]) -> str:
    return "；".join("，".join(b["cn"]) for b in senses if b.get("cn"))


def display_word(items: list[dict]) -> str:
    """出现次数最多的写法，平票取序号最小的。"""
    counts: dict[str, int] = {}
    first_seq: dict[str, int] = {}
    for item in items:
        word = normalize_word(item.get("word", ""))
        if not word:
            continue
        counts[word] = counts.get(word, 0) + 1
        first_seq.setdefault(word, item.get("seq") or 0)
    if not counts:
        return ""
    return max(counts, key=lambda w: (counts[w], -first_seq[w]))


def _merged_pos(items: list[dict], senses: list[dict]) -> list[str]:
    out: list[str] = []
    for item in items:
        for pos in item.get("pos") or []:
            p = norm_pos(pos)
            if p and p not in out:
                out.append(p)
    for sense in senses:
        p = norm_pos(sense.get("pos"))
        if p and p not in out:
            out.append(p)
    return out


def merge_entries(entries: list[dict], file_name: str = "") -> list[dict]:
    """按 L1 强键把同批条目折叠成一条，保留首次出现的位置。"""
    slots: list[dict] = []
    groups: dict[str, dict] = {}

    for entry in entries:
        key = norm_key(entry.get("word", ""))
        if not key:
            slots.append({"merged": None, "entry": entry})
            continue
        group = groups.get(key)
        if group is None:
            group = {"key": key, "items": [], "slot": len(slots)}
            groups[key] = group
            slots.append({"merged": group, "entry": None})
        group["items"].append(entry)

    result: list[dict] = []
    for slot in slots:
        group = slot["merged"]
        if group is None:
            result.append(slot["entry"])
            continue
        items = group["items"]
        senses, notes = merge_sense_groups([senses_of(it) for it in items])
        merged = {
            "seq": min((it.get("seq") or 0 for it in items), default=0) or 0,
            "word": display_word(items),
            "ipa": next(
                ((it.get("ipa") or "").strip() for it in items if (it.get("ipa") or "").strip()),
                "",
            ),
            "pos": _merged_pos(items, senses),
            "cn": render_cn(senses),
            "senses": senses,
            "norm_key": group["key"],
            "merged_count": len(items),
            "sources": [
                {"file": file_name, "seq": it.get("seq") or 0} for it in items
            ],
            "merge_notes": notes,
            "issues": [
                issue
                for it in items
                for issue in it.get("issues", [])
                if not (issue.get("msg") or "").startswith("与本文件第")
            ],
            "dict_filled": sorted(
                {name for it in items for name in (it.get("dict_filled") or [])}
            ),
        }
        if merged["ipa"] and any(not (it.get("ipa") or "") for it in items):
            merged["merge_notes"].append("音标来自其他来源或本地词典")
        result.append(merged)
    return result


def loose_key_warnings(entries: list[dict]) -> dict[str, list[str]]:
    """不同强键但弱键相同：只提示，不合并。"""
    buckets: dict[str, dict[str, str]] = {}
    for entry in entries:
        word = normalize_word(entry.get("word", ""))
        if not word:
            continue
        buckets.setdefault(loose_key(word), {})[norm_key(word)] = word
    warnings: dict[str, list[str]] = {}
    for forms in buckets.values():
        if len(forms) < 2:
            continue
        words = sorted(forms.values())
        for key in forms:
            warnings[key] = words
    return warnings
