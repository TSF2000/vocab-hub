# -*- coding: utf-8 -*-
"""Database CRUD operations."""
import json
import os
import re
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from .models import (
    Assignment,
    AssignmentItem,
    FileDir,
    SourceFile,
    Word,
    WordList,
    WordMark,
    WordSource,
)
from .timeutil import future_str, now_str


def _due_after_minutes(minutes: int) -> str:
    return future_str(minutes=minutes)


def parse_pos(pos_str: str) -> list:
    try:
        return json.loads(pos_str) if pos_str else []
    except (json.JSONDecodeError, TypeError):
        return []


def empty_roots_data() -> dict:
    return {"parts": [], "explanation": "", "kin": [], "source": ""}


def parse_roots_data(raw) -> dict:
    if isinstance(raw, dict):
        data = dict(raw)
    elif isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return empty_roots_data()
        if not isinstance(data, dict):
            return empty_roots_data()
    else:
        return empty_roots_data()

    parts = [
        part
        for part in (data.get("parts") or [])
        if isinstance(part, dict) and (part.get("text") or "").strip()
    ]
    kin = data.get("kin") or []
    if isinstance(kin, str):
        kin = [item for item in re.split(r"[,，;；\s]+", kin) if item]
    elif not isinstance(kin, list):
        kin = []
    return {
        "parts": parts,
        "explanation": str(data.get("explanation") or ""),
        "kin": [str(item).strip() for item in kin if str(item).strip()],
        "source": str(data.get("source") or ""),
    }


def has_roots_data(word: Word) -> bool:
    return bool(parse_roots_data(word.roots_data).get("parts"))


def get_word(db: Session, word_id: int) -> Optional[Word]:
    return (
        db.query(Word)
        .filter(Word.id == word_id, Word.deleted_at == "")
        .first()
    )


def get_word_by_list_and_word(db: Session, list_no: int, word: str) -> Optional[Word]:
    return (
        db.query(Word)
        .filter(Word.list_no == list_no, Word.word == word, Word.deleted_at == "")
        .first()
    )


def list_words(
    db: Session,
    list_nos: Optional[list[int]] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    dedup: bool = False,
    letter: Optional[str] = None,
    sources: Optional[list[str]] = None,
    examples: Optional[str] = None,
    exclude_familiar: bool = False,
    roots: Optional[str] = None,
    user_id: Optional[int] = None,
) -> tuple[list[Word], int]:
    q = db.query(Word).filter(Word.deleted_at == "")

    if list_nos:
        q = q.filter(Word.list_no.in_(list_nos))

    if exclude_familiar and user_id is not None:
        familiar_ids = db.query(WordMark.word_id).filter(
            WordMark.kind == "familiar", WordMark.user_id == user_id
        )
        q = q.filter(Word.id.notin_(familiar_ids))

    if sources:
        q = q.filter(Word.source.in_(sources))

    if examples == "has":
        q = q.filter(Word.example_en.isnot(None), Word.example_en != "")
    elif examples == "none":
        q = q.filter(or_(Word.example_en == "", Word.example_en.is_(None)))

    if letter:
        q = q.filter(func.lower(Word.word).like(f"{letter.lower()}%"))

    if search:
        kw = f"%{search}%"
        q = q.filter(or_(Word.word.like(kw), Word.cn.like(kw)))

    # Roots presence can't be expressed in SQL portably without JSON functions,
    # so filter the already-filtered set in Python. At current scale (hundreds of
    # words) this is fine and keeps the same structured-roots criterion as the stats.
    if roots in ("has", "none"):
        want = roots == "has"
        rows = q.order_by(Word.list_no, Word.id).all()
        rows = [w for w in rows if has_roots_data(w) == want]
        if dedup:
            seen: set[str] = set()
            deduped: list[Word] = []
            for w in rows:
                key = (w.word or "").lower()
                if key in seen:
                    continue
                seen.add(key)
                deduped.append(w)
            rows = deduped
        total = len(rows)
        start = (page - 1) * page_size
        items = rows[start : start + page_size]
        return items, total

    total = q.count()

    if dedup:
        # group by word, take the smallest id per word
        sub = (
            db.query(func.min(Word.id).label("min_id"))
            .group_by(Word.word)
            .subquery()
        )
        q = q.join(sub, Word.id == sub.c.min_id)
        total = q.count()

    items = q.order_by(Word.list_no, Word.id).offset((page - 1) * page_size).limit(page_size).all()
    return items, total


