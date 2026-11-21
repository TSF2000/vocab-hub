# 文件下载目录化方案（设计稿）

- 日期：2026-11-21
- 代码基线：当前 master（`backend/app/models.py`、`backend/app/routers/files.py`、`backend/app/routers/import_pdf.py`、`backend/app/database.py`、`frontend/src/views/{Files,Admin}.vue`）
- 范围：设计 + 按确认口径落地 P0–P4
- 实施状态：P0–P4 已完成并在 8010 自测服务验证；线上 MySQL 已执行幂等迁移（新增 `file_dirs` 表与 `source_files.dir_id`，未改任何现有行）；8000 正在运行的服务仍为旧代码，需重启后生效

---

## 1. 结论摘要

1. **建议目录是「逻辑目录」（只存在于数据库），磁盘继续平铺在 `backend/data/files/`**。理由是现有代码已经把表当元数据源、磁盘当字节源；平铺存储能让「移动文件 / 新建 / 改名 / 删除目录」全部变成单条数据库更新（**只有文件改名需要额外一次原子 `os.replace`**，因为预览/下载按文件名寻址），不产生磁盘半失败、目录占用、路径长度、大小写别名等问题，Git 纳管也完全不用改。
2. **文件名建议保持「全局唯一」，不做「目录内唯一」**。现有 `words.source`、`word_sources.source`、`word_lists.source`（唯一键 `uq_word_list_source_no`）以及作业按 `Word.source == WordList.source` 取词，全部把文件名当作跨表主键字符串使用。一旦允许不同目录同名，这条链路会直接串词，必须同步做一次涉及词库、来源、词表、作业的 id 化迁移——收益低、风险高。
3. **目录新增一张单层表 `file_dirs`**（id + name + 创建人与时间），`source_files` 增加 `dir_id INTEGER NOT NULL DEFAULT 0`；`dir_id = 0` 表示「未分类」，承载现有 7 个 PDF，**磁盘与行数据都不动**。
4. **目录唯一性**用「数据库 `unique(name)` + 应用层 `LOWER(name)` 预检 + 捕获 `IntegrityError` 兜底」实现，不新增 `name_key` 列。原因是 MySQL 现有 `utf8mb4_unicode_ci` 本身大小写不敏感（还忽略重音），SQLite 则是二进制比较，只有应用层统一大小写校验才能让两端行为一致。
5. **移动与改名合并为一个接口 `PATCH /api/files/{name}`**，请求体可带 `dir_id`、`new_name`。改名时必须同步 `words.source` / `word_sources.source` / `word_lists.source`，否则词库来源筛选、词表、作业会立刻断链。
6. **导入流程改两处**：`preview` 增加 `dir_id` 与「文件名占用」检查，`commit` 增加 `dir_id`、`overwrite_existing`（默认 `false`），并把「重名检查」提前到写入任何单词之前。现状是 `shutil.copyfile` **静默覆盖同名文件**，属于本轮必须修掉的隐患。
7. **新增一个轻量查名接口 `GET /api/files/name-check`**，让用户在选完 PDF 后立刻知道重名并当场改名，不必先上传 30MB 才收到 409。
8. **删除目录只允许删除空目录**（409 返回文件数），不做级联删文件，也不做隐式迁移；「未分类」不可改名、不可删除。
9. **权限**：列表、预览、下载维持现状（无需登录），目录的新增/改名/删除、文件移动/改名、导入全部沿用 `require_admin`。`imported_by` 本期仍只做展示，真正的文件级权限需要独立设计（见 §6.4）。
10. **迁移幂等**：`file_dirs` 由 `create_all()` 建表；`source_files.dir_id` 通过 `_migrate_source_files` 里的 `_add_column` 补列；`_backfill_source_file_records` 保持不变即可把 7 个旧文件归到 `dir_id=0`。新旧代码可共存（旧代码不写 `dir_id`，走默认值 0）。

---

## 2. 现状核实

### 2.1 文件下载链路

| 位置 | 事实 |
|---|---|
| `backend/app/config.py:34` | `FILES_DIR = backend/data/files`，单一平铺目录 |
| `backend/app/models.py:68-85` | `source_files(id, name, ext, size, list_no, imported_by, imported_by_name, created_at)`，**`name` 唯一索引**；`_MYSQL` 指定 `utf8mb4_unicode_ci` |
| `backend/app/routers/files.py:52-74` | 列表 = **扫描磁盘** `os.listdir(FILES_DIR)`，跳过非文件，再用 `source_files` 补 `list_no/imported_by` |
| `backend/app/routers/files.py:27-33` | `_safe_path` 要求 `os.path.basename(name) == name`，即**拒绝任何路径分隔符**，且必须是真实文件 |
| `backend/app/routers/files.py:77-86` | 预览 / 下载按 `name` 直接映射 `FILES_DIR/name` |
| `backend/app/routers/files.py:89-126` | 删除按 `name`：查 `words.source` 统计、`confirm` 强制、可选 `with_words`、写审计 `file.delete` |
| `backend/app/database.py:78-90` | `source_files()` 靠文件名正则 `list[_\-\s]?(\d+)` 猜 `list_no`，用于给 `words.source` 为空的旧词回填 |
| `backend/app/database.py:459-516` | `_backfill_source_file_records()` 在 `init_db` 时登记磁盘文件，缺上传人时归给第一个管理员 |

### 2.2 导入链路

