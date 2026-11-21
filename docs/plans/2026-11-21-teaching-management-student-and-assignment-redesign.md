# 教学管理改造方案：批量作业、学生资料与启用/禁用

- 日期：2026-11-21
- 代码基线：`master`（`973554d docs: add daily review plan design`）
- 范围：教学管理（教师/管理员端）与作业链路，只出方案，不改业务代码
- 状态：**待确认，工作区未做任何业务改动**

---

## 1. 结论摘要

1. **批量布置作业**：新增 `POST /api/teacher/assignments/batch`，逐学生独立事务，返回「成功/失败明细」；单行「布置作业」保留，复用同一个弹窗组件。
2. **作业形式**：给 `assignments` 增加 `mode`（`mix | en2zh | zh2en`），与翻译练习现有三种模式完全一致；学生开练时由服务端强制使用作业上的 `mode`，不再取学生端当前选择。
3. **顺手修一个现存 bug**：作业练习当前固定按「混合」出题，但题量传的是单词数，混合模式会生成 2N 题再截断到 N 题，**实际只覆盖约一半单词，作业几乎永远无法完成**。本轮按形式计算题量（混合 = 2N），这是需求 1 能真正跑通的前提。
4. **作业时间**：新增 `start_at`（开始时间，可编辑、可做开始门槛），`due_at` 保留可编辑但本轮只做展示/过期提示，不做硬拦截；`assigned_at` 固定为创建时间不可改。
5. **取消作业**：只标记 `cancelled`，不删除；作业、单词快照、练习记录、答题明细全部保留；进行中的作业练习会话置为 `abandoned`；已产生的成绩与错题本不回退。
6. **学生资料**：新增 `stage_grade` 单字段（回填旧的阶段/年级），新增 `qq / wechat / email / phone` 四个非必填字段；`target_exam / target_date / textbook` 保留在库、从界面与写入接口移除。
7. **学生列表**：拆成「用户名」「姓名」两列，「阶段/年级」一列；状态改为独立列的 `el-switch`（启用/禁用，即时生效）；操作列调整为「详情 / 布置作业 / 编辑 / 重置密码」，不再放状态下拉。
8. **启用/禁用**：沿用 `users.status`（`active ↔ suspended`），现有 `deps.py` 每次请求都校验 `status == 'active'`，且状态接口已吊销全部令牌并放弃进行中会话，因此「即时生效」已具备，只需改前端交互与接口收口。
9. 所有数据库改动均为**加列/加表**，可幂等重复执行；不删列、不重写历史数据。

---

## 2. 现状核实

### 2.1 学生资料与列表

| 位置 | 现状 |
|---|---|
| `backend/app/models.py:137-154` | `student_profiles` 已有 `display_name / stage / grade / target_exam / target_date / textbook / notes` |
| `backend/app/models.py:118-134` | `users` 用 `status` 表示 `active / suspended / graduated` |
| `backend/app/routers/teacher.py:99-172` | 学生列表返回 `username / display_name / stage / grade / target_exam / target_date / textbook`，前端第一列把「姓名 + @用户名」合在一起 |
| `backend/app/routers/teacher.py:175-209` | 新建学生接收 `username, display_name, stage, grade, target_exam, target_date, textbook` |
| `backend/app/routers/teacher.py:212-260` | CSV 批量建号支持 `username, display_name, stage, grade, target_exam, target_date, textbook` |
| `backend/app/routers/teacher.py:307-350` | 状态接口支持 `active / suspended / graduated`，非 active 时吊销令牌并放弃 `interrupted` 会话 |
| `frontend/src/views/Teacher.vue:23-65` | 学生表列：学生（姓名+@用户名）、年级/阶段、状态、近 7 天、待复习、操作（详情/布置作业/重置密码/状态下拉） |
| `frontend/src/views/Teacher.vue:138-163` | 新建学生弹窗：阶段、年级两行；目标考试、目标日期、教材 |
| `frontend/src/views/Teacher.vue:165-186` | CSV 批量建号弹窗，表头写死旧字段 |

### 2.2 作业链路