def get_lists(db: Session) -> list[dict]:
    rows = (
        db.query(Word.list_no, func.count(Word.id))
        .filter(Word.deleted_at == "")
        .group_by(Word.list_no)
        .order_by(Word.list_no)
        .all()
    )

    return [{"list_no": r[0], "count": r[1]} for r in rows]


def upsert_word(db: Session, data: dict) -> Word:
    """Insert or update a word by (list_no, word)."""
    existing = get_word_by_list_and_word(db, data["list_no"], data["word"])
    pos_json = json.dumps(data.get("pos", []), ensure_ascii=False)
    if existing:
        if data.get("seq") is not None:
            existing.seq = data["seq"]
        existing.ipa = data.get("ipa", "")
        existing.pos = pos_json
        existing.cn = data.get("cn", "")
        existing.roots = data.get("roots", "")
        if data.get("roots_data") is not None:
            existing.roots_data = json.dumps(
                data.get("roots_data") or {}, ensure_ascii=False
            )
        existing.kin = data.get("kin", "")
        existing.example_en = data.get("example_en", "")
        existing.example_zh = data.get("example_zh", "")
        existing.example_hw = data.get("example_hw", "")
        db.commit()
        db.refresh(existing)
        return existing
    w = Word(
        list_no=data["list_no"],
        seq=data.get("seq") or 0,
        word=data["word"],
        ipa=data.get("ipa", ""),
        pos=pos_json,
        cn=data.get("cn", ""),
        roots=data.get("roots", ""),
        roots_data=json.dumps(data.get("roots_data") or {}, ensure_ascii=False),
        kin=data.get("kin", ""),
        example_en=data.get("example_en", ""),
        example_zh=data.get("example_zh", ""),
        example_hw=data.get("example_hw", ""),
    )
    db.add(w)
    db.commit()
    db.refresh(w)
    return w


def get_words_by_lists(
    db: Session,
    list_nos: Optional[list[int]] = None,
    sources: Optional[list[str]] = None,
) -> list[Word]:
    """Get all words for quiz generation (no pagination)."""
    q = db.query(Word).filter(Word.deleted_at == "")
    if list_nos:
        q = q.filter(Word.list_no.in_(list_nos))
    if sources:
        q = q.filter(Word.source.in_(sources))
    return q.order_by(Word.list_no, Word.id).all()


def list_sources(db: Session) -> list[dict]:
    """Group words by source file for the study/practice filters."""
    rows = (
        db.query(Word.source, func.count(Word.id), func.min(Word.list_no))
        .filter(Word.deleted_at == "")
        .group_by(Word.source)
        .all()
    )
    items = [
        {"source": r[0] or "", "count": r[1], "list_no": r[2] or 0}
        for r in rows
    ]
    items.sort(key=lambda x: (x["list_no"], x["source"]))
    return items


def source_files_by_name(db: Session) -> dict[str, SourceFile]:
    """Registered material files keyed by file name."""
    return {row.name: row for row in db.query(SourceFile).all()}