| 位置 | 事实 |
|---|---|
| `backend/app/routers/import_pdf.py:88-172` | `preview` 只接收 PDF 字节 + `file_name` 查询参数，写 `data/tmp_import/{token}.pdf`，返回 `entries/summary/list_no`，**无目录概念** |
| `backend/app/routers/import_pdf.py:175-288` | `commit`：先写词并 `db.commit()`（第 260 行），再 `shutil.copyfile` 覆盖目标文件（第 278 行），最后 `upsert_source_file`；**重名静默覆盖**、**文件与词不在同一事务** |
| `backend/app/schemas.py:272-276` | `ImportCommit(token, file_name, list_no, entries)` |
| `backend/app/crud.py:256-289` | `upsert_source_file` 同名只刷新大小/扩展/`list_no`/上传人，不新建行 |
| `frontend/src/views/Admin.vue:209-227` | 第一步只有拖拽上传，没有目录与文件名输入 |
| `frontend/src/views/Admin.vue:1629-1665` | 提交时把 `preview.file_name` 原样透传 |

### 2.3 文件名被当成跨表键的地方（关键约束）

| 表 / 位置 | 用法 |
|---|---|
| `words.source` (`models.py:41` 附近) | 词归属的源文件；词库筛选、练习按来源取词 |
| `word_sources` (`models.py:51-66`) | 唯一键 `(word_id, source, seq)` |
| `word_lists` (`models.py:127-142`) | 唯一键 `(source, list_no)` |
| `backend/app/routers/assignments.py:35,145` | 按 `Word.source == word_list.source` 组织作业 |
| `backend/app/crud.py:235-248` | `list_sources()` 以 `source` 分组给前端做筛选项 |
| `backend/app/routers/files.py:105` | 删除文件时用 `name` 反查 `words.source` |

结论：**文件名在本项目里事实上是"文件主键"**。目录化设计必须绕开这一事实，而不是与之对抗。

### 2.4 Git 与部署

| 位置 | 事实 |
|---|---|
| `.gitignore` | `backend/data/*`、`!backend/data/files/`、`backend/data/files/*`、`!backend/data/files/*.pdf` —— **只放行顶层 PDF，子目录内容一律被忽略** |
| 已纳管 | `backend/data/files/List 19.pdf` … `List 25.pdf`，共 7 个 |
| `README.md:182-195` | 应用启动不再建表/迁移，由 `scripts/init_db.py` 在建表前统一执行 |
| `README.md:400` | 部署脚本执行「拉取 → 装依赖 → 预检建库 → 构建前端 → 构建词典 → 迁移 → 初始化表结构 → 校验音频 → 重启」 |

含义：**只要磁盘上出现子目录，7 个 PDF 之外的新文件默认不会随部署分发**；若要把子目录也纳入 Git，必须改 `.gitignore`，并且会在服务器上引入 `git pull` 与本地新增文件的冲突面。

### 2.5 权限现状

| 依赖 | 判定 | 覆盖的接口 |
|---|---|---|
| 无 | 游客可访问 | `GET /api/files`、预览、下载 |
| `require_admin` | `role == "admin"` | 删除文件、PDF preview/commit |

前端 `Files.vue` 仅对 `isAdmin` 显示删除按钮；导入入口在 `Admin.vue`（管理员页）。

---

## 3. 冲突清单（设计必须逐条回应）

| # | 冲突 | 若不处理会怎样 |
|---|---|---|
| C1 | `Word.source` 等四张表把文件名当键 | 目录内重名 → 作业取词串文件、来源筛选合并、删除文件误删他目录的词 |
| C2 | `source_files.name` 全局 `unique` | 目录内同名无法落库，与"目录内唯一"语义直接矛盾 |
| C3 | 列表靠 `os.listdir` 且跳过非文件 | 文件一旦放进子目录，列表里直接消失 |
| C4 | `_safe_path` 拒绝路径分隔符 | 子目录文件无法预览 / 下载 / 删除 |
| C5 | `.gitignore` 只放行顶层 PDF | 子目录 PDF 不进仓库、不随部署分发 |
| C6 | 导入 `shutil.copyfile` 静默覆盖 | 同名导入覆盖原文件字节，词却被合并，用户无感知 |
| C7 | 导入先提交词、后写文件 | 文件写失败时词已入库，形成"有词无文件"的脏数据 |
| C8 | `database.source_files()` 用文件名正则猜 `list_no` | 改名后 `list_no` 丢失，旧词 `source` 回填错误 |
| C9 | 删除接口按 `name` 反查词 | 目录化后仍可用（全局唯一前提下），但改名后需确认反查口径一致 |
| C10 | 路由 `/api/files/{name}` 是通配 | 新增 `/api/files/dirs`、`/api/files/name-check` 必须在它之前注册 |

---

## 4. 方案设计

### 4.1 磁盘布局：逻辑目录（推荐）vs 物理子目录

**路径 A（推荐）：逻辑目录，磁盘保持平铺**

- `source_files.dir_id` 只描述归属，文件字节仍在 `FILES_DIR/<name>`。
- 移动目录 = 更新一行 `dir_id`；改名 = 改一行 + 同步 `source` 引用 + **一次同目录 `os.replace`（磁盘文件名就是下载地址，必须跟着改）**；删除目录 = 删一行。
- 目录级操作全是数据库事务；只有文件改名涉及一次原子重命名，失败可回滚。
- 列表改为「磁盘 + 表」双源，但目录信息只来自表；磁盘扫描仍只看顶层（保持现有行为）。
- Git：**不用改 `.gitignore`，不用改部署脚本**，7 个 PDF 路径不变。
- 代价：登录服务器用资源管理器看 `data/files` 时看不到目录结构（只有数据库/页面里能看到）。