| 位置 | 现状 |
|---|---|
| `backend/app/models.py:175-197` | `assignments` 有 `status`（已含 `cancelled`）、`assigned_at`、`due_at`、`target_count`、`lesson_id`，**没有 `mode`、没有开始时间** |
| `backend/app/routers/assignments.py:120-204` | 单学生布置：校验学生权限、词表、未完成重复作业，写入单词快照；**不接收形式** |
| `backend/app/routers/assignments.py:207-228` | 教师作业列表已返回 `student_name`，但前端 `Teacher.vue:78` 仍显示「学生 #id」 |
| `backend/app/routers/assignments.py:231-257` | 学生作业列表返回作业与完成度 |
| `backend/app/routers/practice.py:208` | 只接受 `mix / en2zh / zh2en` 三种模式 |
| `backend/app/routers/practice.py:229-253` | 作业开练：按快照 `word_ids` 出题，`count = len(items)`，**未读取作业形式** |
| `backend/app/services/distractor.py:85-151` | `mix` 会为每个单词生成「英→中 + 中→英」两道题，再按 `count` 截断 |
| `frontend/src/views/Quiz.vue:253-257` | 三种模式：混合、英→中、中→英 |
| `frontend/src/views/Quiz.vue:724-753` | 从作业进入练习时传的是学生端当前 `mode`（默认 `mix`） |
| `frontend/src/views/Assignments.vue:14-48` | 学生作业卡片只显示词数/截止时间，没有形式、开始时间 |
| `frontend/src/views/Teacher.vue:188-223` | 布置作业弹窗只支持单个学生、没有形式、没有开始时间 |

**已确认的现存问题**：作业以 `mix` 启动时 `count = 单词数 N`，但混合模式先生成 `2N` 题再截断到 `N`，导致约一半单词不会出现；而完成度按「答对过的不同单词数 / target_count」计算，因此作业长期无法完成。本轮必须一起修。

### 2.3 启用/禁用与登录控制

| 位置 | 现状 |
|---|---|
| `backend/app/routers/auth.py:44-49` | 登录校验密码后检查 `status != active`，拒绝登录并写入登录日志 `failure_reason = status` |
| `backend/app/deps.py:13-44` | 每次请求都 `join users` 并过滤 `status == 'active'`，非启用用户直接视为未登录（401） |
| `backend/app/routers/teacher.py:322-338` | 状态改为非 active 时吊销全部 `AuthToken`，并把 `interrupted` 练习置为 `abandoned` |
| `frontend/src/api/index.js:8-20` | 401 统一跳登录页；`/auth/me` 与 `/auth/login` 除外 |
| `backend/app/routers/audit.py:176-214` | 登录日志仅管理员可查；教师端只有操作日志 |

结论：禁用后「已登录会话立即失效」已经由**接口层依赖 + 令牌吊销**双重保证，不需要新增全局中间件。

### 2.4 迁移机制

`backend/app/database.py:252-277` 已有 `_table_columns / _add_column / _table_indexes / _ensure_index`，`init_db()` 在 `backend/app/database.py:615-629` 串行执行多个幂等迁移。本轮沿用同一模式，新增一个 `_migrate_student_and_assignment_fields(conn)` 即可，部署脚本无需改动。

---

## 3. 数据模型改动

### 3.1 字段总表

| 表 | 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `student_profiles` | `stage_grade` | `VARCHAR(64)` | `''` | 统一的「阶段/年级」单字段，界面唯一入口 |
| `student_profiles` | `qq` | `VARCHAR(32)` | `''` | 非必填 |
| `student_profiles` | `wechat` | `VARCHAR(64)` | `''` | 非必填 |
| `student_profiles` | `email` | `VARCHAR(128)` | `''` | 非必填 |
| `student_profiles` | `phone` | `VARCHAR(32)` | `''` | 非必填 |
| `assignments` | `mode` | `VARCHAR(8)` | `'mix'` | `mix / en2zh / zh2en`，与翻译练习一致 |
| `assignments` | `start_at` | `VARCHAR(32)` | `''` | 开始时间；空 = 立即开始 |
| `assignments` | `cancelled_at` | `VARCHAR(32)` | `''` | 取消时间，便于列表展示与追溯 |

> 时间字段继续使用项目现有的 `Asia/Shanghai` 字符串格式 `YYYY-MM-DD HH:mm:ss`，不引入时区库。

### 3.2 阶段/年级：三列并存还是合并

**选项**

- A. 保留 `stage`、`grade` 两列，界面只写 `grade`，读取时拼接。
  - 优点：零迁移。
  - 缺点：旧数据与新数据混在两列，长度只有 16，拼接后可能超长；「统一字段」名不副实，后续每个读点都要记得拼接。
- B. 把 `stage + grade` 合并写回 `grade`，清空 `stage`。
  - 优点：只用一个旧列。
  - 缺点：`grade` 只有 `VARCHAR(16)`，`初中 · 初二` 尚可，但历史脏数据可能超长被截断；对存量数据是破坏性更新。
- C. **新增 `stage_grade` 单字段，回填后界面只读写它；`stage/grade` 保留为历史列不再使用。**
  - 优点：不破坏历史、长度足够（64）、语义明确；回填可幂等；旧列仍可追溯。
  - 缺点：表里保留两个不再写入的旧列。
- D. 物理删除 `stage/grade`。
  - 不推荐：不可逆，影响导出/历史排障。

**推荐：C。** 回填规则（Python 侧执行，避免 MySQL/SQLite 拼接语法差异）：