def upsert_source_file(
    db: Session,
    name: str,
    size: int = 0,
    list_no: int = 0,
    user_id: int = 0,
    user_name: str = "",
    dir_id: Optional[int] = None,
) -> SourceFile | None:
    """Register a material file once; repeated calls only refresh metadata.

    `dir_id=None` 表示不动目录（既有调用方不会把文件误挪回未分类）。
    """
    name = (name or "").strip()
    if not name:
        return None
    ext = os.path.splitext(name)[1].lstrip(".").lower()
    row = db.query(SourceFile).filter(SourceFile.name == name).first()
    if row is None:
        row = SourceFile(
            name=name,
            ext=ext,
            size=size or 0,
            list_no=list_no or 0,
            dir_id=dir_id or 0,
            imported_by=user_id or 0,
            imported_by_name=user_name or "",
            created_at=now_str(),
        )
        db.add(row)
        return row
    row.ext = ext
    row.size = size or 0
    if list_no:
        row.list_no = list_no
    if dir_id is not None:
        row.dir_id = dir_id
    if user_id:
        row.imported_by = user_id
        row.imported_by_name = user_name or ""
    return row


def delete_source_file(db: Session, name: str) -> None:
    db.query(SourceFile).filter(SourceFile.name == name).delete(
        synchronize_session=False
    )


def get_source_file(db: Session, name: str) -> SourceFile | None:
    return db.query(SourceFile).filter(SourceFile.name == name).first()


def source_file_by_name_key(db: Session, name: str, exclude_name: str = "") -> SourceFile | None:
    """大小写不敏感地按文件名查记录（MySQL/SQLite 行为一致）。"""
    from .services.file_names import name_key

    q = db.query(SourceFile).filter(func.lower(SourceFile.name) == name_key(name))
    if exclude_name:
        q = q.filter(SourceFile.name != exclude_name)
    return q.first()


def source_name_in_use(db: Session, name: str) -> bool:
    """目标文件名是否已被历史词源引用（含软删词，避免来源混淆）。"""
    if not name:
        return False
    if db.query(Word.id).filter(Word.source == name).first():
        return True
    if db.query(WordSource.id).filter(WordSource.source == name).first():
        return True
    return db.query(WordList.id).filter(WordList.source == name).first() is not None


def rename_source_references(db: Session, old: str, new: str) -> dict[str, int]:
    """文件改名时同步三张表的 source，返回各表影响行数。"""
    if not old or not new or old == new:
        return {"words": 0, "word_sources": 0, "word_lists": 0}
    words = (
        db.query(Word)
        .filter(Word.source == old)
        .update({Word.source: new}, synchronize_session=False)
    )
    sources = (
        db.query(WordSource)
        .filter(WordSource.source == old)
        .update({WordSource.source: new}, synchronize_session=False)
    )
    lists = (
        db.query(WordList)
        .filter(WordList.source == old)
        .update({WordList.source: new}, synchronize_session=False)
    )
    return {"words": words, "word_sources": sources, "word_lists": lists}


# ---- 资料目录（逻辑目录，磁盘仍平铺） ----

def list_file_dirs(db: Session) -> list[FileDir]:
    return db.query(FileDir).order_by(FileDir.id).all()


def get_file_dir(db: Session, dir_id: int) -> FileDir | None:
    if not dir_id:
        return None
    return db.query(FileDir).filter(FileDir.id == dir_id).first()


def file_dir_by_name_key(db: Session, name: str, exclude_id: int = 0) -> FileDir | None:
    from .services.file_names import name_key

    q = db.query(FileDir).filter(func.lower(FileDir.name) == name_key(name))
    if exclude_id:
        q = q.filter(FileDir.id != exclude_id)
    return q.first()


def create_file_dir(
    db: Session, name: str, user_id: int = 0, user_name: str = ""
) -> FileDir:
    row = FileDir(
        name=name,
        created_by=user_id or 0,
        created_by_name=user_name or "",
        created_at=now_str(),
    )
    db.add(row)
    return row


def source_files_in_dir(db: Session, dir_id: int) -> list[SourceFile]:
    return db.query(SourceFile).filter(SourceFile.dir_id == dir_id).all()


