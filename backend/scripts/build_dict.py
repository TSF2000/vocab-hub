# -*- coding: utf-8 -*-
"""构建本地离线词典 backend/data/dict.db（ECDICT 全量 + CMUdict 音标补全）。

可重复执行：每次都会在临时文件里重建，成功后原子替换，不会留下半成品。

用法：
    python scripts/build_dict.py
    python scripts/build_dict.py --csv D:\\data\\ecdict.csv
    python scripts/build_dict.py --cmudict D:\\data\\cmudict.txt --no-cmudict

未提供 --csv 时按以下顺序获取：
    1. backend/data/ecdict.csv 缓存
    2. npmmirror 上的 ecdict npm 包（国内速度快）
    3. GitHub raw（较慢，作为兜底）

CMUdict 同理，未提供时尝试 npm 包 @stdlib/datasets-cmudict 并缓存到
backend/data/cmudict.txt；失败只告警，不影响主库构建。
"""
import argparse
import csv
import io
import json
import os
import re
import sqlite3
import sys
import tarfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config  # noqa: E402

ECDICT_NPM = "https://registry.npmmirror.com/ecdict/-/ecdict-0.0.4.tgz"
ECDICT_RAW = (
    "https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv"
)
CMUDICT_NPM = (
    "https://registry.npmmirror.com/@stdlib/datasets-cmudict/-/datasets-cmudict-0.2.3.tgz"
)
DEFAULT_CSV = os.path.join(config.DATA_DIR, "ecdict.csv")
DEFAULT_CMU = os.path.join(config.DATA_DIR, "cmudict.txt")
DEFAULT_OUT = os.path.join(config.DATA_DIR, "dict.db")

POS_NAMES = {
    "n": "n.", "v": "v.", "vt": "vt.", "vi": "vi.",
    "a": "adj.", "adj": "adj.", "ad": "adv.", "adv": "adv.",
    "prep": "prep.", "conj": "conj.", "pron": "pron.", "num": "num.",
    "int": "int.", "interj": "int.", "aux": "aux.", "art": "art.",
    "abbr": "abbr.", "phr": "phr.", "phrase": "phr.",
}
POS_LINE_RE = re.compile(r"^\s*([A-Za-z]{1,6})\.\s+")

ARPABET = {
    "AA": "ɑː", "AE": "æ", "AH": "ʌ", "AO": "ɔː", "AW": "aʊ", "AY": "aɪ",
    "EH": "e", "ER": "ɝ", "EY": "eɪ", "IH": "ɪ", "IY": "iː", "OW": "oʊ",
    "OY": "ɔɪ", "UH": "ʊ", "UW": "uː",
    "B": "b", "CH": "tʃ", "D": "d", "DH": "ð", "F": "f", "G": "ɡ",
    "HH": "h", "JH": "dʒ", "K": "k", "L": "l", "M": "m", "N": "n",
    "NG": "ŋ", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ", "T": "t",
    "TH": "θ", "V": "v", "W": "w", "Y": "j", "Z": "z", "ZH": "ʒ",
}
VOWEL_BASES = {"AA", "AE", "AH", "AO", "AW", "AY", "EH", "ER", "EY",
               "IH", "IY", "OW", "OY", "UH", "UW"}
ONSETS_2 = {
    "pl", "pr", "bl", "br", "tr", "dr", "kl", "kr", "ɡl", "ɡr", "fl", "fr",
    "θr", "ʃr", "sp", "st", "sk", "sm", "sn", "sl", "sw", "tw", "dw", "kw",
    "ɡw", "tʃ", "dʒ", "pj", "bj", "kj", "fj", "vj", "mj", "nj", "lj", "hj",
}
ONSETS_3 = {"spr", "str", "skr", "spl", "skl", "spj", "stj", "skj"}