```text
仅当 stage_grade 为空时：
  stage_grade = " · ".join([stage, grade] 中的非空值)[:64]
不修改 stage / grade 原值，保证可追溯与可重复执行。
```

### 3.3 目标考试 / 教材

- `target_exam / target_date / textbook` **保留在库中，不删列、不清空**。
- 新建、编辑、批量建号接口不再接收这三个字段；界面不再展示。
- 旧数据仍可通过数据库/后续导出查看；管理后台 `admin.py` 返回的旧字段可保留但不再写入。
- 理由：需求只要求界面去掉；历史数据可能仍有参考价值，删列风险高于收益。

### 3.4 作业形式与时间

- `mode`：创建时由老师选择，取值必须是 `mix / en2zh / zh2en`；历史作业默认 `mix`（与当前实际行为一致）。
- `start_at`：新增，空字符串表示不限制；**不复用 `assigned_at`**，避免「布置时间」被编辑后失去审计意义。
- `due_at`：已有字段，可编辑；本轮不改变「仅展示」的现状。
- `cancelled_at`：取消时写入，列表可显示「取消于 …」；取消是状态流转，不是删除。

### 3.5 迁移实现

在 `backend/app/database.py` 新增：

```python
def _migrate_student_and_assignment_fields(conn):
    _add_column(conn, "student_profiles", "stage_grade",
                "stage_grade VARCHAR(64) NOT NULL DEFAULT ''")
    _add_column(conn, "student_profiles", "qq",
                "qq VARCHAR(32) NOT NULL DEFAULT ''")
    _add_column(conn, "student_profiles", "wechat",
                "wechat VARCHAR(64) NOT NULL DEFAULT ''")
    _add_column(conn, "student_profiles", "email",
                "email VARCHAR(128) NOT NULL DEFAULT ''")
    _add_column(conn, "student_profiles", "phone",
                "phone VARCHAR(32) NOT NULL DEFAULT ''")
    _add_column(conn, "assignments", "mode",
                "mode VARCHAR(8) NOT NULL DEFAULT 'mix'")
    _add_column(conn, "assignments", "start_at",
                "start_at VARCHAR(32) NOT NULL DEFAULT ''")
    _add_column(conn, "assignments", "cancelled_at",
                "cancelled_at VARCHAR(32) NOT NULL DEFAULT ''")
```

回填放在 `init_db()` 的 Python 回填阶段（新增 `_backfill_stage_grade()`），只填空值，不清空旧列：

```text
for profile in StudentProfile:
    if (profile.stage_grade or "").strip():
        continue
    parts = [profile.stage.strip(), profile.grade.strip()] 非空
    if parts:
        profile.stage_grade = " · ".join(parts)[:64]
```

**存量数据影响矩阵**

| 数据 | 迁移后 |
|---|---|
| 旧学生有 `stage=初中, grade=初二` | 显示「初中 · 初二」，编辑时是一个输入框 |
| 旧学生只有 `stage` 或只有 `grade` | 原样迁入 `stage_grade` |
| 旧学生目标考试/教材 | 保留在库，界面不可见 |
| 旧作业 | `mode='mix'`、`start_at=''`（立即开始）、`cancelled_at=''` |
| 旧作业状态 `cancelled` | 保持不变，新列表正常显示「已取消」 |

---

## 4. 接口改动

### 4.1 学生相关

#### GET `/api/teacher/students`

返回项新增/调整：

```json
{
  "id": 12,
  "username": "kuzme",
  "display_name": "张三",
  "stage_grade": "初二",
  "qq": "12345678",
  "wechat": "zhangsan_wx",
  "email": "a@b.com",
  "phone": "13800000000",
  "status": "active",
  "teacher_id": 3,
  "due": 2,
  "week_sessions": 3,
  "week_answered": 60,
  "week_accuracy": 0.85,
  "last_active": "2026-11-21 10:00:00"
}
```

- `stage / grade / target_exam / target_date / textbook` 不再返回（如担心兼容，可临时保留，但前端不再使用）。
- 联系方式只在教师自己的学生/管理员范围内返回。

#### POST `/api/teacher/students`

请求体：

```json
{
  "username": "kuzme",
  "display_name": "张三",
  "stage_grade": "初二",
  "qq": "12345678",
  "wechat": "zhangsan_wx",
  "email": "a@b.com",
  "phone": "13800000000"
}
```

- 四个联系方式均可空字符串或省略。
- 不再接收 `stage / grade / target_exam / target_date / textbook`。
- 初始密码、首次改密、审计 `user.create` 保持不变。

#### PATCH `/api/teacher/students/{id}`（新增）

请求体为部分字段：

```json
{
  "display_name": "张三",
  "stage_grade": "初三",
  "qq": "",
  "wechat": "zhangsan_wx",
  "email": "a@b.com",
  "phone": "13800000000"
}
```