def move_orphan_files_out(db: Session, dir_id: int) -> int:
    """目录删除前把指向它的记录（文件已不在磁盘）挪回未分类。"""
    return (
        db.query(SourceFile)
        .filter(SourceFile.dir_id == dir_id)
        .update({SourceFile.dir_id: 0}, synchronize_session=False)
    )


def _ensure_word_list(db: Session, source: str, list_no: int) -> None:
    """Make sure a manually added word has a word list to belong to."""
    exists = (
        db.query(WordList.id)
        .filter(WordList.source == source, WordList.list_no == list_no)
        .first()
    )
    if exists:
        return
    label = "手动添加" if not source else source.rsplit(".", 1)[0]
    db.add(
        WordList(
            title=f"List {list_no} · {label}",
            curriculum_name=label,
            list_no=list_no,
            source=source,
            created_at=now_str(),
        )
    )


def create_word(db: Session, data: dict) -> Word:
    from .services.word_merge import norm_key as merge_key, split_by_pos

    list_no = db.query(func.max(Word.list_no)).scalar() or 1
    max_seq = db.query(func.max(Word.seq)).filter(Word.list_no == list_no).scalar() or 0
    w = Word(
        list_no=list_no,
        seq=max_seq + 1,
        word=data["word"].strip(),
        norm_key=merge_key(data["word"]),
        ipa=data.get("ipa", ""),
        pos=json.dumps(data.get("pos", []), ensure_ascii=False),
        cn=data.get("cn", ""),
        senses_data=json.dumps(
            split_by_pos(data.get("cn", ""), data.get("pos") or []), ensure_ascii=False
        ),
        roots=data.get("roots", ""),
        roots_data=json.dumps(data.get("roots_data") or {}, ensure_ascii=False),
        kin=data.get("kin", ""),
        example_en=data.get("example_en", ""),
        example_zh=data.get("example_zh", ""),
        example_hw=data.get("example_hw", "") or data["word"].strip(),
    )
    db.add(w)
    _ensure_word_list(db, "", list_no)
    db.commit()
    db.refresh(w)
    return w


def update_word(db: Session, word: Word, data: dict) -> Word:
    from .services.word_merge import norm_key as merge_key, split_by_pos

    word.word = data["word"].strip()
    word.norm_key = merge_key(word.word)
    word.ipa = data.get("ipa", "")
    word.pos = json.dumps(data.get("pos", []), ensure_ascii=False)
    word.cn = data.get("cn", "")
    word.senses_data = json.dumps(
        split_by_pos(word.cn, data.get("pos") or []), ensure_ascii=False
    )
    word.roots = data.get("roots", "")
    if data.get("roots_data") is not None:
        word.roots_data = json.dumps(data.get("roots_data") or {}, ensure_ascii=False)
    word.kin = data.get("kin", "")
    word.example_en = data.get("example_en", "")
    word.example_zh = data.get("example_zh", "")
    word.example_hw = data.get("example_hw", "") or word.word
    db.commit()
    db.refresh(word)
    return word


def delete_word(db: Session, word: Word) -> None:
    stamp = now_str()
    db.query(WordMark).filter(WordMark.word_id == word.id).delete()
    word.deleted_at = stamp
    db.commit()


def delete_words(db: Session, ids: list[int]) -> int:
    if not ids:
        return 0
    stamp = now_str()
    db.query(WordMark).filter(WordMark.word_id.in_(ids)).delete(synchronize_session=False)
    count = (
        db.query(Word)
        .filter(Word.id.in_(ids), Word.deleted_at == "")
        .update({Word.deleted_at: stamp}, synchronize_session=False)
    )
    db.commit()
    return count