DDL = """
CREATE TABLE dict_entries (
    id INTEGER PRIMARY KEY,
    headword TEXT NOT NULL,
    word TEXT NOT NULL,
    sw TEXT DEFAULT '',
    phonetic TEXT DEFAULT '',
    phonetic_source TEXT DEFAULT '',
    translation TEXT DEFAULT '',
    definition TEXT DEFAULT '',
    pos TEXT DEFAULT '[]',
    collins INTEGER DEFAULT 0,
    oxford INTEGER DEFAULT 0,
    tags TEXT DEFAULT '',
    bnc_rank INTEGER DEFAULT 0,
    frq_rank INTEGER DEFAULT 0,
    exchange TEXT DEFAULT '',
    source TEXT DEFAULT 'ecdict'
);
CREATE TABLE dict_forms (
    form TEXT NOT NULL,
    headword TEXT NOT NULL,
    kind TEXT DEFAULT '',
    PRIMARY KEY (form, headword)
) WITHOUT ROWID;
CREATE TABLE dict_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def log(msg: str) -> None:
    print(msg, flush=True)


def download(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(
        url, headers={"User-Agent": "vocab-hub/1.0 (dict builder)"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_from_npm(url: str, member: str) -> bytes:
    """下载 npm tgz 并取出指定成员（优先精确匹配，其次后缀匹配）。"""
    blob = download(url, timeout=180)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        target = None
        for info in tar.getmembers():
            if not info.isfile():
                continue
            if info.name == member or info.name.endswith("/" + member):
                target = info
                break
        if target is None:
            raise RuntimeError(f"压缩包中未找到 {member}")
        return tar.extractfile(target).read()


def ensure_ecdict_csv(path: str) -> str:
    if os.path.isfile(path) and os.path.getsize(path) > 1_000_000:
        log(f"[dict] 使用已有 ECDICT：{path}")
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    log("[dict] 下载 ECDICT（npmmirror）…")
    try:
        data = fetch_from_npm(ECDICT_NPM, "assets/ecdict.csv")
    except Exception as exc:  # noqa: BLE001 - 回退到 GitHub
        log(f"[dict] npmmirror 获取失败（{type(exc).__name__}: {exc}），改用 GitHub raw…")
        data = download(ECDICT_RAW, timeout=600)
    with open(path, "wb") as fh:
        fh.write(data)
    log(f"[dict] ECDICT 已保存：{path}（{len(data) / 1e6:.1f} MB）")
    return path


def ensure_cmudict(path: str) -> str | None:
    if os.path.isfile(path) and os.path.getsize(path) > 100_000:
        log(f"[dict] 使用已有 CMUdict：{path}")
        return path
    log("[dict] 下载 CMUdict（npmmirror）…")
    try:
        data = fetch_from_npm(CMUDICT_NPM, "data/dict.txt")
    except Exception as exc:  # noqa: BLE001 - 音标补全失败不阻塞主库
        log(f"[dict] CMUdict 获取失败，跳过音标补全：{type(exc).__name__}: {exc}")
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    log(f"[dict] CMUdict 已保存：{path}（{len(data) / 1e6:.1f} MB）")
    return path


def normalize_ipa(raw: str) -> str:
    """ECDICT 音标 -> 统一的 /.../ 形式。"""
    text = (raw or "").strip()
    if not text:
        return ""
    text = text.strip("/[]")
    text = text.replace("'", "ˈ").replace(",", "ˌ").replace(":", "ː")
    text = text.replace("\u04d9", "ə").replace("\u0259", "ə")
    text = re.sub(r"\s+", " ", text).strip()
    if not text or not re.search(r"[a-zæɑɒɔəɜɛɪʊʌθðʃʒŋɡɹɾˈˌː]", text, re.I):
        return ""
    return f"/{text}/"


def parse_translation(raw: str) -> tuple[str, list[str]]:
    """把字面量 \\n 换成真实换行，并从每行前缀解析词性。"""
    text = (raw or "").replace("\\r", "").replace("\\n", "\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    pos: list[str] = []
    for line in lines:
        match = POS_LINE_RE.match(line)
        if not match:
            continue
        label = POS_NAMES.get(match.group(1).lower())
        if label and label not in pos:
            pos.append(label)
    return "\n".join(lines), pos


def load_cmudict(path: str | None) -> dict[str, str]:
    """读取 CMUdict，优先保留不带 (1) 的主读音。"""
    result: dict[str, str] = {}
    if not path or not os.path.isfile(path):
        return result
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith(";;;"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            word = parts[0].lower()
            if "(" in word:  # 备用读音
                continue
            ipa = arpabet_to_ipa(parts[1:])
            if ipa:
                result.setdefault(word, ipa)
    log(f"[dict] CMUdict 可用读音：{len(result)}")
    return result


def arpabet_to_ipa(phones: list[str]) -> str:
    """ARPAbet -> IPA，并用轻量音节切分放置重音符号。"""
    symbols: list[str] = []
    stresses: list[int] = []
    vowel_at: list[int] = []
    for phone in phones:
        match = re.match(r"^([A-Z]+)(\d)?$", phone.upper())
        if not match:
            continue
        base, stress = match.group(1), int(match.group(2) or 0)
        symbol = ARPABET.get(base)
        if not symbol:
            continue
        if base == "AH" and stress == 0:
            symbol = "ə"
        elif base == "ER" and stress == 0:
            symbol = "ɚ"
        elif base == "ER":
            symbol = "ɝ"
        symbols.append(symbol)
        stresses.append(stress)
        if base in VOWEL_BASES:
            vowel_at.append(len(symbols) - 1)
    if not symbols:
        return ""

    marks: dict[int, str] = {}
    previous_vowel = -1
    for vi in vowel_at:
        stress = stresses[vi]
        if stress in (1, 2):
            start = vi
            # 最多向前取 3 个辅音作为音节首，取最长合法 onset
            for size in (3, 2, 1):
                candidate = vi - size
                if candidate <= previous_vowel:
                    continue
                cluster = "".join(symbols[candidate:vi])
                if (
                    (size == 1)
                    or (size == 2 and cluster in ONSETS_2)
                    or (size == 3 and cluster in ONSETS_3)
                ):
                    start = candidate
                    break
            marks[start] = "ˈ" if stress == 1 else "ˌ"
        previous_vowel = vi

    out: list[str] = []
    for i, symbol in enumerate(symbols):
        if i in marks:
            out.append(marks[i])
        out.append(symbol)
    return "/" + "".join(out) + "/"


def to_int(value: str) -> int:
    value = (value or "").strip()
    return int(value) if value.isdigit() else 0


def squashed(word: str) -> str:
    return "".join(ch for ch in word if ch.isalnum()).lower()


def build(csv_path: str, cmu_path: str | None, out_path: str) -> dict:
    cmu = load_cmudict(cmu_path)
    tmp_path = out_path + ".tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    conn = sqlite3.connect(tmp_path)
    conn.executescript(
        "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=MEMORY;"
    )
    conn.executescript(DDL)

    started = time.perf_counter()
    parsed = 0
    ipa_from_cmu = 0
    forms: list[tuple[str, str, str]] = []
    batch: list[tuple] = []

    def flush() -> None:
        if not batch:
            return
        conn.executemany(
            "INSERT INTO dict_entries (id,headword,word,sw,phonetic,phonetic_source,"
            "translation,definition,pos,collins,oxford,tags,bnc_rank,frq_rank,exchange) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            batch,
        )
        batch.clear()

    with open(csv_path, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            word = (row.get("word") or "").strip()
            if not word:
                continue
            parsed += 1
            headword = word.lower()
            translation, pos = parse_translation(row.get("translation"))
            ipa = normalize_ipa(row.get("phonetic"))
            ipa_source = "ecdict" if ipa else ""
            if not ipa and cmu:
                ipa = cmu.get(headword, "")
                ipa_source = "cmudict" if ipa else ""
                if ipa:
                    ipa_from_cmu += 1
            exchange = (row.get("exchange") or "").strip()
            batch.append(
                (
                    parsed,
                    headword,
                    word,
                    squashed(word),
                    ipa,
                    ipa_source,
                    translation,
                    (row.get("definition") or "").replace("\\n", "\n").strip(),
                    json.dumps(pos, ensure_ascii=False),
                    to_int(row.get("collins")),
                    to_int(row.get("oxford")),
                    (row.get("tag") or "").strip(),
                    to_int(row.get("bnc")),
                    to_int(row.get("frq")),
                    exchange,
                )
            )
            if exchange:
                for part in exchange.split("/"):
                    if ":" not in part:
                        continue
                    kind, value = part.split(":", 1)
                    value = value.strip().lower()
                    if value and value != headword:
                        forms.append((value, headword, kind.strip()))
            if len(batch) >= 20000:
                flush()
                log(f"[dict] 已读取 {parsed:,} 条…")
    flush()
    log(f"[dict] ECDICT 解析完成：{parsed:,} 条，CMUdict 补音标 {ipa_from_cmu:,} 条")

    step = time.perf_counter()
    conn.execute("CREATE UNIQUE INDEX ux_dict_headword ON dict_entries(headword)")
    conn.execute("CREATE INDEX ix_dict_sw ON dict_entries(sw)")
    conn.execute("CREATE INDEX ix_dict_frq ON dict_entries(frq_rank)")
    conn.executemany(
        "INSERT OR IGNORE INTO dict_forms (form, headword, kind) VALUES (?,?,?)", forms
    )
    form_count = conn.execute("SELECT count(*) FROM dict_forms").fetchone()[0]
    log(f"[dict] 索引与词形表完成（{form_count:,} 条词形，{time.perf_counter() - step:.1f}s）")

    step = time.perf_counter()
    conn.execute(
        "CREATE VIRTUAL TABLE dict_fts USING fts5("
        "headword, translation, content='dict_entries', content_rowid='id',"
        " tokenize='unicode61')"
    )
    conn.execute(
        "INSERT INTO dict_fts(rowid, headword, translation) "
        "SELECT id, headword, translation FROM dict_entries"
    )
    conn.execute("INSERT INTO dict_fts(dict_fts) VALUES('optimize')")
    log(f"[dict] FTS5 索引完成（{time.perf_counter() - step:.1f}s）")

    meta = {
        "dataset": "ECDICT" + (" + CMUdict" if cmu else ""),
        "entries": str(parsed),
        "forms": str(form_count),
        "ipa_from_cmudict": str(ipa_from_cmu),
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "schema_version": "1",
    }
    conn.executemany(
        "INSERT OR REPLACE INTO dict_meta (key, value) VALUES (?,?)", meta.items()
    )
    conn.execute("ANALYZE")
    conn.commit()
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.close()

    elapsed = time.perf_counter() - started
    size_mb = os.path.getsize(tmp_path) / 1e6
    os.replace(tmp_path, out_path)
    log(f"[dict] 构建完成：{out_path}")
    log(f"[dict] 条目 {parsed:,} · 体积 {size_mb:.1f} MB · 用时 {elapsed:.1f}s")
    return {"entries": parsed, "forms": form_count, "size_mb": size_mb, "seconds": elapsed}


def dict_ready(path: str) -> bool:
    """dict.db 已存在且包含词典条目。"""
    if not os.path.isfile(path) or os.path.getsize(path) < 1_000_000:
        return False
    try:
        with sqlite3.connect(f"file:{path.replace(os.sep, '/')}?mode=ro", uri=True) as conn:
            row = conn.execute(
                "SELECT value FROM dict_meta WHERE key = 'entries'"
            ).fetchone()
            return bool(row and str(row[0]).isdigit() and int(row[0]) > 0)
    except sqlite3.Error:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="构建本地 ECDICT 词典库")
    parser.add_argument("--csv", default=None, help="ECDICT CSV 路径（默认自动下载）")
    parser.add_argument("--cmudict", default=None, help="CMUdict dict.txt 路径")
    parser.add_argument("--no-cmudict", action="store_true", help="不使用 CMUdict 补音标")
    parser.add_argument("--out", default=DEFAULT_OUT, help="输出 dict.db 路径")
    parser.add_argument(
        "--if-missing",
        action="store_true",
        help="dict.db 已存在且有效时直接跳过（部署流程使用）",
    )
    args = parser.parse_args()

    if args.if_missing and dict_ready(args.out):
        log(f"[dict] 已存在有效词典库，跳过构建：{args.out}")
        return 0

    try:
        csv_path = args.csv or ensure_ecdict_csv(DEFAULT_CSV)
        cmu_path = None
        if not args.no_cmudict:
            cmu_path = args.cmudict or ensure_cmudict(DEFAULT_CMU)
        build(csv_path, cmu_path, args.out)
    except Exception as exc:  # noqa: BLE001 - 部署阶段给出可执行建议
        log(f"[dict] 构建失败（{type(exc).__name__}）：{exc}")
        log(
            "[dict] 可手动下载 ECDICT CSV（约 70 MB）后重试：\n"
            "       https://github.com/skywind3000/ECDICT/raw/master/ecdict.csv\n"
            f"       保存为 {DEFAULT_CSV}，再执行 python scripts/build_dict.py"
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