- 仅更新传入字段；空字符串表示清空。
- **本轮不允许修改 `username`**（登录身份，涉及唯一性与历史引用；如需改名单独评估）。
- 权限同现状：教师只能改自己名下学生，管理员可改全部；学生不存在返回 404。
- 审计：`user.update`，`detail` 只记录发生变化的字段名，不记录联系方式原值。

#### PATCH `/api/teacher/students/{id}/status`

- 入参只接受 `active` 或 `suspended`；`graduated` 不再作为新写入值（旧数据仍可读）。
- 禁用时：吊销全部令牌、把该学生 `interrupted` 的练习置为 `abandoned`（现有逻辑保留）。
- 启用时：只改状态，不自动登录、不恢复旧会话。
- 审计 `user.status` 增加 `from / to`。
- 额外保护：目标必须是 `role='student'` 且 `id != 操作者 id`；否则 400（结构上教师/管理员不可能是学生，但接口显式挡一层）。

#### POST `/api/teacher/students/bulk`

CSV 表头改为：

```text
username,display_name,stage_grade,qq,wechat,email,phone
```

- 兼容旧表头：如果存在 `stage`/`grade` 且 `stage_grade` 为空，则拼接为 `stage_grade`。
- `target_exam / target_date / textbook` 列即使出现也忽略，不报错。
- 仍按行返回错误明细，单行失败不影响其他行。

#### GET `/api/teacher/students/{id}/overview`

`profile` 改为返回 `stage_grade`，不再返回 `stage / grade / target_* / textbook`。

### 4.2 作业相关

#### POST `/api/teacher/assignments`（单学生，保留）

请求体新增 `mode`、`start_at`：

```json
{
  "student_id": 12,
  "word_list_id": 34,
  "title": "",
  "mode": "mix",
  "start_at": "",
  "due_at": "2026-11-30 23:59:59",
  "note": "",
  "lesson_id": null
}
```

- `mode` 缺省 `mix`；非法值 400。
- `start_at` 为空表示立即开始。
- 若 `start_at`、`due_at` 同时存在且 `due_at < start_at`，返回 400。
- 重复校验保持：同一学生 + 同一词表 + `assigned/in_progress` → 409。

#### POST `/api/teacher/assignments/batch`（新增）

请求体：

```json
{
  "student_ids": [12, 13, 14],
  "word_list_id": 34,
  "title": "",
  "mode": "mix",
  "start_at": "2026-11-22 08:00:00",
  "due_at": "2026-11-30 23:59:59",
  "note": ""
}
```

响应（HTTP 200，即使部分失败）：

```json
{
  "summary": { "total": 3, "created": 2, "failed": 1 },
  "created": [
    { "assignment_id": 101, "student_id": 12, "student_name": "张三" },
    { "assignment_id": 102, "student_id": 13, "student_name": "李四" }
  ],
  "failed": [
    { "student_id": 14, "student_name": "王五", "reason": "该学生已有此词表的未完成作业" }
  ]
}
```

规则：

- `student_ids` 去重、过滤不存在/已删除/非学生；人数上限 100，空列表 400。
- 词表不存在或无单词：整个请求 400，不进入逐学生循环。
- 每个学生使用 `db.begin_nested()` 独立事务；一个失败不拖累其他。
- 失败原因统一文案：`学生不存在`、`无权给该学生布置作业`、`学生已禁用`、`该学生已有此词表的未完成作业`、`作业时间不合法`。
- 成功后写一条 `assignment.bulk_create` 审计，`detail` 记录人数、词表、成功/失败学生 id 与原因；不逐条写 `assignment.create`，避免日志噪音。
- 已禁用学生默认不允许布置（返回失败原因），避免老师以为已生效但学生登不上。

#### PATCH `/api/teacher/assignments/{id}`（新增）

请求体（全部可选）：

```json
{
  "start_at": "2026-11-23 08:00:00",
  "due_at": "2026-12-01 23:59:59",
  "title": "周末巩固",
  "note": "重点看第 3 列"
}
```

语义：

- 仅 `assigned / in_progress` 可编辑；`completed / cancelled` 返回 400「已结束的作业不能修改」。
- 时间格式校验；两者同时非空时 `due_at >= start_at`。
- **本轮不提供作业形式编辑**：形式在创建时确定，创建后只读；确需换形式，取消后重新布置。这样避免「学生已做过一半、形式被改」的歧义。
- 审计 `assignment.update`，`detail` 记录 `old/new` 的 `start_at / due_at / title / note`（不记录 `note` 全文可只记录长度，按现有风格可记录全文）。

#### POST `/api/teacher/assignments/{id}/cancel`（新增）

请求体：

```json
{ "reason": "本周改上语法课" }
```

语义：