def word_ids_in_open_assignments(db: Session, ids: list[int]) -> list[int]:
    if not ids:
        return []
    rows = (
        db.query(func.distinct(AssignmentItem.word_id))
        .join(Assignment, Assignment.id == AssignmentItem.assignment_id)
        .filter(
            AssignmentItem.word_id.in_(ids),
            Assignment.status.in_(("assigned", "in_progress")),
        )
        .all()
    )
    return [row[0] for row in rows]


def word_ids_by_source(db: Session, source: str) -> list[int]:
    rows = (
        db.query(Word.id)
        .filter(Word.source == source, Word.deleted_at == "")
        .all()
    )
    return [r[0] for r in rows]


def words_by_ids(db: Session, ids: list[int], limit: int = 20) -> list[Word]:
    if not ids:
        return []
    return (
        db.query(Word)
        .filter(Word.id.in_(ids), Word.deleted_at == "")
        .order_by(Word.id)
        .limit(limit)
        .all()
    )


def _filtered_words_query(
    db: Session,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
):
    q = db.query(Word).filter(Word.deleted_at == "")
    if sources:
        q = q.filter(Word.source.in_(sources))
    if letter:
        q = q.filter(func.lower(Word.word).like(f"{letter.lower()}%"))
    if search:
        kw = f"%{search}%"
        q = q.filter(or_(Word.word.like(kw), Word.cn.like(kw)))
    return q


def words_by_filters(
    db: Session,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
    after_id: int = 0,
    limit: int = 20,
) -> list[Word]:
    q = _filtered_words_query(db, search, sources, letter)
    if after_id:
        q = q.filter(Word.id > after_id)
    return q.order_by(Word.id).limit(limit).all()


def count_by_filters(
    db: Session,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
) -> int:
    return _filtered_words_query(db, search, sources, letter).count()


def word_names_by_filters(
    db: Session,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
    after_id: int = 0,
    limit: int = 1000,
) -> list[tuple[int, str]]:
    """轻量分页，只取 id/word，供文件级音频统计与筛选。"""
    q = _filtered_words_query(db, search, sources, letter).with_entities(
        Word.id, Word.word
    )
    if after_id:
        q = q.filter(Word.id > after_id)
    return [(row[0], row[1]) for row in q.order_by(Word.id).limit(limit).all()]


def example_stats(
    db: Session,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
) -> dict:
    """Counts for the has/has-not example quick filter."""
    base = _filtered_words_query(db, search, sources, letter)
    total = base.count()
    with_example = base.filter(
        Word.example_en.isnot(None), Word.example_en != ""
    ).count()
    return {
        "total": total,
        "with_example": with_example,
        "missing": total - with_example,
    }


def roots_stats(
    db: Session,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
) -> dict:
    """Counts for the structured roots coverage."""
    rows = _filtered_words_query(db, search, sources, letter).all()
    total = len(rows)
    with_roots = sum(1 for word in rows if has_roots_data(word))
    return {"total": total, "with_roots": with_roots, "missing": total - with_roots}


def words_missing_roots(
    db: Session,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
    after_id: int = 0,
    limit: int = 20,
) -> list[Word]:
    q = _filtered_words_query(db, search, sources, letter)
    if after_id:
        q = q.filter(Word.id > after_id)
    picked: list[Word] = []
    for word in q.order_by(Word.id).all():
        if has_roots_data(word):
            continue
        picked.append(word)
        if len(picked) >= limit:
            break
    return picked


def clear_example(db: Session, word_id: int) -> bool:
    word = db.get(Word, word_id)
    if not word:
        return False
    word.example_en = ""
    word.example_zh = ""
    word.example_hw = ""
    db.commit()
    return True


def _missing_examples_query(
    db: Session,
    ids: Optional[list[int]] = None,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
):
    q = db.query(Word).filter(
        Word.deleted_at == "",
        or_(Word.example_en == "", Word.example_en.is_(None)),
    )

    if ids:
        q = q.filter(Word.id.in_(ids))
    if sources:
        q = q.filter(Word.source.in_(sources))
    if letter:
        q = q.filter(func.lower(Word.word).like(f"{letter.lower()}%"))
    if search:
        kw = f"%{search}%"
        q = q.filter(or_(Word.word.like(kw), Word.cn.like(kw)))
    return q