**路径 B（备选）：物理子目录 `FILES_DIR/<目录名>/<文件名>`**

- 移动 / 改名需要 `os.replace` / `shutil.move`，目录改名需要整目录移动。
- 需要额外处理：文件被预览占用导致 `PermissionError`、跨盘不可 `os.replace`、移动成功但事务回滚、目录名与磁盘名的一致性校验。
- `.gitignore` 需改为（单层目录）：

```gitignore
backend/data/files/**
!backend/data/files/*/
!backend/data/files/*.pdf
!backend/data/files/*/*.pdf
```

- 服务器上多人/多次导入会产生大量 Git 改动，`git pull` 与本地新增文件存在冲突风险。
- 唯一实质收益是"在文件系统里能看见分类"，对当前 7 个文件、管理员单人维护的规模，不足以抵消上述风险。

> 除本节外，后续章节的模型、接口、导入、迁移都按路径 A 描述；路径 B 的差异集中在"移动/改名/删除目录"内部实现与 `.gitignore`。若选择 B，§7 的 D1 一并确认。

### 4.2 数据模型

新增表：

```python
class FileDir(Base):
    __tablename__ = "file_dirs"
    __table_args__ = (UniqueConstraint("name", name="uq_file_dir_name"), _MYSQL)

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(64), nullable=False, index=True)
    created_by = Column(Integer, nullable=False, default=0)
    created_by_name = Column(String(64), nullable=False, default="")
    created_at = Column(String(32), default="")
```

`source_files` 增列：

```python
dir_id = Column(Integer, nullable=False, default=0, index=True)  # 0 = 未分类
```

说明：

- **单层目录**，不设 `parent_id`；后续若真需要层级，加列即可（不影响现有数据）。
- `dir_id = 0` 是保留值，不对应 `file_dirs` 行，代表「未分类」，用于承载历史文件；前端显示为固定分组，不允许改名/删除。
- 不给 `file_dirs` 加 `deleted_at`：目录没有历史引用（文件通过 `dir_id` 显式指向），删除即物理删除，审计日志留痕即可。
- 索引：`file_dirs.name` 唯一 + 普通索引；`source_files.dir_id` 普通索引（列表分组用）。

### 4.3 目录名的唯一性、大小写与特殊字符

**唯一性判定（同一层内不重复，当前只有一层）**

1. 应用层归一：`name.strip()` → Unicode `NFKC` → 连续空白折叠为单个空格。
2. 预检：`SELECT id FROM file_dirs WHERE LOWER(name) = LOWER(:normalized)`；命中即 409。
3. 兜底：`INSERT/UPDATE` 捕获 `IntegrityError` → 同样返回 409（覆盖 MySQL 的 `utf8mb4_unicode_ci` 忽略重音场景，如 `café` 与 `cafe`）。
4. **不新增 `name_key` 列**：`source_files` 会被旧版本代码写入，新增非空唯一列存在回滚兼容风险；`LOWER()` 预检 + 唯一约束 + `IntegrityError` 已能覆盖，代价更小。

**字符规则（目录名与文件名共用同一套校验器）**

| 规则 | 说明 |
|---|---|
| 长度 | 目录名 1–40 字符；文件名主体 1–100 字符（含扩展名 ≤ 120） |
| 禁止字符 | `/ \ : * ? " < > \|`、控制字符 `\x00-\x1f` |
| 首尾 | 不允许首尾空格、不允许以 `.` 结尾（Windows 会静默去掉） |
| 保留名 | `CON PRN AUX NUL COM1-9 LPT1-9`（不区分大小写，含带扩展名形式） |
| 路由保留词 | 目录名不能是 `dirs`、`name-check`；文件名不能正好等于这两个词（文件都带扩展名，实际不会命中） |
| 允许 | 中日韩文字、拉丁字母、数字、空格、`- _ . ( ) （） & + # @ '` |
| 文件名扩展 | 导入固定 `.pdf`；其余场景沿用现有扩展名处理 |

不做全角/半角、繁简的等价合并（仅做 NFKC），避免出现"看起来一样但被判重"的困惑；在错误提示里回显归一化后的名字，让用户知道系统比对的是哪个值。