- 仅 `assigned / in_progress` 可取消；`completed` 返回 400；已取消则幂等返回当前状态。
- 置 `status='cancelled'`、`cancelled_at=now`、更新 `updated_at`。
- 把该作业关联且仍 `interrupted` 的 `PracticeSession` 置为 `abandoned`（与禁用学生一致），避免学生刷新后又恢复到已取消作业。
- **不删除任何数据**：`assignments / assignment_items / practice_sessions / practice_questions` 全部保留。
- 已产生的答题记录、正确数、错题本、个人统计**不回退**；`completed_count` 仍按历史答题计算，列表显示「取消时 12/136」。
- 取消后不再允许开始练习（现有 `start_session` 已检查 `status in (assigned, in_progress)`）。
- 取消后可以用同一词表重新布置（重复校验只看 `assigned/in_progress`）。
- 审计 `assignment.cancel`，记录原因、取消时完成度、进行中会话数。

#### GET `/api/teacher/assignments`

新增返回 `mode / start_at / cancelled_at / student_name`；前端列表用 `student_name` 替换「学生 #id」。

#### GET `/api/assignments/mine`

新增返回 `mode / start_at / cancelled_at`，学生端据此显示形式、开始时间、是否已取消。

#### POST `/api/practice/sessions`（作业分支调整）

在现有 `assignment` 分支内：

1. 校验 `start_at`：非空且当前时间早于 `start_at` → 400「作业尚未开始」。
2. 强制 `payload.mode = assignment.mode`（合法值兜底 `mix`）。
3. 强制关闭 `exclude_familiar / only_wrong / wrong_due`，作业必须覆盖全部快照单词。
4. 题量修正：
   - `en2zh / zh2en`：`count = len(items)`
   - `mix`：`count = len(items) * 2`
5. 不改变课时归属校验、并发练习 409、`force` 语义。

> 完成度口径不变：仍按「作业会话中原题答对过的不同单词数」累计，因此形式只影响题目数量与方向，不影响进度定义。

---

## 5. 作业形式与翻译练习的一致性

### 5.1 形式定义（唯一事实源）

| key | 名称 | 说明 | 每题方向 |
|---|---|---|---|
| `mix` | 混合 | 英→中 / 中→英 随机 | 每个单词两道 |
| `en2zh` | 英→中 | 看单词选中文释义 | 每个单词一道 |
| `zh2en` | 中→英 | 看中文选对应单词 | 每个单词一道 |

前端建议抽一个 `frontend/src/constants/practice.js`，导出 `PRACTICE_MODES`，`Quiz.vue` 与 `Teacher.vue` 共用，避免老师端与学生端文案/取值漂移；后端在 schema 层用白名单校验。

### 5.2 存储与开练

```text
老师创建作业 → assignments.mode 落库
学生点击「开始练习」→ /quiz?assignment=id
                   → POST /api/practice/sessions { assignment_id }
                   → 服务端读取 assignment.mode，覆盖客户端 mode
                   → 按 form 计算题量并生成题目
```

- 学生端作业卡片显示形式标签（如「混合 · 共 136 词」）。
- 学生端不再需要传 `mode`；即使传了也会被作业值覆盖。
- 已完成/已取消的作业不显示开始按钮。
- 未到 `start_at` 时按钮禁用并提示「xx 开始」。

---

## 6. 禁用登录的控制点

| 控制点 | 做法 | 是否需改动 |
|---|---|---|
| 登录校验 | `auth.py` 已有 `status != active` → 403，并写 `login_logs.failure_reason=status` | 不改 |
| 已登录会话 | `deps.get_optional_user` 每次请求都校验 `users.status=='active'`；状态接口同时吊销全部令牌 | 不改 |
| 接口统一拦截 | 所有受保护路由都依赖 `require_user/require_staff`，无需新增中间件；公开接口仍按游客处理 | 不改 |
| 前端体验 | 下一次接口请求返回 401 → axios 拦截器跳登录；登录页提示「账号已停用，请联系老师」 | 不改（验证即可） |
| 切换权限 | `require_staff` + `_profile_for`：教师只能操作自己名下学生，管理员可操作全部；目标必须为学生且不能是自己 | 收口状态值 |
| 审计 | `audit_logs` 记录 `user.status`（补充 from/to）；登录失败记录在 `login_logs` | 小改 |
| 状态枚举 | 前端只展示启用/禁用；`graduated` 旧数据显示为禁用，开关打开即 `active` | 见 D3 |

---

## 7. 前端交互设计

### 7.1 学生列表

```text
| 用户名 | 姓名 | 阶段/年级 | 状态(switch) | 近 7 天 | 待复习 | 操作 |
```