def words_missing_examples(
    db: Session,
    ids: Optional[list[int]] = None,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
    limit: int = 20,
    after_id: int = 0,
) -> list[Word]:
    q = _missing_examples_query(db, ids, search, sources, letter)
    if after_id:
        q = q.filter(Word.id > after_id)
    return q.order_by(Word.id).limit(limit).all()


def count_missing_examples(
    db: Session,
    ids: Optional[list[int]] = None,
    search: Optional[str] = None,
    sources: Optional[list[str]] = None,
    letter: Optional[str] = None,
) -> int:
    return _missing_examples_query(db, ids, search, sources, letter).count()


def get_word_by_word(db: Session, word: str) -> Optional[Word]:
    """Find any existing word (case-insensitive), preferring the smallest list number."""
    return (
        db.query(Word)
        .filter(func.lower(Word.word) == word.strip().lower(), Word.deleted_at == "")
        .order_by(Word.list_no, Word.id)
        .first()
    )


def word_index(db: Session) -> dict[str, dict]:
    """Map lowercase word -> {id, list_no} for duplicate detection."""
    index: dict[str, dict] = {}
    rows = (
        db.query(Word.id, Word.word, Word.list_no)
        .filter(Word.deleted_at == "")
        .order_by(Word.list_no, Word.id)
        .all()
    )

    for word_id, word, list_no in rows:
        key = (word or "").strip().lower()
        if key and key not in index:
            index[key] = {"id": word_id, "list_no": list_no}
    return index


def word_merge_index(db: Session) -> dict[str, dict]:
    """Map L1 norm_key -> full existing fields used by merge-on-write.

    Matching is done in Python (not SQL) because the table collation is
    case- and accent-insensitive, which would be looser than the L1 rule.
    """
    from .services.word_merge import norm_key as merge_key

    index: dict[str, dict] = {}
    rows = (
        db.query(
            Word.id,
            Word.word,
            Word.list_no,
            Word.seq,
            Word.ipa,
            Word.pos,
            Word.cn,
            Word.senses_data,
            Word.source,
        )
        .filter(Word.deleted_at == "")
        .order_by(Word.list_no, Word.id)
        .all()
    )

    for word_id, word, list_no, seq, ipa, pos_json, cn, senses_json, source in rows:
        key = merge_key(word)
        if not key or key in index:
            continue
        try:
            pos_list = json.loads(pos_json or "[]")
            if not isinstance(pos_list, list):
                pos_list = []
        except (json.JSONDecodeError, TypeError):
            pos_list = []
        try:
            senses = json.loads(senses_json or "[]")
            if not isinstance(senses, list):
                senses = []
        except (json.JSONDecodeError, TypeError):
            senses = []
        index[key] = {
            "id": word_id,
            "word": word,
            "list_no": list_no,
            "seq": seq or 0,
            "ipa": ipa or "",
            "pos": pos_list,
            "cn": cn or "",
            "senses": senses,
            "source": source or "",
        }
    return index


def next_list_no(db: Session) -> int:
    return (db.query(func.max(Word.list_no)).scalar() or 0) + 1


def create_import_word(db: Session, list_no: int, data: dict, source: str) -> Word:
    from .services.word_merge import norm_key as merge_key

    w = Word(
        list_no=list_no,
        seq=data.get("seq") or 0,
        word=data["word"].strip(),
        norm_key=merge_key(data["word"]),
        ipa=data.get("ipa", ""),
        pos=json.dumps(data.get("pos", []), ensure_ascii=False),
        cn=data.get("cn", ""),
        senses_data=json.dumps(data.get("senses") or [], ensure_ascii=False),
        roots=data.get("roots", ""),
        roots_data=json.dumps(data.get("roots_data") or {}, ensure_ascii=False),
        kin=data.get("kin", ""),
        example_en=data.get("example_en", ""),
        example_zh=data.get("example_zh", ""),
        example_hw=data.get("example_hw", "") or data["word"].strip(),
        source=source,
        created_at=now_str(),
    )
    db.add(w)
    return w