### 4.4 目录接口

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/files/dirs` | 公开 | 返回 `[{id, name, file_count, created_at}]`，按 `id` 升序；不含"未分类"（前端固定渲染） |
| POST | `/api/files/dirs` | admin | `{name}`；重名 409 `DIR_NAME_TAKEN` |
| PATCH | `/api/files/dirs/{id}` | admin | `{name}`；改名为已存在 → 409；目录不存在 → 404 |
| DELETE | `/api/files/dirs/{id}?confirm=true` | admin | 非空 → 409 `DIR_NOT_EMPTY`（带 `file_count`）；空目录 → 删除并审计 |

前端展示顺序建议：未分类 → 其余按 `id`（即创建顺序）。若后续需要手工排序，再加 `sort_order`，本期不做。

### 4.5 文件移动与重命名

**接口**：`PATCH /api/files/{name}`（admin），请求体：

```json
{ "dir_id": 3, "new_name": "List 19 补编.pdf" }
```

两个字段都可选，但至少要有一个；返回更新后的文件描述（含 `id/dir_id/dir_name/name`）。

**处理顺序（单事务）**

1. 解析旧文件：`source_files` 按 `name` 查；磁盘上存在但无记录的文件（历史遗留/手动放入）先补登记（`imported_by` 沿用 `_backfill` 口径）。
2. 校验目标目录存在（`dir_id == 0` 直接放行）。
3. 若改文件名：走 §4.3 校验 + `LOWER(name)` 预检 + 磁盘同名文件检查 → 冲突 409 `FILE_NAME_TAKEN`。
4. 若改文件名：检查目标名是否已被**历史 source 引用**占用：
   ```
   words.source / word_sources.source / word_lists.source 中是否存在目标名
   ```
   存在则 409 `SOURCE_IN_USE`（说明该名字曾有文件导入过词，直接改名会让新旧词源混在一起）。
5. 更新 `source_files.name / dir_id / ext`。
6. 若改文件名：同步更新 `words.source`、`word_sources.source`、`word_lists.source`（`WHERE source = old`）。
7. 若改文件名：执行一次同目录 `os.replace(FILES_DIR/old, FILES_DIR/new)`；失败（Windows 文件占用）→ 409 并回滚数据库。
8. 写审计 `file.rename` / `file.move`，含 `old`/`new`/`dir_id`。
9. `db.commit()`；失败则回滚数据库，并把磁盘文件 `os.replace` 回原名。

**注意点**

- `word_lists` 的唯一键是 `(source, list_no)`：因为文件名全局唯一且第 4 步已拦截"目标名曾被使用"，改名不会触发唯一键冲突。
- **不允许**通过改名把文件改成已删除文件的名字（同样被第 4 步拦截），否则词库来源会与历史记录混淆。
- 改名**不改写** `word_lists.title / curriculum_name`（其中可能残留旧文件名，如 `List 20 · List 20`）：这两个字段是展示文案，改写会覆盖管理员可能的自定义标题，属于已知的轻微展示差异，写进验收说明。
- `preview_url / download_url` 是按 `name` 现算的，改名后自然变化；已核实这两个 URL 没有被持久化到任何表（仅 `Files.vue` 即时使用），无需数据修复。
- **磁盘改名是必需的**：下载与预览直接映射 `FILES_DIR/name`，只改数据库会让列表、下载、`os.listdir` 三者错位。移动目录则完全不碰磁盘。

**管理端把文件挪进"未分类"**：`dir_id: 0` 合法，语义为"移出目录"。

### 4.6 导入流程改造

#### 4.6.1 接口变更

`POST /api/import/pdf/preview?file_name=...&dir_id=3`

- 新增查询参数 `dir_id`（默认 0）；目录不存在 → 404。
- 响应新增：`dir_id`、`dir_name`、`name_conflict: bool`、`suggested_name`、`existing`（占用文件所在目录）。
- `suggested_name` 生成规则：`List 19.pdf` → `List 19 (2).pdf` → `(3)`…，最多尝试 50 次。

`POST /api/import/pdf/commit`

```json
{
  "token": "...",
  "file_name": "List 19 (2).pdf",
  "dir_id": 3,
  "list_no": 26,
  "overwrite_existing": false,
  "entries": [...]
}
```

- `file_name` 即最终落库名（沿用现有语义，但现在会被完整校验）。
- 新增 `dir_id`、`overwrite_existing`（默认 `false`）。
- **重名检查移到最前面**：在写入任何单词之前完成校验，避免"词写了一半才发现文件名冲突"。
- 冲突返回 409 `FILE_NAME_TAKEN`，带上占用文件所在目录，便于前端提示"改名或勾选覆盖"。
- `overwrite_existing = true` 时：替换字节、保留 `source_files.id`，`dir_id` 更新为本次选择的目录，`imported_by` 更新为本次导入人。

`GET /api/files/name-check?name=...&dir_id=...`（建议，admin 或 `require_staff`）

- 只做校验不落盘，返回 `{available, normalized_name, suggested_name, existing:{id,name,dir_id,dir_name}}`。
- 前端选完文件即可提示重名，用户当场改名，避免上传 30MB 后被拒。

#### 4.6.2 提交时的原子性（顺带修复 C7）

现状是先 `db.commit()` 词，再 `copyfile`，再登记文件。改为：

1. 校验 token / 目录 / 文件名 / 冲突；
2. 写入或合并单词（`flush`，不 `commit`）；
3. 文件写入用「临时文件 + `os.replace` 原子替换」，并校验大小；
4. `upsert_source_file(..., dir_id=..., user_id=admin.id)`；
5. 单次 `db.commit()`；
6. 若第 3 步之后、commit 之前抛错：删除临时文件并回滚；若 commit 失败：尽力删除已落盘文件后抛出。

#### 4.6.3 交互变更（`Admin.vue`）

第一步（选择文件）新增两行：

```
[ 拖拽 / 点击选择 PDF ]
目标目录：[ 未分类 ▾ ]（可"新建目录"，输入即创建）
保存文件名：[ List 19.pdf            ]  ← 默认取所选文件名，可编辑
            ⚠ 该文件名已存在于「2024 秋季」，建议改为 List 19 (2).pdf  [采用]