- 「用户名」「姓名」拆为独立列：姓名为空显示 `—`，不再用 `@username` 做副标题。
- 「状态」列使用 `el-switch`：
  - `active-value="active"`、`inactive-value="suspended"`。
  - 使用 `before-change` 发起请求，成功才切换，避免闪烁；失败保持原状态并提示。
  - 关闭（禁用）不弹二次确认，按需求「点击即切换、即时生效」；成功后提示「已禁用，该学生已退出登录」。
  - 旧 `graduated` 数据显示为关闭；开关打开后写 `active`。
- 「操作」列：`详情`、`布置作业`、`编辑`、`重置密码`，均为 `.mini` 按钮，宽度与原 4 项基本一致；不再放状态下拉。
- 移动端保持 `el-table` 横向滚动，不新增卡片式布局。

### 7.2 新建 / 编辑学生弹窗

共用一个弹窗组件，两种模式：

| 字段 | 新建 | 编辑 |
|---|---|---|
| 用户名 | 可填 | 只读 |
| 姓名 | 可填 | 可改 |
| 阶段/年级 | 单输入，placeholder「如：初二」 | 同左 |
| QQ | 可填 | 可改 |
| 微信 | 可填 | 可改 |
| 邮箱 | 可填 | 可改 |
| 电话 | 可填 | 可改 |

- 删除「目标考试 / 日期」「教材」两组表单项。
- 联系方式全部非必填；仅做格式校验，不做唯一性校验（同一家长手机号可对应多个学生）。
- 保存按钮 loading 防重复提交；成功后刷新列表并关闭弹窗。

### 7.3 布置作业弹窗（单个 / 批量共用）

| 字段 | 单个（行内进入） | 批量（页头进入） |
|---|---|---|
| 学生 | 预选当前学生，只读 | 多选 `el-select multiple filterable`，已选人数提示 |
| 词表 | 下拉 | 下拉 |
| 形式 | 三选一（混合/英→中/中→英） | 同左 |
| 开始时间 | datetime，可空 | 同左 |
| 截止时间 | datetime，可空 | 同左 |
| 标题 | 可空 | 同空 |
| 备注 | 可空 | 同左 |

- 页头新增「批量布置作业」按钮，与「CSV 批量建号」「+ 新建学生」并列。
- 批量选择中，已禁用学生置灰并标注「已禁用」，不可选；服务端仍会兜底拒绝。
- 提交后：单个直接提示成功；批量弹出结果小窗，列出失败学生与原因，成功仅显示数量。
- 词表下拉继续复用 `GET /api/word-lists`，空词表不在列表中。

### 7.4 已布置作业列表

列建议：

```text
| 作业（标题 + 学生姓名） | 形式 | 状态 | 完成度 | 时间（开始/截止） | 操作 |
```

- 「学生 #id」改为真实姓名。
- 形式显示中文标签。
- 时间列分两行：`开始 2026-11-22 08:00` / `截止 2026-11-30 23:59`，空值显示「立即开始」「不限」。
- 操作：
  - `编辑`：仅 `assigned / in_progress` 显示；打开时间/标题/备注弹窗（形式只读展示）。
  - `取消作业`：二次确认，提示「已产生的练习记录会保留，学生将无法继续」。
  - `completed / cancelled` 行不显示编辑与取消。
- 取消行状态用现有 `.status.cancelled` 样式，可加「取消于 …」副标题。

---

## 8. 边界与风险

| # | 场景 | 处理 | 风险/备注 |
|---|---|---|---|
| 1 | 批量布置部分学生失败 | 逐学生 savepoint，返回成功/失败明细；HTTP 200 | 不做全量回滚，避免一个重复毁掉整批 |
| 2 | 同一学生重复布置同一词表 | 按现有规则拒绝，批量时记为该学生失败原因 | 应用层校验无数据库唯一约束，并发下仍可能重复；当前单教师场景可接受 |
| 3 | 学生已被禁用仍被批量选中 | 服务端拒绝并返回「学生已禁用」 | 前端同时置灰，双保险 |
| 4 | 取消已开始的作业 | 允许；标记取消、放弃进行中会话、保留全部记录 | 已答题目仍计入完成度与统计，不回退 |
| 5 | 取消已完成的作业 | 拒绝（400） | 如需撤销请重新布置 |
| 6 | 编辑时间导致 `due_at < start_at` | 400 拒绝 | 前端同时校验 |
| 7 | 截止时间已过 | 本轮仅展示/标红，不硬拦截 | 避免旧作业突然锁死学生；后续可加开关 |
| 8 | 开始时间未到 | 学生端按钮禁用；服务端 400 | 进行中的旧会话不受影响 |
| 9 | 联系方式格式不合法 | 后端轻量校验 + 前端提示；空值放行 | 不做唯一性校验；不引入 `EmailStr` 依赖 |
| 10 | 禁用管理员自己 | 状态接口只接受学生目标，且禁止 `id == 操作者` | 当前界面不会出现该入口，接口仍挡一层 |
| 11 | 学生正在答题时被禁用 | 当前请求可能成功返回，下一次请求 401；令牌吊销 + 会话 abandoned | 不会产生脏数据；学生需重新登录 |
| 12 | 作业形式与已有练习记录 | 形式创建后不可改；已生成题目不受影响 | 避免半途换形式造成题量/进度歧义 |
| 13 | `mix` 题量翻倍 | 服务端按 `2N` 出题 | 同时修复现存「作业做不完」问题，需在验收中重点验证 |
| 14 | 作业单词被删除 | `target_count` 不会自动减少，可能无法完成 | 现有行为；本轮不改，必要时取消后重布置 |
| 15 | 旧作业无 `start_at` | 视为立即开始 | 不做历史回填 |
| 16 | 联系方式属于个人信息 | 只在教师本人学生/管理员范围返回；审计不记录值 | 教师之间不可见 |
| 17 | 批量人数过多 | 上限 100，超出 400 | 防止一次请求生成过多快照与日志 |

