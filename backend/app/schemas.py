# -*- coding: utf-8 -*-
"""Pydantic schemas."""
import json
import re
from typing import Any, Optional

from pydantic import BaseModel, field_validator


def _parse_pos(v: Any) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            parsed = json.loads(v)
            if isinstance(parsed, list):
                return parsed
        except (json.JSONDecodeError, TypeError):
            pass
    return []


class RootPart(BaseModel):
    type: str = "root"
    text: str = ""
    meaning: str = ""


class RootsData(BaseModel):
    parts: list[RootPart] = []
    explanation: str = ""
    kin: list[str] = []
    source: str = ""
    decomposable: bool | None = None


def _parse_roots_data(v: Any) -> dict:
    if isinstance(v, RootsData):
        return v.model_dump()
    if isinstance(v, dict):
        data = dict(v)
    elif isinstance(v, str) and v.strip():
        try:
            data = json.loads(v)
        except (json.JSONDecodeError, TypeError):
            return {}
        if not isinstance(data, dict):
            return {}
    else:
        return {}
    if not isinstance(data.get("parts"), list):
        data["parts"] = []
    data["parts"] = [
        {
            "type": str(item.get("type") or "root"),
            "text": str(item.get("text") or ""),
            "meaning": str(item.get("meaning") or ""),
        }
        for item in data["parts"]
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    data["explanation"] = str(data.get("explanation") or "")
    data["source"] = str(data.get("source") or "")
    kin = data.get("kin")
    if isinstance(kin, str):
        data["kin"] = [x for x in re.split(r"[,，;；\s]+", kin) if x]
    elif not isinstance(kin, list):
        data["kin"] = []
    else:
        data["kin"] = [str(item).strip() for item in kin if str(item).strip()]
    return data


class WordBase(BaseModel):
    list_no: int
    word: str
    ipa: str = ""
    pos: list[str] = []
    cn: str = ""
    roots: str = ""
    roots_data: RootsData = RootsData()
    kin: str = ""
    example_en: str = ""
    example_zh: str = ""
    example_hw: str = ""

    @field_validator("pos", mode="before")
    @classmethod
    def parse_pos(cls, v):
        return _parse_pos(v)

    @field_validator("roots_data", mode="before")
    @classmethod
    def parse_roots(cls, v):
        return _parse_roots_data(v)


class WordCreate(WordBase):
    pass


class WordUpsert(BaseModel):
    """Word payload for the admin page (list_no/seq are managed by the server)."""
    word: str
    ipa: str = ""
    pos: list[str] = []
    cn: str = ""
    roots: str = ""
    roots_data: Optional[RootsData] = None
    kin: str = ""
    example_en: str = ""
    example_zh: str = ""
    example_hw: str = ""

    @field_validator("pos", mode="before")
    @classmethod
    def parse_pos(cls, v):
        return _parse_pos(v)

    @field_validator("roots_data", mode="before")
    @classmethod
    def parse_roots(cls, v):
        if v is None:
            return None
        return _parse_roots_data(v)


class WordOut(WordBase):
    id: int
    seq: int = 0
    source: str = ""
    senses: list[dict] = []
    has_audio: bool = False

    class Config:
        from_attributes = True


class WordListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[WordOut]


class ListInfo(BaseModel):
    list_no: int
    count: int


class SourceInfo(BaseModel):
    source: str
    count: int
    list_no: int


class BatchDeleteIn(BaseModel):
    ids: list[int] = []


class FillExamplesIn(BaseModel):
    ids: list[int] = []
    scope: str = "missing"  # missing | all
    provider: str = "api"  # api | local
    search: str = ""
    sources: list[str] = []
    letter: str = ""
    limit: int = 20
    after_id: int = 0


class WordLookupIn(BaseModel):
    word: str
    provider: str = "api"  # api | local


class WordLookupOut(BaseModel):
    ipa: str = ""
    pos: list[str] = []
    cn: str = ""
    roots: str = ""
    kin: str = ""
    example_en: str = ""
    example_zh: str = ""
    example_hw: str = ""
    tasks: list[dict] = []


class QuizQuestion(BaseModel):
    id: str
    type: str  # en2zh | zh2en
    word: str
    cn: str
    stem: str
    ipa: str
    pos: str
    options: list[str]
    answer_idx: int
    example: str = ""
    example_zh: str = ""
    roots: str = ""
    roots_data: RootsData = RootsData()
    kin: str = ""

    @field_validator("roots_data", mode="before")
    @classmethod
    def parse_roots(cls, v):
        return _parse_roots_data(v)


class QuizRequest(BaseModel):
    list_nos: list[int] = []  # empty means all
    sources: list[str] = []  # empty means all source files
    mode: str = "mix"  # mix | en2zh | zh2en
    count: int = 20
    exclude_familiar: bool = False
    only_wrong: bool = False


class MarkOut(BaseModel):
    word_id: int
    kind: str
    word: str
    ipa: str = ""
    pos: list[str] = []
    cn: str = ""
    list_no: int = 0
    seq: int = 0
    source: str = ""
    wrong_count: int = 0
    created_at: str = ""
    last_at: str = ""
    roots: str = ""
    roots_data: RootsData = RootsData()
    kin: str = ""

    @field_validator("pos", mode="before")
    @classmethod
    def parse_pos(cls, v):
        return _parse_pos(v)

    @field_validator("roots_data", mode="before")
    @classmethod
    def parse_roots(cls, v):
        return _parse_roots_data(v)


class MarkCounts(BaseModel):
    familiar: int = 0
    wrong: int = 0
    due: int = 0


class ImportEntry(BaseModel):
    seq: int = 0
    word: str
    ipa: str = ""
    pos: list[str] = []
    cn: str = ""
    senses: list[dict] = []
    action: str = "insert"  # insert | merge | replace | skip
    existing_id: Optional[int] = None

    @field_validator("pos", mode="before")
    @classmethod
    def parse_pos(cls, v):
        return _parse_pos(v)

    @field_validator("senses", mode="before")
    @classmethod
    def parse_senses(cls, v):
        return v if isinstance(v, list) else []


class ImportCommit(BaseModel):
    token: str
    file_name: str
    list_no: int
    dir_id: int = 0
    overwrite_existing: bool = False
    entries: list[ImportEntry]


class FileDirIn(BaseModel):
    name: str


class FileUpdateIn(BaseModel):
    """文件移动 / 改名；两个字段至少给一个。"""

    dir_id: Optional[int] = None
    new_name: Optional[str] = None


class FileBatchMoveIn(BaseModel):
    names: list[str]
    dir_id: int = 0


class RootsParseIn(BaseModel):
    word: str
    provider: str = "auto"  # auto | builtin | local


class FillRootsIn(BaseModel):
    scope: str = "missing"  # missing | all
    limit: int = 5
    after_id: int = 0
    provider: str = "auto"
    search: str = ""
    sources: list[str] = []


class RootsStatsOut(BaseModel):
    total: int = 0
    with_roots: int = 0
    missing: int = 0


# ---------------------------------------------------------------- local dictionary

class DictEntryOut(BaseModel):
    id: int = 0
    word: str
    headword: str = ""
    ipa: str = ""
    ipa_source: str = ""  # ecdict | cmudict | ""
    cn: str = ""
    definition: str = ""
    pos: list[str] = []
    tags: list[str] = []
    collins: int = 0
    oxford: int = 0
    bnc_rank: int = 0
    frq_rank: int = 0
    exchange: str = ""
    matched_form: str = ""
    source: str = "ecdict"


class DictSearchOut(BaseModel):
    total: int = 0
    page: int = 1
    page_size: int = 20
    items: list[DictEntryOut] = []


class DictStatsOut(BaseModel):
    available: bool = False
    entries: int = 0
    forms: int = 0
    with_ipa: int = 0
    meta: dict[str, str] = {}


# ---------------------------------------------------------------- accounts

class LoginIn(BaseModel):
    username: str
    password: str


class PasswordChangeIn(BaseModel):
    old_password: str
    new_password: str


class UserOut(BaseModel):
    id: int
    username: str
    role: str = "student"
    status: str = "active"
    must_change_password: int = 0
    created_at: str = ""
    last_login_at: str = ""
    password_changed_at: str = ""
    deleted_at: str = ""

    class Config:
        from_attributes = True


class LocalLlmSettingsIn(BaseModel):
    base_url: str = ""
    model: str = ""


class LocalLlmTestIn(BaseModel):
    base_url: str = ""
    model: str = ""
    deep: bool = False


class AdminUserCreate(BaseModel):
    username: str
    role: str = "student"
    teacher_id: Optional[int] = None
    display_name: str = ""
    stage_grade: str = ""


class TeacherStudentCreate(BaseModel):
    username: str
    display_name: str = ""
    stage_grade: str = ""
    qq: str = ""
    wechat: str = ""
    email: str = ""
    phone: str = ""


class TeacherStudentUpdate(BaseModel):
    display_name: Optional[str] = None
    stage_grade: Optional[str] = None
    qq: Optional[str] = None
    wechat: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None


class BulkStudentsIn(BaseModel):
    csv_text: str = ""


class StudentStatusIn(BaseModel):
    status: str  # active | suspended | graduated


class WordListOut(BaseModel):
    id: int
    title: str
    curriculum_name: str = ""
    stage: str = ""
    list_no: int
    source: str = ""
    word_count: int = 0

    class Config:
        from_attributes = True


class AssignmentCreate(BaseModel):
    student_id: int
    word_list_id: int
    title: str = ""
    mode: str = "mix"  # mix | en2zh | zh2en
    start_at: str = ""
    due_at: str = ""
    note: str = ""
    lesson_id: Optional[int] = None


class AssignmentBatchCreate(BaseModel):
    student_ids: list[int] = []
    word_list_id: int
    title: str = ""
    mode: str = "mix"
    start_at: str = ""
    due_at: str = ""
    note: str = ""


class AssignmentUpdateIn(BaseModel):
    title: Optional[str] = None
    start_at: Optional[str] = None
    due_at: Optional[str] = None
    note: Optional[str] = None


class AssignmentCancelIn(BaseModel):
    reason: str = ""


class AssignmentOut(BaseModel):
    id: int
    teacher_id: int
    student_id: int
    word_list_id: int
    title: str
    mode: str = "mix"
    status: str
    assigned_at: str = ""
    start_at: str = ""
    due_at: str = ""
    cancelled_at: str = ""
    target_count: int = 0
    completed_count: int = 0
    lesson_id: Optional[int] = None
    note: str = ""
    created_at: str = ""


# ---------------------------------------------------------------- lessons

class LessonCreateIn(BaseModel):
    student_id: int
    starts_at: str
    ends_at: str
    lesson_type: str = "regular"
    location: str = ""
    note: str = ""


class LessonUpdateIn(BaseModel):
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None
    status: Optional[str] = None
    location: Optional[str] = None
    note: Optional[str] = None
    reason: str = ""


class MakeupCreateIn(BaseModel):
    starts_at: str
    ends_at: str
    location: str = ""
    note: str = ""
    reason: str = ""


# ---------------------------------------------------------------- practice sessions

class PracticeStartIn(BaseModel):
    mode: str = "mix"  # mix | en2zh | zh2en
    count: int = 20
    sources: list[str] = []
    list_nos: list[int] = []
    exclude_familiar: bool = False
    only_wrong: bool = False
    wrong_due: bool = False
    word_ids: list[int] = []
    assignment_id: Optional[int] = None
    lesson_id: Optional[int] = None
    daily_plan_id: Optional[int] = None
    force: bool = False


class PracticeAnswerIn(BaseModel):
    position: int
    selected_idx: int
    elapsed_seconds: int = 0


class PracticeAdvanceIn(BaseModel):
    position: int