```

- 目录下拉数据来自 `GET /api/files/dirs`；"新建目录"走 `POST /api/files/dirs`（输入框内联，创建成功即选中）。
- 文件名输入实时（300ms 防抖）调 `name-check`；冲突时红字提示 + "采用建议名"按钮；不阻塞继续解析，但 `commit` 时会再次权威校验。
- 第二步确认栏把「目标词表 List N」补成「目标词表 List N · 目录：xxx · 文件名：xxx」。

### 4.7 目录删除时文件的去留

推荐规则（简单、可预期、不丢数据）：

| 场景 | 行为 |
|---|---|
| 空目录 | 允许删除（`confirm=true`），审计留痕 |
| 非空目录 | 409 `DIR_NOT_EMPTY`，返回 `file_count`；提示"请先把文件移动到其他目录或未分类" |
| 未分类 | 禁止改名 / 删除 |

不提供"删除目录时级联删文件"：文件被删会连带影响 `words.source`（现有删除接口可选删词），风险过高；也不提供"隐式移回未分类"，避免用户的整理结果被静默改写。若后续想要更省事，可加 `?move_files_to=0` 的显式参数，本期不做。

### 4.8 列表接口与前端展示

`GET /api/files` 保持返回数组（不破坏现有调用），每项新增：

```json
{ "id": 12, "name": "...", "dir_id": 3, "dir_name": "2024 秋季", ... }
```

- 目录信息以 `source_files` 为准；顶层磁盘上存在但未登记的文件仍照旧出现在列表（`dir_id=0`、`imported_by=0`、`id=null`），保持"把文件丢进 `backend/data/files/` 就能看到"的既有体验。管理端对这类文件做移动/改名时，先补登记再执行（见 §4.5 第 1 步）。
- 不在列表阶段扫描子目录（路径 A 下本来也没有子目录）。

`Files.vue` 结构：

```
文件下载                                   [＋新建目录]（admin）
共 9 个文件 · 3 个目录

▸ 未分类 (2)
   [List 19.pdf] 预览 下载 移动 删除
▸ 2024 秋季 (5)                       改名 删除
   ...