---

## 9. 连带事项建议

| 编号 | 事项 | 为什么相邻 | 优先级 | 本轮建议 |
|---|---|---|---|---|
| A1 | 作业列表显示学生姓名、形式、开始/截止、编辑/取消入口 | 需求 1 的可见结果，不做等于功能只做了一半 | P0 | **做** |
| A2 | 学生端作业卡片显示形式/开始时间，未开始禁用 | 否则老师设了开始时间学生无感知 | P0 | **做** |
| A3 | 修复混合模式作业题量（`2N`） | 不做则新形式上线后作业仍无法完成 | P0 | **做** |
| A4 | CSV 批量建号支持 `stage_grade` 与四个联系方式 | 新建支持了、批量不支持会造成两套字段 | P1 | **做** |
| A5 | 作业变更留痕：用 `audit_logs` 记录 old/new | 已有 `assignment.create` 审计，补 update/cancel 成本极低 | P1 | **做** |
| A6 | 管理后台账号列表补充 `stage_grade`、停止写入旧字段 | 避免管理员新建学生与教师端字段分叉 | P1 | **做（仅后端字段，不改页面）** |
| A7 | 学生详情弹窗展示阶段/年级与联系方式 | 编辑入口已做，详情里看不到会显得割裂 | P1 | **做（低成本）** |
| A8 | 教师端学生列表搜索/状态筛选/排序 | 学生多时有用，但当前规模可先不做 | P2 | 不做 |
| A9 | 学生资料 CSV 导出（含联系方式） | 涉及 PII 与权限口径，需单独设计 | P2 | 不做 |
| A10 | 教师端查看名下学生的登录失败日志 | 禁用一个学生后老师想知道「他有没有尝试登录」 | P2 | 不做（管理员已有登录日志） |
| A11 | 专用作业变更表 + 时间线 UI | 比审计日志更直观，但需要新表与新页面 | P2 | 不做（A5 已够用） |
| A12 | 重复布置的「重新布置 / 覆盖」入口 | 教师高频操作可能是换词表重留 | P2 | 不做 |
| A13 | 批量布置按批撤销 | 需要批次 id，当前模型没有 | P3 | 不做 |
| A14 | 作业截止前站内提醒 | 需要新的通知机制 | P3 | 不做 |
| A15 | 联系方式点击复制 / mailto | 纯体验增强 | P3 | 不做 |

---

## 10. 待确认清单

> 以下每项给出选项与推荐，确认后按推荐值实施；如需调整请直接点名编号。

**D1 阶段/年级存储**

- A. 复用 `grade`，界面单输入（长度 16 有截断风险）
- B. **新增 `stage_grade`，回填旧两列，旧列保留不用（推荐）**
- C. 物理删除 `stage/grade`（不推荐）

**D2 目标考试 / 教材**

- A. **保留列，仅从界面与写入接口移除（推荐）**
- B. 保留列并从所有接口返回中移除
- C. 物理删除（不推荐）

**D3 状态模型**

- A. **保留 `active/suspended/graduated`，界面只做 `active ↔ suspended`，旧 `graduated` 显示为禁用（推荐）**
- B. 迁移 `graduated → suspended`，全库只留两态
- C. 新增独立 `enabled` 布尔字段，与生命周期状态并存（不推荐，双事实源）

**D4 作业开始时间**

- A. **新增 `start_at`，`assigned_at` 不可改（推荐）**
- B. 复用 `assigned_at` 作为开始时间（会失去布置时间审计语义）
- C. 不做开始时间，只编辑截止时间（无法满足「开始/截止等」）

**D5 截止时间是否硬拦截**

- A. **本轮只展示与过期提示，不拦截（推荐）**
- B. 过期后服务端拒绝开始（可能锁死旧作业）
- C. 过期后允许完成但标记逾期（需要额外状态）

**D6 取消语义**