def overwrite_import_word(db: Session, word: Word, data: dict, source: str) -> Word:
    """显式 replace：覆盖释义结构，保留 list_no、主来源与例句/词根。"""
    from .services.word_merge import norm_key as merge_key, split_by_pos

    if data.get("seq"):
        word.seq = data["seq"]
    if data.get("ipa"):
        word.ipa = data["ipa"]
    if data.get("cn"):
        word.cn = data["cn"]
        senses = data.get("senses") or split_by_pos(
            data["cn"], data.get("pos") or []
        )
        word.senses_data = json.dumps(senses, ensure_ascii=False)
    if data.get("pos"):
        word.pos = json.dumps(data["pos"], ensure_ascii=False)
    word.norm_key = merge_key(word.word)
    return word


def record_word_source(
    db: Session,
    word: Word,
    source: str,
    list_no: int = 0,
    seq: int = 0,
) -> None:
    """记一条来源；唯一键 (word_id, source, seq) 保证重复导入幂等。"""
    source = (source or "").strip()
    if not source:
        return
    seq = seq or 0
    exists = (
        db.query(WordSource.id)
        .filter(
            WordSource.word_id == word.id,
            WordSource.source == source,
            WordSource.seq == seq,
        )
        .first()
    )
    if exists:
        return
    db.add(
        WordSource(
            word_id=word.id,
            source=source,
            list_no=list_no or word.list_no or 0,
            seq=seq,
            created_at=now_str(),
        )
    )


def _entry_senses(entry: dict) -> list[dict]:
    from .services.word_merge import senses_of

    return senses_of(
        {
            "cn": entry.get("cn") or "",
            "pos": entry.get("pos") or [],
            "senses": entry.get("senses"),
        }
    )


def _sense_count(senses: list[dict]) -> int:
    return sum(len(s.get("cn") or []) for s in senses)


def merge_import_word(
    db: Session,
    word: Word,
    data: dict,
    source: str,
    list_no: int = 0,
) -> bool:
    """把导入条目并入已有词条：义项追加去重，不覆盖人工内容。

    返回是否真的新增了义项；没有新增时不改写 cn，避免重排已有标点。
    """
    from .services.word_merge import merge_sense_groups, norm_pos, render_cn

    current = _entry_senses(
        {"cn": word.cn, "pos": json.loads(word.pos or "[]"), "senses": word.senses}
    )
    incoming = _entry_senses(data)
    merged, _notes = merge_sense_groups([current, incoming])
    added = _sense_count(merged) > _sense_count(current)
    if added:
        word.cn = render_cn(merged)
        word.senses_data = json.dumps(
            [{"pos": b["pos"], "cn": b["cn"]} for b in merged], ensure_ascii=False
        )
        poses = [norm_pos(p) for p in json.loads(word.pos or "[]")]
        poses = [p for p in poses if p]
        for sense in merged:
            pos = norm_pos(sense.get("pos"))
            if pos and pos not in poses:
                poses.append(pos)
        word.pos = json.dumps(poses, ensure_ascii=False)
    if not (word.ipa or "").strip() and (data.get("ipa") or "").strip():
        word.ipa = data["ipa"].strip()
    record_word_source(db, word, source, list_no, data.get("seq") or 0)
    return added


# ---------------------------------------------------------------- marks

def get_mark(db: Session, word_id: int, kind: str, user_id: int = 0) -> Optional[WordMark]:
    return (
        db.query(WordMark)
        .filter(
            WordMark.user_id == user_id,
            WordMark.word_id == word_id,
            WordMark.kind == kind,
        )
        .first()
    )


