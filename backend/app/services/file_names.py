# -*- coding: utf-8 -*-
"""目录名 / 文件名的归一化与校验。

目录与文件共用同一套规则：
- 归一化：NFKC → 连续空白折叠为一个空格 → 去首尾空白；
- 重名比较统一用 casefold，避免 SQLite（二进制比较）与 MySQL
  （utf8mb4_unicode_ci 不区分大小写）行为不一致。
"""
import os
import re
import unicodedata

DIR_NAME_MAX = 40
FILE_NAME_MAX = 120
FILE_STEM_MAX = 100

# Windows 不允许出现在文件名里的字符（Linux 上也一并禁止，保证两端一致）
_INVALID_CHARS = set('\\/:*?"<>|')
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")

# 与路由冲突的保留词（/api/files/{name} 会把这两段吃掉一部分请求）
_RESERVED_NAMES = {"dirs", "name-check"}

# Windows 设备名，带不带扩展名都不允许
_WINDOWS_RESERVED = (
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


class InvalidNameError(ValueError):
    """名称不合法；str(exc) 可直接作为接口 400 的提示。"""


def normalize_name(raw: str) -> str:
    """NFKC + 空白折叠 + 去首尾空白；不改大小写。"""
    value = unicodedata.normalize("NFKC", raw or "")
    return _WHITESPACE_RE.sub(" ", value).strip()


def name_key(raw: str) -> str:
    """重名比较键：归一化后的大小写折叠形式。"""
    return normalize_name(raw).casefold()


def _check_common(value: str, label: str, max_len: int) -> None:
    if not value:
        raise InvalidNameError(f"{label}不能为空")
    if len(value) > max_len:
        raise InvalidNameError(f"{label}不能超过 {max_len} 个字符")
    if _CONTROL_RE.search(value):
        raise InvalidNameError(f"{label}不能包含控制字符")
    bad = sorted({ch for ch in value if ch in _INVALID_CHARS})
    if bad:
        raise InvalidNameError(f"{label}不能包含字符：{' '.join(bad)}")
    if value.startswith("."):
        raise InvalidNameError(f"{label}不能以 . 开头")
    if value.endswith("."):
        raise InvalidNameError(f"{label}不能以 . 结尾")
    if value.casefold() in _RESERVED_NAMES:
        raise InvalidNameError(f"{label}「{value}」为系统保留名称")


def validate_dir_name(raw: str) -> str:
    """校验目录名并返回归一化结果。"""
    value = normalize_name(raw)
    _check_common(value, "目录名", DIR_NAME_MAX)
    if value.upper() in _WINDOWS_RESERVED:
        raise InvalidNameError(f"目录名「{value}」是系统保留名称")
    return value


def validate_file_name(raw: str) -> str:
    """校验文件名并返回归一化结果（不强制扩展名）。"""
    value = normalize_name(raw)
    _check_common(value, "文件名", FILE_NAME_MAX)
    stem, _ext = os.path.splitext(value)
    if not stem.strip():
        raise InvalidNameError("文件名缺少主体")
    if len(stem) > FILE_STEM_MAX:
        raise InvalidNameError(f"文件名主体不能超过 {FILE_STEM_MAX} 个字符")
    if stem.strip().upper() in _WINDOWS_RESERVED:
        raise InvalidNameError(f"文件名「{stem}」是系统保留名称")
    return value


def pdf_name(raw: str) -> str:
    """导入用：补 .pdf 并做完整校验。"""
    value = normalize_name(raw) or "import.pdf"
    if not value.lower().endswith(".pdf"):
        value += ".pdf"
    return validate_file_name(value)


def suggest_file_name(name: str, taken: set[str], limit: int = 50) -> str:
    """在 taken（casefold 后的名字集合）外找一个 `名字 (2).pdf` 形式的可用名。"""
    stem, ext = os.path.splitext(name)
    taken_keys = {name_key(item) for item in taken}
    candidate = name
    for index in range(2, limit + 2):
        candidate = f"{stem} ({index}){ext}"
        if name_key(candidate) not in taken_keys:
            return candidate
    return f"{stem} ({limit + 2}){ext}"
