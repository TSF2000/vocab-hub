# -*- coding: utf-8 -*-
"""Parse vocabulary PDFs in the "Daily背单词 · List N" layout.

Layout (per page, three columns):
  seq number (x < 80) | English word (80 <= x < 230) | definitions (x >= 230)
Definitions of one entry form a block: consecutive lines that are ~17.5pt apart,
while blocks are separated by >= 20pt. The word line is vertically centered on
its definition block, so blocks are matched to the nearest word line.
"""
import re
import unicodedata

import pymupdf

POS_WORDS = {
    "n", "v", "vt", "vi", "a", "ad", "adv", "adj",
    "prep", "conj", "pron", "num", "int", "aux", "abbr", "phrase",
}
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
WORD_RE = re.compile(r"^[A-Za-z][A-Za-z'’.\- ]*$")
POS_PREFIX_RE = re.compile(r"^([A-Za-z]{1,6})\.\s*(.*)$")
NUM_RE = re.compile(r"^\d{1,4}$")
LIST_HEADER_RE = re.compile(r"^List\s*(\d+)$", re.I)
FOOTER_RE = re.compile(r"^[-–—]\s*\d+\s*[-–—]$")
HEADER_JUNK = {"Daily背单词", "Daily 背单词"}

# NFKC keeps some CJK Radicals Supplement code points untouched, but the PDF
# text layer uses them in place of the real characters.
RADICAL_FIX = {
    "\u2e81": "厂", "\u2e85": "人", "\u2e9c": "日", "\u2e9d": "月",
    "\u2e9e": "死", "\u2e9f": "母", "\u2ea3": "火", "\u2ea7": "牛",
    "\u2ea8": "犬", "\u2ea9": "玉", "\u2eab": "目", "\u2eae": "竹",
    "\u2eb6": "羊", "\u2eb9": "老", "\u2ebc": "肉", "\u2ebe": "艹",
    "\u2ec1": "虎", "\u2ec2": "衣", "\u2ec3": "西", "\u2ec4": "西",
    "\u2ec7": "角", "\u2eca": "足", "\u2ed7": "雨", "\u2ed8": "青",
    "\u2edb": "风", "\u2edc": "飞", "\u2edd": "食", "\u2ede": "食",
    "\u2edf": "食", "\u2ee0": "食", "\u2ee1": "首", "\u2ee3": "骨",
    "\u2ee4": "鬼", "\u2ee6": "鸟",
}

COL_NUM_MAX = 80
COL_WORD_MIN = 80
COL_WORD_MAX = 230
COL_DEF_MIN = 230


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    for src, dst in RADICAL_FIX.items():
        text = text.replace(src, dst)
    return text.replace("\xa0", " ").strip()


def _page_lines(page) -> list[tuple[float, float, str]]:
    """Return (x0, y0, text) for every text line on the page."""
    items = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            text = normalize("".join(s["text"] for s in spans))
            if not text or text in HEADER_JUNK:
                continue
            x0, y0 = line["bbox"][0], line["bbox"][1]
            items.append((x0, y0, text))
    return items


def _split_columns(lines: list[tuple[float, float, str]]):
    nums, words, defs = [], [], []
    for x0, y0, text in lines:
        if NUM_RE.match(text) and x0 < COL_NUM_MAX:
            nums.append((y0, int(text)))
        elif COL_WORD_MIN <= x0 < COL_WORD_MAX:
            words.append((y0, text))
        elif x0 >= COL_DEF_MIN:
            defs.append((y0, text))
    nums.sort()
    words.sort()
    defs.sort()
    return nums, words, defs


def _segment_defs(words, defs):
    """Split the ordered definition lines into one contiguous segment per word.

    Dynamic programming keeps the segments in order and matches each segment's
    vertical center to its word line, which is how the PDF lays entries out.
    An empty segment costs a fixed penalty so a missing definition stays empty
    instead of shifting the following entries.
    """
    k, n = len(words), len(defs)
    if not n:
        return {}
    empty_cost = 22.0
    inf = float("inf")
    dp = [[inf] * (n + 1) for _ in range(k + 1)]
    choice = [[None] * (n + 1) for _ in range(k + 1)]
    dp[0][0] = 0
    for i in range(k):
        wy = words[i][0]
        for j in range(n + 1):
            if dp[i][j] == inf:
                continue
            cost = dp[i][j] + empty_cost
            if cost < dp[i + 1][j]:
                dp[i + 1][j] = cost
                choice[i + 1][j] = (j, j)
            for e in range(j + 1, n + 1):
                center = (defs[j][0] + defs[e - 1][0]) / 2
                cost = dp[i][j] + abs(center - wy)
                if cost < dp[i + 1][e]:
                    dp[i + 1][e] = cost
                    choice[i + 1][e] = (j, e)
    if dp[k][n] == inf:
        return {}
    ranges: dict[int, list] = {}
    j = n
    for i in range(k, 0, -1):
        start, end = choice[i][j]
        if end > start:
            ranges[i - 1] = defs[start:end]
        j = start
    return ranges