- A. **标记 `cancelled` + 放弃进行中会话 + 保留全部记录（推荐）**
- B. 物理删除作业及快照（不推荐）
- C. 仅标记状态，不处理进行中会话（学生可能继续做）

**D7 作业形式是否可编辑**

- A. **创建时确定，之后只读；换形式请取消后重布置（推荐）**
- B. 随时可改（只影响新会话）
- C. 仅在没有任何练习记录时可改（实现成本更高）

**D8 编辑学生是否允许改用户名**

- A. **本轮不允许，只改姓名/阶段/联系方式（推荐）**
- B. 允许改，需唯一校验与审计

**D9 联系方式校验强度**

- A. **宽松：QQ 5-12 位数字、微信 1-32、邮箱基础正则、电话 6-20 位数字/加号/横线（推荐）**
- B. 严格：大陆手机号 11 位、邮箱强校验
- C. 完全不做格式校验

**D10 状态切换是否二次确认**

- A. **不确认，点击即生效，失败回滚（按需求推荐）**
- B. 禁用时二次确认，启用不确认
- C. 两个方向都确认

**D11 批量布置失败策略**

- A. **逐学生独立事务，返回明细，HTTP 200（推荐）**
- B. 遇到第一个失败即整体回滚
- C. 重复项静默跳过，不提示

**D12 作业变更留痕**

- A. **本轮用 `audit_logs` 记录 `assignment.update/cancel` 的 old/new（推荐）**
- B. 新建 `assignment_changes` 追加表（更完整，成本更高）
- C. 不记录

**D13 学生列表操作列布局**

- A. **状态独立为 switch 列；操作列 = 详情 / 布置作业 / 编辑 / 重置密码（推荐）**
- B. 操作列保留状态下拉，新增「编辑」变成 5 项（拥挤）
- C. 编辑放进详情弹窗（入口更深）

---

## 11. 实施顺序（确认后）

1. **数据库与模型**：新增字段、迁移函数、回填函数；`models.py / database.py`。
2. **学生接口**：列表字段、创建、编辑、状态收口、批量 CSV、总览字段。
3. **作业接口**：单建/批量建、编辑、取消、列表字段、学生端列表字段。
4. **练习链路**：作业 `mode` 覆盖、`start_at` 门槛、混合模式题量修正。
5. **前端学生列表与弹窗**：拆列、switch、新建/编辑共用弹窗、CSV 文案。
6. **前端作业弹窗与列表**：批量选择、形式、时间、编辑/取消、结果提示。
7. **常量统一**：抽出 `PRACTICE_MODES` 供两页共用。
8. **构建与验证**：`init_db.py` 连跑两次、前端构建、隔离端口冒烟。

### 验证清单

- [ ] `python scripts/init_db.py` 在已有库连续执行两次均成功，无重复列/重复数据。
- [ ] 新建学生：只填用户名可成功；四个联系方式可空；阶段/年级单行保存正确。
- [ ] 编辑学生：改名/阶段/联系方式即时生效；用户名不可改；无权教师 403。
- [ ] 列表：用户名、姓名分列；旧数据阶段/年级正确回填显示。
- [ ] 状态 switch：关闭后立即无法登录；已登录学生下一次请求 401；令牌已吊销；审计有 from/to。
- [ ] 批量布置 3 人（含 1 个重复/禁用）：返回 2 成功 1 失败，失败原因准确。
- [ ] 作业形式：`en2zh / zh2en / mix` 分别开练，题目方向与数量正确；`mix` 覆盖全部单词。
- [ ] 开始时间：未到时间学生端禁用、接口 400；到点后可开始。
- [ ] 编辑时间：`due < start` 被拒绝；正常编辑学生端即时可见。
- [ ] 取消：进行中作业取消后学生端不可开始；历史练习记录、完成度、错题本均保留。
- [ ] 权限：教师 A 不能编辑/布置教师 B 的学生；管理员可操作全部。
- [ ] 回归：重置密码、学生详情、每日复习计划、排课页学生姓名显示不受影响。
- [ ] `frontend` 构建成功并同步 `backend/dist`；部署到目标机时按现有流程重新构建。

---

## 12. 验收标准

1. 老师在同一个弹窗里可一次给多名学生布置同一词表作业，并能选择与翻译练习完全一致的形式。
2. 布置后可在作业列表中修改开始/截止时间与标题备注，可取消作业；取消不清空任何历史。
3. 学生列表能分别看到用户名和姓名；新建/编辑学生只保留一行阶段年级，并支持四项联系方式。
4. 状态为 switch，启用/禁用点击即生效；禁用后该学生无法登录，已登录会话立即失效。
5. 数据库迁移可重复执行，旧数据不丢失，旧字段仍可追溯。
6. 无新增依赖、无新框架；不改变排课、每日复习计划、日志页等其他模块的行为。
