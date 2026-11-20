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


def _add_atom(
    atoms: list[dict], atom: str, source_id: str | None, notes: list[str]
) -> None:
    key = _atom_key(atom)
    for existing in atoms:
        if _atom_key(existing["cn"]) == key:
            if source_id and source_id not in existing["from"]:
                existing["from"].append(source_id)
            return
    for existing in atoms:
        if _covers(existing["cn"], atom):
            notes.append(f"已省略被覆盖的短义项：{atom}")
            return
    kept: list[dict] = []
    for existing in atoms:
        if _covers(atom, existing["cn"]):
            notes.append(f"已省略被覆盖的短义项：{existing['cn']}")
        else:
            kept.append(existing)
    kept.append({"cn": atom, "from": [source_id] if source_id else []})
    atoms[:] = kept


def merge_sense_groups(
    groups: list[list[dict]], source_ids: list[str] | None = None
) -> tuple[list[dict], list[str]]:
    """把多条来源的 senses 合并成按词性分桶的结果。

    source_ids 与 groups 对齐时，每个义项会记录来源 id（用于对照展示）。
    """
    ids = source_ids or [None] * len(groups)
    buckets: list[dict] = []
    notes: list[str] = []
    for index, senses in enumerate(groups):
        source_id = ids[index] if index < len(ids) else None
        for sense in senses:
            pos = norm_pos(sense.get("pos"))
            bucket = next((b for b in buckets if b["pos"] == pos), None)
            if bucket is None:
                bucket = {"pos": pos, "atoms": []}
                buckets.append(bucket)
            for atom in sense.get("cn") or []:
                _add_atom(bucket["atoms"], atom, source_id, notes)

    buckets = [b for b in buckets if b["atoms"]]
    trimmed = 0
    total = 0
    for bucket in buckets:
        if len(bucket["atoms"]) > MAX_SENSES_PER_POS:
            trimmed += len(bucket["atoms"]) - MAX_SENSES_PER_POS
            bucket["atoms"] = bucket["atoms"][:MAX_SENSES_PER_POS]
        total += len(bucket["atoms"])
    if total > MAX_SENSES_TOTAL:
        budget = MAX_SENSES_TOTAL
        for bucket in buckets:
            keep = min(len(bucket["atoms"]), budget)
            trimmed += len(bucket["atoms"]) - keep
            bucket["atoms"] = bucket["atoms"][:keep]
            budget -= keep
    if trimmed:
        notes.append(f"义项过多，已截断 {trimmed} 条")

    for bucket in buckets:
        bucket["cn"] = [a["cn"] for a in bucket["atoms"]]
        sources: list[str] = []
        for atom in bucket["atoms"]:
            for source_id in atom["from"]:
                if source_id not in sources:
                    sources.append(source_id)
        bucket["sources"] = sources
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


def merge_entries(
    entries: list[dict], file_name: str = "", list_no: int = 0
) -> list[dict]:
    """按 L1 强键把同批条目折叠成一条，保留首次出现的位置。

    条目的 ``_existing``（若由预览路由提前注入）会作为第一条来源参与合并，
    并输出 existing / contributions / atoms[].from 供三栏对照使用。
    """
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
            entry = dict(slot["entry"])
            entry.pop("_existing", None)
            result.append(entry)
            continue
        items = group["items"]
        db = next((it.get("_existing") for it in items if it.get("_existing")), None)

        contributions: list[dict] = []
        groups_senses: list[list[dict]] = []
        source_ids: list[str] = []

        if db:
            source_id = f"db:{db['id']}"
            db_senses = db.get("senses") or split_by_pos(
                db.get("cn") or "", db.get("pos") or []
            )
            contributions.append({
                "id": source_id,
                "origin": "db",
                "used": True,
                "source": db.get("source") or "",
                "list_no": db.get("list_no") or 0,
                "seq": db.get("seq") or 0,
                "ipa": db.get("ipa") or "",
                "pos": list(db.get("pos") or []),
                "cn": db.get("cn") or "",
                "senses": db_senses,
            })
            groups_senses.append(db_senses)
            source_ids.append(source_id)

        used: set[str] = set()
        for item in items:
            source_id = f"pdf:{item.get('seq') or 0}"
            if source_id in used:
                source_id = f"{source_id}#{len(used)}"
            used.add(source_id)
            senses = senses_of(item)
            contributions.append({
                "id": source_id,
                "origin": "pdf",
                "used": True,
                "source": file_name,
                "list_no": list_no,
                "seq": item.get("seq") or 0,
                "ipa": (item.get("ipa") or "").strip(),
                "pos": list(item.get("pos") or []),
                "cn": item.get("cn") or "",
                "senses": senses,
            })
            groups_senses.append(senses)
            source_ids.append(source_id)

        senses, notes = merge_sense_groups(groups_senses, source_ids)
        pos_list = _merged_pos(items, senses)
        if db:
            for raw in db.get("pos") or []:
                p = norm_pos(raw)
                if p and p not in pos_list:
                    pos_list.append(p)
        merged = {
            "seq": min((it.get("seq") or 0 for it in items), default=0) or 0,
            "word": (db.get("word") if db else "") or display_word(items),
            "ipa": next(
                (c["ipa"] for c in contributions if (c.get("ipa") or "").strip()), ""
            ),
            "pos": pos_list,
            "cn": render_cn(senses),
            "senses": senses,
            "existing": (
                {
                    "id": db["id"],
                    "list_no": db.get("list_no"),
                    "seq": db.get("seq"),
                    "source": db.get("source") or "",
                    "ipa": db.get("ipa") or "",
                    "pos": list(db.get("pos") or []),
                    "cn": db.get("cn") or "",
                    "senses": db.get("senses") or [],
                }
                if db
                else None
            ),
            "contributions": contributions,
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