def _clean_definition(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    # A part-of-speech token may leak into the middle of a line, e.g.
    # "……影响,v. 渗透," -> "……影响；渗透,"
    text = re.sub(
        r"[,，]\s*(phrase|abbr|prep|conj|pron|adj|adv|aux|num|int|vt|vi|ad|n|v|a)\.\s*",
        "；",
        text,
    )
    return text.strip("；; ")


def _needs_join(prev: str, nxt: str) -> bool:
    """True when a definition line is a wrapped fragment of the previous one."""
    if not prev:
        return False
    if prev.endswith((",", "，", "、", "(", "（")):
        return True
    if prev.count("(") + prev.count("（") > prev.count(")") + prev.count("）"):
        return True
    if len(nxt) <= 2 and not re.search(r"[，,。；;：:]", nxt):
        return True
    return False


def _parse_block(block: list[tuple[float, str]]) -> tuple[list[str], str, list[dict]]:
    """Split a definition block into (pos list, meaning text, per-pos senses)."""
    pos_list: list[str] = []
    segments: list[list[str]] = []
    for y, raw in block:
        text = _clean_definition(raw)
        if not text:
            continue
        m = POS_PREFIX_RE.match(text)
        if m and m.group(1).lower() in POS_WORDS:
            pos = f"{m.group(1).lower()}."
            pos_list.append(pos)
            segments.append([pos, m.group(2).strip()])
        elif segments:
            prev = segments[-1][1]
            if prev and _needs_join(prev, text):
                segments[-1][1] = prev + text
            else:
                segments[-1][1] = f"{prev}；{text}" if prev else text
        else:
            segments.append(["", text])
        prev_y = y
    cn = "；".join(s[1] for s in segments if s[1])
    senses = [{"pos": s[0], "cn": s[1]} for s in segments if s[1]]
    return pos_list, _clean_definition(cn), senses


def parse_pdf(path: str) -> dict:
    """Parse a vocabulary PDF into raw entries."""
    doc = pymupdf.open(path)
    list_no = None
    raw_entries: list[dict] = []
    problems: list[str] = []

    for page in doc:
        lines = _page_lines(page)
        for _, _, text in lines:
            m = LIST_HEADER_RE.match(text)
            if m and list_no is None:
                list_no = int(m.group(1))

        lines = [
            (x, y, t) for x, y, t in lines
            if not LIST_HEADER_RE.match(t) and not FOOTER_RE.match(t)
        ]
        nums, words, defs = _split_columns(lines)
        if not nums and not words:
            continue

        # pair seq numbers with word lines by vertical distance
        word_used = set()
        paired = []
        for ny, seq in nums:
            best_i, best_d = None, None
            for i, (wy, _w) in enumerate(words):
                if i in word_used:
                    continue
                d = abs(wy - ny)
                if best_d is None or d < best_d:
                    best_i, best_d = i, d
            if best_i is None or (best_d is not None and best_d > 20):
                raw_entries.append({
                    "seq": seq, "word": "", "pos": [], "cn": "", "ipa": "",
                    "senses": [],
                    "issues": [{"level": "error", "msg": "未解析到英文单词"}],
                })
                continue
            word_used.add(best_i)
            paired.append((seq, words[best_i][1], best_i))

        definitions = _segment_defs(words, defs)

        for seq, word, widx in paired:
            entry_lines = definitions.get(widx, [])
            pos_list, cn, senses = [], "", []
            if entry_lines:
                pos_list, cn, senses = _parse_block(entry_lines)
            raw_entries.append({
                "seq": seq,
                "word": normalize(word),
                "pos": pos_list,
                "cn": cn,
                "ipa": "",
                "senses": senses,
                "issues": [],
            })

    # keep PDF order, then sort by seq when it looks reliable
    if len(raw_entries) > 1 and all(e["seq"] for e in raw_entries):
        first = [e["seq"] for e in raw_entries[:3]]
        if first == sorted(first):
            raw_entries.sort(key=lambda e: e["seq"])

    # file level checks
    if not raw_entries:
        problems.append("未从 PDF 中提取到任何单词，请确认文件带有文本层（非扫描图片）")
    else:
        seqs = [e["seq"] for e in raw_entries if e["seq"]]
        seen, dup = set(), set()
        for s in seqs:
            if s in seen:
                dup.add(s)
            seen.add(s)
        for s in sorted(dup):
            for e in raw_entries:
                if e["seq"] == s:
                    e["issues"].append({"level": "error", "msg": f"序号 {s} 重复"})
        if seqs:
            missing = [n for n in range(1, max(seqs) + 1) if n not in seen]
            if missing:
                problems.append("序号不连续，缺少：" + "、".join(str(n) for n in missing[:20]))

    if list_no is None:
        m = re.search(r"list[\s_\-]*(\d+)", path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1], re.I)
        if m:
            list_no = int(m.group(1))

    return {"list_no": list_no, "entries": raw_entries, "problems": problems}


def validate_entry(entry: dict, existing: dict) -> None:
    """Append validation issues (word / Chinese meaning / duplicates) in place."""
    from .word_merge import norm_key

    word = entry["word"].strip()
    if not word:
        if not any(i["msg"] == "未解析到英文单词" for i in entry["issues"]):
            entry["issues"].append({"level": "error", "msg": "缺少单词"})
    elif not WORD_RE.match(word):
        entry["issues"].append({"level": "error", "msg": "不是有效的英文单词或词组"})

    if not CJK_RE.search(entry.get("cn", "")):
        entry["issues"].append({"level": "error", "msg": "缺少中文释义"})

    if not entry.get("pos"):
        entry["issues"].append({"level": "warn", "msg": "缺少词性"})

    found = existing.get(norm_key(word))
    if found and not any(i["msg"].startswith("库内已存在") for i in entry["issues"]):
        entry["issues"].append({
            "level": "warn",
            "msg": f"库内已存在（List {found['list_no']}）",
        })
        entry["existing_id"] = found["id"]
        entry["existing_list_no"] = found["list_no"]