```

- 目录为可折叠分组，默认全部展开；空目录显示"暂无文件"（管理员仍可改名/删除）。
- 底部提示语由「把文件放入 backend/data/files/ 即可自动出现在此列表」改为「新导入的文件归入所选目录；直接放入 backend/data/files/ 的文件会出现在「未分类」」。
- 文件行新增「移动」按钮（admin），弹窗内选目录 + 可直接改文件名，即调用 `PATCH /api/files/{name}`。
- 非管理员与学生：与现状一致（无任何目录管理入口），只是列表多了分组标题。

### 4.9 审计

沿用 `log_audit`，新增动作：

| action | target | detail |
|---|---|---|
| `dir.create` | `file_dir` | `{name}` |
| `dir.rename` | `file_dir` | `{old, new}` |
| `dir.delete` | `file_dir` | `{name}` |
| `file.move` | `file` | `{name, from_dir, to_dir}` |
| `file.rename` | `file` | `{old, new, synced_words, synced_lists}` |

`file.delete` 维持现状（建议补 `dir_id` 到 detail，便于追溯）。

### 4.10 权限设计（与"导入人字段后续用于文件权限控制"的衔接）

本期实际做法：

- 目录的写操作、文件移动/改名、导入：`require_admin`。
- 列表 / 预览 / 下载：维持公开（与现状完全一致，不引入回归）。
- `imported_by / imported_by_name` 在导入与覆盖导入时写入，移动/改名时保持不变（归属人跟着文件走）。

**明确提示**：当前下载接口是匿名的，因此"只有导入人可见"这类需求**不能**靠给接口加一个 `if` 就成立，需要一并把读接口改为 `require_user` 并定义可见性模型。建议的后续形态（本期不实现）：

| 层级 | 字段 | 语义 |
|---|---|---|
| 目录 | `owner_id`、`visibility(public/staff/owner)` | 目录级默认可见性 |
| 文件 | 复用 `imported_by`，可加 `visibility` 覆盖 | 文件级覆盖 |
| 校验点 | `list / preview / download` 三处统一走一个 `can_read_file(user, file)` | 不做"列表能看见但下载 403"的割裂体验 |

工作量上这是独立的一期（涉及登录态、学生端体验、越权测试），不建议塞进本轮。

---

## 5. 迁移与回填

### 5.1 初始化顺序

`scripts/init_db.py` → `app.database.init_db()`：

1. `Base.metadata.create_all()`：自动创建 `file_dirs`（幂等）。
2. `_migrate_source_files(conn)`：新增
   - `_add_column("source_files", "dir_id", "dir_id INTEGER NOT NULL DEFAULT 0")`
   - `_ensure_index("source_files", "ix_source_files_dir_id", "dir_id")`
3. `_backfill_source_file_records()`：保持现状即可；已存在的 7 行不改动（`dir_id` 走默认 0），缺失行补登记时 `dir_id=0`。

**执行顺序注意（自审修订）**：`init_db()` 里 `_migrate(conn)`（`database.py:573`）在 `_migrate_source_files(conn)`（第 579 行）**之前**执行，此时 `dir_id` 列还不存在。因此 `_migrate` 回填 `words.source` 时不能直接查 `source_files` 表：实现为「表存在且含 `list_no` 列 → 先读表；否则/不足 → 回退到现有磁盘扫描 + 文件名正则」，两种情况都不依赖新列。

重复执行 `init_db.py` 不产生任何重复数据或报错。

### 5.2 旧 7 个 PDF 与现有表数据

| 对象 | 处理 |
|---|---|
| `backend/data/files/List 19.pdf` … `List 25.pdf` | **不动磁盘、不改名**，`source_files.dir_id = 0`（未分类） |
| `source_files` 7 行 | 不重写；仅新增列取默认值；`imported_by` 维持 `_backfill` 的归属结果 |
| `words.source` / `word_sources.source` / `word_lists.source` | **完全不动**（文件名没变） |
| `source_files.list_no` | 维持现状；`_migrate` 回填 `words.source` 时的 `list_no → 文件名` 映射改为「表优先、磁盘兜底」，避免改名后正则猜错（C8），且不依赖新增的 `dir_id` 列 |

### 5.3 回滚

- 新增列有默认值、新表独立，旧代码读写 `source_files` 时 `dir_id` 自动为 0，功能等价于"全部未分类"。
- 无需 down migration；若必须回退，只需回退代码，列与新表可保留。

### 5.4 迁移前自检（脚本内）

本方案**不新增唯一索引**（唯一性由现有 `source_files.name` 约束 + 应用层 `LOWER()` 预检保障），因此自检不需要中止迁移，只做只读告警，避免把无害的历史脏数据升级成"部署失败"：

1. `source_files` 中大小写不敏感重名（`GROUP BY LOWER(name) HAVING COUNT(*) > 1`）——预计为空；若有，只打印清单，由管理员后续在页面上改名处理。
2. 磁盘上存在但未登记的文件清单——只告警，交 `_backfill` 处理。
3. 磁盘上已存在但不在 `source_files` 中的同名不同大小写文件——只告警。

自检输出写入部署日志（`init_db.py` 的标准输出），不落库、不改数据。

---

## 6. 边界与异常清单

| 场景 | 期望行为 |
|---|---|
| 目录名仅大小写不同（`2024` / `2024` 的 `０` 变体等） | 409，提示归一化后的名字 |
| 目录名含 `..`、`/`、`\` | 400，不做任何磁盘/路径推断 |
| 文件名 `.pdf`（无主体） | 400 |
| 文件名以 `.` 开头（隐藏文件） | 400 |
| 文件名为 Windows 保留名 `CON.pdf` | 400 |
| 文件名为空或只有空格 | 400 |
| 移动到不存在的目录 | 404 `DIR_NOT_FOUND` |
| 移动到当前所在目录 | 200，无副作用（幂等） |
| 改名撞上已存在的磁盘文件（无数据库行） | 409 `FILE_NAME_TAKEN`，不进行覆盖 |
| 改名目标名曾被删除文件使用（`source` 仍在） | 409 `SOURCE_IN_USE` |
| 导入重名且 `overwrite_existing=false` | 409，且**未写入任何单词** |
| 导入过程中磁盘写失败 | 回滚词写入，接口 500 并给出可读原因 |
| 两个管理员同时给文件改名 | 后提交者失败（唯一约束/行锁兜底），提示刷新重试 |
| 目录删除与文件移动并发 | 删除前在事务内校验 `file_count`，非空即拒绝 |
| 列表请求期间文件被删 | 列表跳过不存在文件，不报 500 |
| 学生/教师访问写接口 | 403（`require_admin`），不泄露文件是否存在 |
| 路由冲突：文件名为 `dirs` | 校验器直接拒绝该文件名；目录名也拒绝 `dirs` / `name-check` |
| 中文/空格文件名下载 | 现有 `filename=name` 已支持；保持 `encodeURIComponent` 前端拼参，不额外改动 |
| 文件名超过 255 字节 | 校验器按字符数拦截（≤120），不依赖 MySQL 报错 |

**路由注册顺序**（`files.py`）：`/dirs`、`/name-check` 必须写在 `/{name}` 之前，否则会被通配路由吃掉。

---

## 7. 分阶段实施建议与工作量

| 阶段 | 内容 | 改动文件 | 规模 |
|---|---|---|---|
| P0 数据层 | `FileDir` 模型、`source_files.dir_id`、幂等迁移、`crud` 目录读写、`source_files()` 优先读表 | `models.py`、`database.py`、`crud.py` | S（约 0.5 人日） |
| P1 目录与移动接口 | 4 个目录接口、`PATCH /api/files/{name}`、`name-check`、审计、`source` 三表同步 | `routers/files.py`、`schemas.py`、`services/audit`（复用） | M（约 1 人日） |
| P2 文件页 UI | 分组展示、新建/改名/删除目录、移动+改名弹窗、admin 可见性 | `views/Files.vue`、`api/index.js` | M（约 1–1.5 人日） |
| P3 导入改造 | preview/commit 增加 `dir_id` 与冲突检查、原子写入、第一步目录+文件名 UI、重名提示与建议名 | `routers/import_pdf.py`、`schemas.py`、`views/Admin.vue`、`api/index.js` | M（约 1 人日） |
| P4 迁移与验证 | 双跑 `init_db.py`、SQL 核对、8 条端到端用例、README 更新 | `README.md`、验证脚本（临时） | S（约 0.5 人日） |

合计约 **4–4.5 人日**（不含代码评审与部署窗口）。若选择"物理子目录"路径 B，额外 +1 人日用于磁盘事务与 `.gitignore`/部署验证；若选择"目录内文件名唯一"，需额外 3–4 人日且含高风险数据迁移（`words.source → source_file_id`、`word_sources`、`word_lists`、作业取词口径），建议单独立项。

**建议的交付顺序**：P0 → P1 → P2（此时旧功能完全可用，新功能可灰度给管理员）→ P3（导入交互）→ P4 验证。P3 与 P2 可并行，但 P3 依赖 P1 的目录接口。

### 验收用例（手工，项目当前无自动化测试）

1. 重复跑 `python scripts/init_db.py` 两次：无报错、无重复行、`file_dirs` 存在、`source_files.dir_id` 存在。
2. 现有 7 个 PDF 仍可预览/下载，列表显示在「未分类」，`words.source` 未变化（SQL 比对条数）。
3. 新建目录 `2024 秋季`；再建 `2024　秋季`（全角空格）与 `2024 秋季` 的大小写变体 → 均 409。
4. 建目录名 `dirs`、`a/b`、`CON` → 均 400。
5. 将 `List 25.pdf` 移入目录后，预览/下载/删除仍正常，`words.source` 不变。
6. 改名为 `List 25 修订.pdf`：`words.source`、`word_sources.source`、`word_lists.source` 同步更新；学生端按来源筛选仍能看到这些词；作业取词数量不变；旧名预览返回 404、新名可预览下载。
7. 非空目录删除 → 409 且文件与目录都还在；清空后删除成功。
8. 导入一个与现有文件同名的 PDF：第一步即提示重名，改成 `List 19 (2).pdf` 后导入成功；再直接用同名 + `overwrite_existing=false` 调 commit → 409 且词库无新增。
9. 学生账号调用目录/移动/导入接口 → 全部 403；`/files` 页面不出现任何管理按钮。
10. `git status` 中 `backend/data/files` 无新增改动（路径 A 下不应有变化）。

---

## 8. 待拍板决策

| # | 决策 | 选项 | 推荐 | 影响 |
|---|---|---|---|---|
| D1 | 目录是逻辑的还是磁盘物理的 | A 逻辑目录（推荐）/ B 物理子目录 | **A** | B 需改 `.gitignore`、引入磁盘事务与 `git pull` 冲突 |
| D2 | 文件名唯一范围 | 全局唯一（推荐）/ 目录内唯一 | **全局唯一** | 目录内唯一需把 `words.source` 等全部 id 化，属高风险迁移 |
| D3 | 是否支持多级目录 | 单层（推荐）/ 支持嵌套 | **单层** | 嵌套需 `parent_id`、面包屑、递归删除语义 |
| D4 | 非空目录能否删除 | 仅空目录可删（推荐）/ 允许连带移回未分类 / 允许级联删文件 | **仅空目录** | 级联删文件会联动删词，风险高 |
| D5 | 导入遇到同名文件的默认行为 | 409 强制改名（推荐）/ 默认覆盖 / 弹窗二选一 | **409 + 可选的显式覆盖开关（默认关）** | 决定是否保留"覆盖导入"能力 |
| D6 | 改文件名时是否同步历史词源 | 必须同步（推荐）/ 禁止改已导入过词的文件名 | **必须同步**，且目标名被历史 `source` 占用时拒绝 | 不同步会导致来源筛选与作业断链 |
| D7 | Git 纳管策略 | 不变（推荐，随 D1=A）/ 子目录 PDF 也纳入 / 改为种子白名单 | **随 D1 决定；A 下不变** | B 才需要改 `.gitignore` |
| D8 | 文件级权限是否本轮做 | 不做，仅记录 `imported_by`（推荐）/ 本轮引入 `visibility` | **不做** | 需要先把读接口改为登录可见，属独立一期 |
| D9 | 目录是否需要手工排序 | 不需要（按创建顺序，推荐）/ 需要 `sort_order` | **不需要** | 需要额外排序 UI 与字段 |

未收到反对意见时，实现将按「推荐」列执行。

**确认结果（2026-11-21）**：D1–D9 全部按推荐执行，即逻辑目录、全局唯一文件名、单层目录、非空目录禁止删除、导入重名默认 409 改名、改名同步词源、Git 结构不变、本轮不做文件级权限、目录不做手工排序。

---

## 9. 自审修订记录（按 D1–D9 确认口径复核）

对 9 条决策逐条对照现有代码后，发现 4 处「文档与代码实际执行顺序/行为」不自洽，已在上文修订；无一条决策在代码里走不通：

| # | 自审发现 | 处理 |
|---|---|---|
| A1 | `init_db()` 中 `_migrate(conn)` 在 `_migrate_source_files(conn)` 之前（`database.py:573` vs `:579`），此时 `source_files.dir_id` 尚未创建；若让 `_migrate` 直接查表会 `Unknown column` | `_migrate` 的 `list_no → 文件名` 映射改为「表有 `list_no` 列则先读表，否则回退磁盘扫描」，不依赖 `dir_id`；已补 §5.1 |
| A2 | 原 §5.4 写「有冲突则中止迁移」，但本方案**不新增唯一索引**，中止没有技术依据，还会把无害脏数据升级为部署失败 | 改为只读告警、不中止；已改 §5.4 |
| A3 | 改名会同步 `words/word_sources/word_lists.source`，但 `word_lists.title`、`curriculum_name` 里可能残留旧文件名；`preview_url/download_url` 会随名字变化 | 明确「不改标题」为已知展示差异；已核实 URL 未被任何表持久化，无需修复；已补 §4.5 与 §8 验收说明 |
| A4 | 逻辑目录下文件列表提示语「把文件放入目录即可出现」会误导为可建子目录 | 提示语改为「直接放入的文件归入未分类」；已改 §4.8 |
| A5 | **（实现期发现，已修正）** 原方案写「重命名 = 改一行 + 同步 source」，但预览/下载按 `FILES_DIR/name` 直接寻址，只改数据库会让磁盘名、列表、下载地址三者错位 | 文件改名增加一次同目录 `os.replace`，失败回滚；移动目录仍不碰磁盘；已改 §1、§4.1、§4.5，并在验收里加"改名后旧名 404、新名可下载" |

另确认无冲突的点：

- **全局唯一文件名 + 逻辑目录**下，移动只改 `dir_id`，不需要动 `words.source`；只有改文件名才需要同步三张表，方案自洽。
- 路由 `GET/PATCH /api/files/{name}` 会吞掉 `dirs`、`name-check`，实现时把这两个路由声明在 `{name}` 之前即可（§3 C10、§6 已记录）。
- `upsert_source_file` 增加 `dir_id` 参数时用「`None` = 不改」语义，避免既有调用（如 `_backfill` 之外的路径）误把文件挪回未分类。
- MySQL `utf8mb4_unicode_ci` 下 `LOWER(name)` 预检覆盖不了重音等价（`café` / `cafe`），由 `IntegrityError → 409` 兜底，仍与 D2 一致。

---

## 10. 批量移动（后续增量）

页面多选后一次性移动到目标目录，沿用单文件口径：逻辑目录、移动不改磁盘、仅管理员、审计。

**接口**：`POST /api/files/batch-move`

```json
{ "names": ["List 19.pdf", "List 20.pdf"], "dir_id": 3 }
```

响应逐条给结果，HTTP 200 表示请求已被处理（不代表每个文件都成功）：

```json
{
  "dir_id": 3, "dir_name": "2024 秋季", "total": 2,
  "moved": 1, "unchanged": 1, "failed": 0, "skipped_duplicates": 0,
  "results": [
    { "name": "List 19.pdf", "ok": true, "moved": true, "dir_id": 3, "dir_name": "2024 秋季", "error": "" },
    { "name": "List 20.pdf", "ok": true, "moved": false, "dir_id": 3, "dir_name": "2024 秋季", "error": "" }
  ]
}
```

**边界处理**

| 情况 | 行为 |
|---|---|
| 批内重复选中同一文件 | 去重后只处理一次，`skipped_duplicates` 计数 |
| `names` 为空 / 超过 200 条 | 400，整批不执行 |
| 目标目录不存在或已被删除 | 404，整批不执行、不改任何行 |
| 单个文件已被删除或改名 | 该项 `ok=false`，`error` 说明"不存在，可能已被删除或改名"，其余文件继续 |
| 文件已在目标目录 | `ok=true`、`moved=false`，计入 `unchanged`，幂等 |
| 单个文件处理异常 | 该项 `ok=false`，`error` 为异常类型，其余文件继续；每项独立提交，互不回滚 |
| 非管理员 | 403（`require_admin`） |
| 审计 | 单条 `file.batch_move`，记录目标目录、文件名清单与 moved/unchanged/failed 计数 |

**页面用法**：管理员在文件下载页勾选文件（或点分组标题左侧复选框全选该组）→ 顶部批量条选择目标目录（含「未分类」）→「移动到」→ 弹窗显示成功 / 已在目标目录 / 失败明细。非管理员不显示复选框与批量条，体验与改动前一致。

---

## 附录 A：接口变更一览

| 方法 | 路径 | 状态 | 权限 |
|---|---|---|---|
| GET | `/api/files` | 改（新增 `id/dir_id/dir_name`） | 公开 |
| GET | `/api/files/dirs` | 新增 | 公开 |
| POST | `/api/files/dirs` | 新增 | admin |
| PATCH | `/api/files/dirs/{id}` | 新增 | admin |
| DELETE | `/api/files/dirs/{id}` | 新增 | admin |
| GET | `/api/files/name-check` | 新增 | admin（可放宽为 staff） |
| PATCH | `/api/files/{name}` | 新增 | admin |
| POST | `/api/files/batch-move` | 新增（逐条结果） | admin |
| DELETE | `/api/files/{name}` | 不变（detail 补 `dir_id`） | admin |
| POST | `/api/import/pdf/preview` | 改（`dir_id`、冲突字段） | admin |
| POST | `/api/import/pdf/commit` | 改（`dir_id`、`overwrite_existing`、冲突 409） | admin |

> 错误码（`FILE_NAME_TAKEN` 等）只是文档内的语义标签；接口沿用项目现有风格，统一返回 `{"detail": "中文提示"}`，前端直接展示 `detail`。

## 附录 B：涉及文件
- 后端：`backend/app/models.py`、`backend/app/database.py`、`backend/app/crud.py`、`backend/app/routers/files.py`、`backend/app/routers/import_pdf.py`、`backend/app/schemas.py`
- 前端：`frontend/src/views/Files.vue`、`frontend/src/views/Admin.vue`、`frontend/src/api/index.js`
- 文档/配置：`README.md`（文件下载与导入说明）；路径 A 下 `.gitignore`、`deploy.*` **不需要改动**
- 不涉及：`words`、`word_sources`、`word_lists` 的表结构（仅在改名时更新 `source` 字段值）