def add_mark(
    db: Session,
    word_id: int,
    kind: str,
    increment: bool = False,
    user_id: int = 0,
    commit: bool = True,
) -> WordMark:
    mark = get_mark(db, word_id, kind, user_id)
    stamp = now_str()
    if mark:
        if increment:
            mark.wrong_count = (mark.wrong_count or 0) + 1
        mark.last_at = stamp
        if kind == "wrong":
            mark.correct_streak = 0
            if increment or not mark.due_at:
                mark.due_at = _due_after_minutes(10)
    else:
        mark = WordMark(
            user_id=user_id,
            word_id=word_id,
            kind=kind,
            wrong_count=1 if increment else 0,
            due_at=_due_after_minutes(10) if (kind == "wrong" and increment) else (stamp if kind == "wrong" else ""),
            correct_streak=0,
            created_at=stamp,
            last_at=stamp,
        )
        db.add(mark)
    if commit:
        db.commit()
        db.refresh(mark)
    else:
        db.flush()
    return mark


def advance_wrong_mark(
    db: Session,
    word_id: int,
    user_id: int = 0,
    commit: bool = True,
) -> str:
    """A correct answer pushes the review date; two in a row remove the mark."""
    mark = get_mark(db, word_id, "wrong", user_id)
    if not mark:
        return ""
    streak = (mark.correct_streak or 0) + 1
    mark.last_at = now_str()
    if streak >= 2:
        db.delete(mark)
        if commit:
            db.commit()
        else:
            db.flush()
        return "removed"
    mark.correct_streak = streak
    days = (1, 3, 7)[min(streak, 3) - 1]
    mark.due_at = future_str(days=days)
    if commit:
        db.commit()
    else:
        db.flush()
    return "scheduled"


def due_wrong_ids(db: Session, user_id: int = 0) -> set[int]:
    stamp = now_str()
    rows = (
        db.query(WordMark.word_id)
        .filter(
            WordMark.user_id == user_id,
            WordMark.kind == "wrong",
            or_(WordMark.due_at == "", WordMark.due_at.is_(None), WordMark.due_at <= stamp),
        )
        .all()
    )
    return {row[0] for row in rows}


def remove_mark(db: Session, word_id: int, kind: str, user_id: int = 0) -> bool:
    mark = get_mark(db, word_id, kind, user_id)
    if not mark:
        return False
    db.delete(mark)
    db.commit()
    return True


def clear_marks(db: Session, kind: str, user_id: int = 0) -> int:
    count = (
        db.query(WordMark)
        .filter(WordMark.kind == kind, WordMark.user_id == user_id)
        .delete()
    )
    db.commit()
    return count


def list_marks(db: Session, kind: str, user_id: int = 0) -> list[tuple[WordMark, Word]]:
    return (
        db.query(WordMark, Word)
        .join(Word, Word.id == WordMark.word_id)
        .filter(WordMark.kind == kind, WordMark.user_id == user_id)
        .order_by(WordMark.last_at.desc(), WordMark.id.desc())
        .all()
    )


def mark_counts(db: Session, user_id: int = 0) -> dict:
    rows = (
        db.query(WordMark.kind, func.count(WordMark.id))
        .filter(WordMark.user_id == user_id)
        .group_by(WordMark.kind)
        .all()
    )
    counts = {"familiar": 0, "wrong": 0, "due": 0}
    for kind, count in rows:
        counts[kind] = count
    counts["due"] = len(due_wrong_ids(db, user_id))
    return counts


def mark_word_ids(db: Session, kind: str, user_id: int = 0) -> set[int]:
    rows = (
        db.query(WordMark.word_id)
        .filter(WordMark.kind == kind, WordMark.user_id == user_id)
        .all()
    )
    return {r[0] for r in rows}
