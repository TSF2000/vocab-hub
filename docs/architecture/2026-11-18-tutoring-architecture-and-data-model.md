# vocab-hub 小规模辅导场景：架构与数据模型方案

- 日期：2026-11-18
- 版本：v1.1（补充排课、审计与访问日志）
- 代码基线：`68a595b`
- 场景：一对一 / 小规模个人辅导，学生覆盖小学、初中、高中、雅思；初期百人以内，后续可能增长。
- 范围：只做架构与数据模型设计，不改代码。
- 审查记录：[2026-11-18-tutoring-architecture-review.md](./2026-11-18-tutoring-architecture-review.md)（v1.1 严格审查，含必须修正项与待澄清项）。

## 0. 结论摘要

1. **角色从两级扩为三级**：`admin`（系统运营）、`teacher`（教师）、`student`（学生）。教师通过 `teacher_students` 关系访问名下学生，跨教师不可见。
2. **学生档案与账号分离**：`users` 只负责登录，`student_profiles` 存学段、年级、目标考试、教材、考试日期。
3. **必须引入「课程 / 词表 / 作业」三层**：`curricula`（教材或课程）→ `word_lists`（List/单元）→ `assignments`（发给某个学生的作业，含词表快照）。现有全局 `words.list_no + source` 只能作为过渡。
4. **进度按学生独立**：单词、标记、练习会话本来就按 `user_id` 隔离；新增 `assignment_id` 到练习会话，作业完成度按「会话 + 作业词表快照」计算，不另存一份进度。
5. **教师侧先做读，不急着做重统计**：百人以内实时聚合完全够用；加几个组合索引即可，不需要缓存、Redis 或读写分离。
6. **现在必须改的是关系与归属**：角色、师生关系、课程/词表/作业、`assignment_id`、强制改密。这些字段一旦有学生数据再补，会产生大量回填和权限返工。
7. **可以等的**：家长角色、班级/小组、单词级 CEFR 标签、多例句、统计物化表、Redis、读写分离、对象存储。
8. **排课独立成层**：`lessons` + `lesson_changes`，按教师/学生做时段重叠校验；周视图先用原生 Vue 网格，不引入日历库。排课放在「第一批学生进来后、第一节上课前」，若首批学生马上开课则并入阶段 0 同一版本。
9. **审计分两类**：`login_logs` 记登录成功/失败与 IP/UA，`audit_logs` 记关键操作；两张表只追加。登录日志属于阶段 0 安全基线，操作日志表随功能逐步接入，查询与脱敏在阶段 1 做。IP 默认仅管理员可见完整值，教师看名下学生时脱敏。

---

## 1. 现状基线

| 能力 | 当前实现 | 对新场景的限制 |
|---|---|---|
| 账号 | `users.role` 只有 `admin/user`（`backend/app/models.py:46`） | 没有教师角色，无法表达「老师看学生」 |
| 账号管理 | 仅管理员可建号、逻辑删除（`backend/app/routers/admin.py:16-100`） | 教师无法自助建学生；无强制改密、重置密码、停用状态 |
| 权限 | `require_admin` / `require_user`（`backend/app/deps.py`） | 没有「教师可读名下学生」的中间层 |
| 词库 | 全局 `words`，靠 `list_no` 与 `source` 组织（`backend/app/models.py:17-31`） | 没有课程/词表实体，无法分配、无法按学段组织 |
| 熟词/错题 | `word_marks` 按 `user_id` 隔离（`models.py:121-136`） | 已满足学生独立进度，可直接复用 |
| 练习 | `practice_sessions/practice_questions` 按用户、逐题落库（`models.py:67-118`） | 会话没有作业归属，无法算某次作业完成度 |
| 统计 | 只有学生自己的 `/api/stats/overview`（`backend/app/routers/stats.py`） | 没有教师视角的聚合接口 |
| 内容难度 | 只有 `list_no`、`source` | 没有学段、考试、CEFR 等标签 |
| 部署 | systemd 单进程 uvicorn（`deploy.sh:222`）；启动时建表 + 后台预热音频/音标（`backend/app/main.py:68-102`） | 多 worker 时迁移和后台任务会重复执行；音频单飞是进程内锁 |

现有数据模型可以直接支撑「学生独立练习」，真正缺的是**组织层**（谁属于谁、学什么、作业是什么）和**访问边界**。

---

## 2. 目标架构

### 2.1 角色与关系

```text
admin（系统运营）
  └─ 管理教师账号、全局词库、系统配置

teacher（教师）
  ├─ teacher_students ── student（学生）
  ├─ curricula / word_lists（自己或共享的课程）
  └─ assignments（发给名下学生的作业）

student（学生）
  ├─ student_profiles（学段、目标、考试日期）
  ├─ word_marks / practice_sessions（自己的进度与历史）
  └─ assignments（只读自己的作业）
```

- 一名教师带多个学生；`teacher_students` 是多对多关系表，支持转班/换老师历史。
- 初期建议 **一个学生只有一个「当前主教师」**，但表结构允许多个关系，避免以后换老师丢历史。
- 家长/旁听：**本期不做**。如果未来要做，增加 `guardians` 与 `guardian_students`，只读权限，不参与练习数据写入。

### 2.2 课程与词表分层

```text
curricula（教材/课程）
  └─ word_lists（List 1、List 2、Unit 3…）
        └─ word_list_items（词表包含哪些词）
              └─ words（全局词条）

assignments（作业）
  ├─ student_id + word_list_id
  └─ assignment_items（创建时的词表快照）
```

为什么需要这三层：

- 现有 `words.list_no` 是「词属于哪个 List」，但没有「这个 List 属于哪本教材/哪个学段」。
- 同一份词表可以发给多个学生，但作业进度必须各自独立；`assignments` 一行一个学生，天然独立。
- 词表后续会改（加词、删词、换例句）。作业需要**快照**才能保证「这次作业 20 个词」不会因为词表编辑而变成 22 个。
- 未来如果出现班级/小组，只需在 `assignments` 增加可选的 `group_id`，不必推翻学生维度。

### 2.3 作业与练习的归属

- `assignments` 描述「谁、什么时候、练哪份词表、截止到什么时候」。
- `practice_sessions` 增加可空 `assignment_id`：学生从作业入口开始练习时写入。
- 作业完成度 = 该作业下 `assignment_items` 中「已在带 `assignment_id` 的会话里答对过」的词数 / 总词数。
- 学生自己从「练习」页自由练习不归属作业，不计入作业完成度；教师能看到两类数据，但分开统计。

---

## 3. 数据模型

### 3.1 新增/调整表

#### users（调整）

| 字段 | 类型 | 说明 |
|---|---|---|
| `role` | String(16) | `admin` / `teacher` / `student`；现有 `user` 迁移为 `student` |
| `status` | String(16) | `active` / `suspended` / `graduated`，默认 `active` |
| `must_change_password` | Boolean | 首次登录/重置后强制改密 |
| `created_by` | Integer | 创建者 user_id，便于教师自查与学生归属 |
| `deleted_at` | String(32) | 保留逻辑删除；结课优先用 `status=graduated` |

> 建议保留 `deleted_at` 表示「删除账号」，`status` 表示「业务状态」。不要把结课当成删除。

#### student_profiles（新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `user_id` | PK/FK | 一对一关联 `users.id` |
| `display_name` | String(64) | 学生姓名/昵称 |
| `stage` | String(16) | `primary` / `junior` / `senior` / `ielts` / `adult` |
| `grade` | String(16) | 小学三年级、初二、高三等，允许空 |
| `target_exam` | String(64) | 中考、高考、雅思、KET/PET 等 |
| `target_date` | String(32) | 目标考试日期，允许空 |
| `textbook` | String(128) | 当前教材，允许空 |
| `timezone` | String(32) | 默认 `Asia/Shanghai` |
| `notes` | Text | 教师备注，学生不可见 |
| `created_at` / `updated_at` | String(32) | 时间戳 |

#### teacher_students（新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `teacher_id` | FK users | 教师 |
| `student_id` | FK users | 学生 |
| `status` | String(16) | `active` / `ended` |
| `is_primary` | Boolean | 是否主教师；初期每个学生只允许一个 active primary |
| `started_at` / `ended_at` | String(32) | 关系起止 |
| `note` | String(255) | 转班/备注 |

索引：`(teacher_id, status)`、`(student_id, status)`；唯一约束建议 `(teacher_id, student_id, status)` 或由业务保证同一学生只有一个 active primary。

#### curricula（新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `name` | String(128) | 教材/课程名，如「人教版八年级上」「雅思核心词汇」 |
| `stage` | String(16) | 学段标签 |
| `owner_user_id` | Integer nullable | 教师私有课程；空表示全局共享 |
| `status` | String(16) | `active` / `archived` |
| `description` | Text | |
| `created_at` | String(32) | |

#### word_lists（新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `curriculum_id` | FK | 所属课程 |
| `title` | String(128) | 如「List 25」「Unit 3」 |
| `stage` | String(16) | 冗余学段，便于筛选 |
| `list_no` | Integer | 兼容现有编号 |
| `source` | String(255) | 兼容现有来源文件 |
| `order_no` | Integer | 课程内顺序 |
| `status` | String(16) | `active` / `archived` |
| `created_at` | String(32) | |

索引：`(curriculum_id, order_no)`、`stage`、`source`。

#### word_list_items（新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `word_list_id` | FK | |
| `word_id` | FK words | |
| `seq` | Integer | 词表内顺序 |

唯一约束 `(word_list_id, word_id)`，索引 `word_id`。

> 迁移方式：按现有 `words.list_no + source` 生成默认课程「历史词库」与对应 `word_lists`，再按 `words.id` 填充 `word_list_items`。`words.list_no/source` 保留一个版本周期用于回退，不立即删除。

#### assignments（新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `teacher_id` | FK users | 布置人 |
| `student_id` | FK users | 学生；未来可加 `group_id` |
| `word_list_id` | FK word_lists | 来源词表 |
| `title` | String(128) | 作业标题 |
| `status` | String(16) | `assigned` / `in_progress` / `completed` / `cancelled` |
| `assigned_at` / `due_at` | String(32) | 布置与截止 |
| `target_count` | Integer | 快照词数，冗余便于列表展示 |
| `note` | Text | 教师备注 |
| `created_at` / `updated_at` | String(32) | |

索引：`(student_id, status)`、`(teacher_id, status)`、`(due_at)`。

#### assignment_items（新增，建议做）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `assignment_id` | FK | |
| `word_id` | FK words | |
| `seq` | Integer | |

唯一约束 `(assignment_id, word_id)`。

> 这是「作业快照」。没有它，词表后续增删会让历史作业完成度漂移；有了它，作业一旦布置就不可变。对百人规模，存储成本可以忽略。

#### practice_sessions（调整）

| 字段 | 类型 | 说明 |
|---|---|---|
| `assignment_id` | Integer nullable, index | 从作业入口开始的会话归属；自由练习为空 |

#### word_lists / words 的内容标签（调整）

- 本期先加 `word_lists.stage`，解决「按学段筛选词表」。
- `words` 暂不加难度列；后续可加 `level`（CEFR/学段）与 `tags`（考试、主题），或独立 `word_tags` 表。
- 例句难度：现有 `example_en/example_zh` 是一条全局例句。若同一词要给小学和雅思不同例句，后续新增 `word_examples`（word_id、stage、example_en、example_zh、source），本期不做。

### 3.2 关系图

```text
users(teacher) 1 ── n teacher_students n ── 1 users(student)
users(student) 1 ── 1 student_profiles
users(teacher) 1 ── n curricula
curricula 1 ── n word_lists 1 ── n word_list_items n ── 1 words
users(teacher) 1 ── n assignments n ── 1 word_lists
assignments 1 ── n assignment_items n ── 1 words
assignments 1 ── n practice_sessions
users(student) 1 ── n practice_sessions / word_marks
users(teacher) 1 ── n lessons n ── 1 users(student)
lessons 1 ── n lesson_changes
lessons 1 ── n assignments
lessons 1 ── n practice_sessions
users 1 ── n login_logs / audit_logs
```

### 3.3 不需要新增的表（现在）

- 不需要单独的「学生进度表」：完成度从 `practice_sessions.assignment_id + assignment_items + practice_questions` 派生。
- 不需要「作业进度快照表」：作业完成是一次性计算，百人规模实时算足够；如果以后慢，再加 `assignment_progress` 物化表。
- 不需要「教师-词表权限表」：用 `curricula.owner_user_id` + `word_lists.curriculum_id` 即可表达「全局共享 / 教师私有」。

### 3.4 v1.1 新增表（排课与审计）

- 排课：`lessons`、`lesson_changes`，以及 `assignments.lesson_id`、`practice_sessions.lesson_id` 两个可空外键，详见第 9 节。
- 审计：`login_logs`、`audit_logs`，两张只追加表，不改现有业务表，详见第 10 节。

---

## 4. 权限模型

### 4.1 目标权限矩阵

| 资源 / 操作 | 游客 | 学生 | 教师 | 管理员 |
|---|---|---|---|---|
| 浏览全局词库、词典、发音 | 可 | 可 | 可 | 可 |
| 自己的熟词/错题、练习、历史 | 不可 | 可 | 可（自己的） | 可（自己的） |
| 查看/修改自己的档案 | 不可 | 可（部分） | 可 | 可 |
| 查看名下学生档案与学习数据 | 不可 | 不可 | 可（仅 active 关系） | 可（全部，建议只读或审计） |
| 查看非名下学生 | 不可 | 不可 | 不可 | 可 |
| 创建/停用学生账号 | 不可 | 不可 | 可（仅自己名下） | 可 |
| 重置学生密码 | 不可 | 不可 | 可（仅自己名下，需审计） | 可 |
| 创建/编辑课程与词表 | 不可 | 不可 | 可（自己的；全局词库需管理员） | 可 |
| 布置/修改作业 | 不可 | 不可 | 可（仅自己名下学生） | 可 |
| 查看/修改排课 | 不可 | 只读自己的课表 | 可（仅自己名下学生） | 可（全部） |
| 查看登录/操作日志 | 不可 | 不可（本期） | 仅自己与名下学生，IP 脱敏 | 全部，完整 IP |
| 学生提交作业 | 不可 | 可（自己的） | — | — |
| 全局词库增删改、PDF 导入 | 不可 | 不可 | 建议不可（或仅自己的课程） | 可 |
| 教师账号管理、系统配置 | 不可 | 不可 | 不可 | 可 |
| 家长/旁听 | 本期不做 | — | — | — |

### 4.2 对现有接口的影响

- `require_admin` 继续保留给：全局词库写入、PDF 导入、文件删除、教师账号管理。
- 新增依赖：
  - `require_teacher`：教师或管理员。
  - `require_staff`：教师或管理员（用于共用读接口）。
  - `ensure_student_access(current_user, student_id)`：教师必须存在 active `teacher_students` 关系；管理员直接通过；学生只能访问自己。
- 现有按用户隔离的接口（marks、practice、history、stats）不需要改语义，只增加「教师代查」入口：
  - 建议新增 `/api/teacher/students/{id}/...`，内部复用现有查询函数，显式传 `user_id=student_id`，不要在前端直接改 `user_id` 参数。
- 教师访问学生历史时，**默认只读**；不提供「教师代练/代改标记」，避免污染学生数据。
- 管理员是否可看全部学生数据：建议可看，但所有跨学生访问写审计日志；若客户更看重隐私，可改为「管理员仅管理账号，不读学习数据」。这是待拍板项。

### 4.3 前端影响

- 路由守卫从 `isAdmin` 扩展为 `isTeacher || isAdmin`，新增 `/teacher`、`/teacher/students/:id`、`/teacher/assignments`、`/teacher/schedule`。
- 顶栏按角色显示入口：学生看到「练习/复习/历史/我的课表」，教师多一个「教学工作台」。
- 管理员保留「词库管理」「账号管理」。

---

## 5. 教师侧视角

### 5.1 页面

| 页面 | 内容 | 优先级 |
|---|---|---|
| `/teacher` 工作台 | 名下学生列表：今日/7 天答题量、正确率、待复习、最近活跃、作业完成率；按学段/状态筛选 | P0 |
| `/teacher/students/:id` 学生详情 | 概览、趋势、卡住的词、最近练习、作业列表、账号操作 | P0 |
| `/teacher/assignments` 作业管理 | 布置词表、截止日期、完成情况、批量催办（站内提示） | P0/P1 |
| `/teacher/schedule` 排课 | 周/日视图、创建与调课、请假/补课、课时详情（作业与练习） | P1（首节课前） |
| `/teacher/curricula` 课程与词表 | 课程/词表浏览、创建私有词表、分配 | P1 |
| `/teacher/accounts` 账号 | 批量导入、重置密码、停用/结课 | P0 |

### 5.2 接口

```text
GET  /api/teacher/students?stage=&status=&page=
GET  /api/teacher/students/{id}/overview?days=7|30
GET  /api/teacher/students/{id}/sessions?page=
GET  /api/teacher/students/{id}/wrong-words?limit=20&sort=wrong_count|recent
GET  /api/teacher/students/{id}/assignments
GET  /api/teacher/assignments?status=&student_id=
POST /api/teacher/assignments
PATCH /api/teacher/assignments/{id}
GET  /api/teacher/schedule?from=&to=&student_id=
POST /api/teacher/lessons
PATCH /api/teacher/lessons/{id}
POST /api/teacher/lessons/{id}/makeup
GET  /api/teacher/students/{id}/lessons
POST /api/teacher/students/bulk
POST /api/teacher/students/{id}/reset-password
PATCH /api/teacher/students/{id}/status
```

### 5.3 统计怎么算才不拖慢

**百人以内：实时聚合即可，不需要缓存。**

- 学生列表：一次 `GROUP BY user_id` 聚合最近 7/30 天会话，避免每个学生一次查询。
- 待复习：`word_marks` 按 `user_id` 聚合 `kind='wrong' AND due_at<=now`。
- 卡住的词：`practice_questions` join `practice_sessions`，按 `user_id, word_id` 统计错误次数，取前 N；可用窗口函数（MySQL 8）一次取每生前 20。
- 作业完成度：`assignments` + `assignment_items` + 带 `assignment_id` 的会话，按 `assignment_id` 聚合。

**必须补的索引**（按收益排序）：

1. `practice_questions(session_id, kind, is_correct)`：教师统计按会话过滤。
2. `practice_sessions(assignment_id)`：作业完成度。
3. `word_marks(user_id, kind, due_at)`：待复习。
4. `assignments(student_id, status)`、`assignments(teacher_id, status)`。
5. `teacher_students(teacher_id, status)`。

**以后什么时候需要缓存/物化**：

- 教师工作台 P95 超过 500ms，或学生数超过 1000 且工作台被频繁刷新。
- 再做 `student_daily_stats(user_id, date, answered, correct, due, ...)`，每天离线汇总；不要提前上 Redis。
- 读多写少的词库/词典可以走浏览器缓存或 CDN；学习数据是写后立即读，缓存收益低。

---

## 6. 内容分层（学段/难度）

### 6.1 推荐结构

- **课程级**：`curricula.stage`（小学/初中/高中/雅思/成人）。
- **词表级**：`word_lists.stage`、`word_lists.source`、`word_lists.order_no`。
- **词条级（可后补）**：`words.level`（CEFR A1-C2 或学段）、`words.tags`（JSON：考试、主题、词性）。
- **例句级（可后补）**：`word_examples` 支持同一词不同学段例句。

### 6.2 筛选与出题

- 词库页筛选：学段、课程、词表、来源。
- 练习配置：选择课程/词表/学段；后端按 `word_list_items` 或 `words.level` 过滤。
- 作业：直接绑定 `word_list_id`，不依赖全局筛选。
- 同一份词表分给多人：`assignments` 一行一个学生；进度看各自 `practice_sessions.assignment_id`。

### 6.3 本期做到哪

- 必做：`curricula.stage`、`word_lists.stage`，以及从现有 `list_no/source` 生成默认课程与词表。
- 可延后：给 932 个词逐条打 CEFR/主题标签（工作量大、收益依赖真实使用）；多例句。
- 不建议：把所有难度信息塞进 `words.list_no` 或 `source` 字符串。

---

## 7. 账号生命周期

### 7.1 批量建号

- 教师上传 CSV：`username, display_name, stage, grade, target_exam, target_date`。
- 后端逐行校验：用户名唯一、长度、学段合法；生成账号（`role=student`），写入 `student_profiles` 与 `teacher_students`。
- 初始密码两种策略：
  - A. 统一 `123456` + 强制改密（与现状一致，简单）；
  - B. 随机临时密码，逐个展示/导出（更安全，但小规模操作麻烦）。
  - 推荐 A，配合 `must_change_password=1`。
- 返回导入结果：成功数、失败行与原因；不因单行失败回滚全部。

### 7.2 强制改密

- `users.must_change_password` 为真时：
  - 登录成功但前端必须弹出改密对话框，未改密不能进入其他页面；
  - 后端在除 `/auth/me`、`/auth/password`、`/auth/logout` 外的接口返回 403 + 明确错误码；
  - 改密成功后清零标志、吊销其他令牌。
- 管理员/教师重置密码：写入临时密码、设 `must_change_password=1`、吊销该学生所有令牌。

### 7.3 结课与停用

- `status=graduated`：只读保留历史，禁止登录；教师仍可查看历史（按需）。
- `status=suspended`：临时停用，禁止登录，可恢复。
- 删除账号仍用 `deleted_at`，仅管理员可用；不物理删除学习数据。
- 教师关系结束：`teacher_students.status=ended`，教师失去访问权，学生数据保留。

### 7.4 审计

- 建议增加轻量 `audit_logs`（actor_id、action、target_user_id、detail、created_at），至少覆盖：建号、重置密码、停用、跨学生数据访问。P1 实现，但表结构可先留。

---

## 8. 规模与部署

### 8.1 百人以内

推荐配置：

- 1 台 2 vCPU / 4GB 云主机，MySQL 8 与 uvicorn 同机。
- uvicorn **2 个 worker**（当前是 1 个，`deploy.sh:222`）。
- 不引入 Redis、不读写分离、不做缓存层。
- HTTPS 用 Caddy 或 Nginx 反代；Cookie 已按 `request.url.scheme == "https"` 自动加 `Secure`（`backend/app/routers/auth.py:60-66`），反代需正确传递 `X-Forwarded-Proto`。
- 每晚 `mysqldump` + 异地保存；`backend/data/files`、`backend/audio/word` 视情况备份。
- 监控：systemd journal、`/api/lists` 探活、MySQL 慢查询、磁盘、TTS 失败日志、5xx 告警。

### 8.2 多 worker 的当前限制（必须处理）

- 启动时 `init_db()` 会在每个 worker 执行（`main.py:68-72`）：并发建表/迁移有竞态风险。建议：
  - 部署脚本先单独执行一次迁移命令，再启动服务；
  - 或在 worker 上设置 `VOCAB_SKIP_STARTUP_DB=1`，只让部署步骤迁移。
- 启动预热音频/音标线程也会每个 worker 跑一遍：重复调用外部 TTS、浪费资源。建议加 `VOCAB_DISABLE_PREWARM=1`，预热改为部署步骤或独立定时任务。
- 音频 single-flight 是进程内锁：多 worker 下同一词仍可能被重复合成（原子写入已保证不损坏，但会重复调用 TTS）。可接受；若 TTS 成本明显，再引入跨进程文件锁/Redis 锁。
- 音频与原始文件是本地磁盘：多 worker 必须同机；横向扩容前需要共享存储或对象存储。
- 登录令牌在数据库，跨 worker 共享，无粘性会话要求。

### 8.3 千人量级

- 仍可单机 MySQL + 4 worker（4 vCPU / 8GB），前提是补齐索引、连接池按 `worker 数 × pool_size < MySQL max_connections` 配置。
- 先观察：接口 P95、慢查询、MySQL CPU/IO、连接数。达到瓶颈的顺序通常是：慢查询 → 连接数 → 磁盘 I/O。
- 何时加缓存/读写分离：
  - 教师工作台重复聚合导致数据库 CPU 持续 >60%，再上 `student_daily_stats` 物化表；
  - 读请求明显多于写且主库 I/O 饱和，再考虑只读副本；
  - Redis 只用于限流、短期缓存或分布式锁，不作为首选。
- 静态资源与音频可迁到对象存储 + CDN；学习数据接口仍需同源或 CORS 配置。

### 8.4 运维基线

- 备份：每日全量 + 保留 14 天；每月做一次恢复演练；迁移前额外备份。
- HTTPS：强制跳转、HSTS；登录与重置密码接口限流。
- 发布：迁移与启动分离；发布失败可回滚代码，数据库变更保持向后兼容（先加列/表，后删旧字段）。
- 日志：结构化记录登录失败、权限拒绝、TTS 失败、慢请求；日志轮转。

---

## 9. 排课设计（v1.1 补充）

### 9.1 设计原则

- **一节课一行**：用 `lessons` 表示某教师与某学生在某时段的一节课，不按周存模板。
- **变更只追加**：所有调课、请假、补课、状态变化写入 `lesson_changes`，不覆盖历史。
- **冲突在写入时校验**：教师与学生的时段都不能重叠；同一教师用行锁串行化排课操作，避免并发双写。
- **时间用数据库原生类型**：`starts_at` / `ends_at` 使用 MySQL `DATETIME`，不再用字符串，便于范围查询与冲突判断。初期统一按 `Asia/Shanghai` 存储，API 返回 ISO 8601（`+08:00`）；未来多时区再迁 UTC。
- **排课不重复造进度**：课时与练习/作业通过可空外键关联，学习数据仍以 `practice_sessions` 为唯一事实源。

### 9.2 数据模型

#### lessons（新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `teacher_id` | FK users | 授课教师 |
| `student_id` | FK users | 学生 |
| `starts_at` | DATETIME | 开始时间 |
| `ends_at` | DATETIME | 结束时间，必须晚于开始 |
| `status` | String(16) | `scheduled` / `completed` / `leave` / `cancelled` |
| `lesson_type` | String(16) | `regular` / `makeup` / `trial` |
| `original_lesson_id` | Integer nullable | 补课对应的原请假课 |
| `location` | String(32) | `online` / `offline` / 其他，允许空 |
| `note` | Text | 教师备注，学生可见或不可见由产品定 |
| `created_by` | Integer | 创建人 |
| `created_at` / `updated_at` | DATETIME | |

索引：`(teacher_id, starts_at)`、`(student_id, starts_at)`、`(status, starts_at)`。

> 「调课」不作为单独状态：调课是操作，课程仍在 `scheduled`，由 `lesson_changes` 记录原时间/新时间。「补课」用 `lesson_type=makeup` + `original_lesson_id` 表达，不用状态。

#### lesson_changes（新增，只追加）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | PK | |
| `lesson_id` | FK lessons | |
| `change_type` | String(24) | `reschedule` / `cancel` / `leave` / `complete` / `makeup_link` / `note` |
| `old_starts_at` / `old_ends_at` | DATETIME nullable | 变更前 |
| `new_starts_at` / `new_ends_at` | DATETIME nullable | 变更后 |
| `old_status` / `new_status` | String(16) nullable | 状态变化 |
| `operator_id` | FK users | 操作人（教师/管理员） |
| `reason` | String(255) | 调课/请假原因 |
| `created_at` | DATETIME | 变更时间，同时作为审计依据 |

索引：`(lesson_id, created_at)`、`(operator_id, created_at)`。

#### 与练习/作业的关联（调整）

| 表 | 新字段 | 说明 |
|---|---|---|
| `assignments` | `lesson_id` nullable, index | 这节课布置的作业 |
| `practice_sessions` | `lesson_id` nullable, index | 从课时页开始的练习，便于回看「这节课练了什么」 |

- 学生从作业入口练习时，会话同时有 `assignment_id`；从课时页自由练习时只有 `lesson_id`。
- 课时详情按 `lesson_id` 聚合作业、会话、正确率和错词，不再单独做一份「课时练习记录」。

### 9.3 状态与变更语义

| 场景 | 处理方式 |
|---|---|
| 正常上课 | 创建 `scheduled`；教师课后改为 `completed` |
| 调课 | 更新同一行的 `starts_at/ends_at`，状态保持 `scheduled`，写 `lesson_changes(change_type=reschedule, old/new, reason)` |
| 请假 | 状态改为 `leave`，写 `lesson_changes(change_type=leave, reason)` |
| 补课 | 新建一行 `lesson_type=makeup`、`original_lesson_id=原课`，写 `lesson_changes(change_type=makeup_link)` |
| 取消 | 状态改为 `cancelled`，写变更记录；是否允许取消由教师/管理员权限控制 |
| 课后补记 | 允许在课后补建 `completed` 课程，但必须记录 `created_at` 与操作人 |

- 已完成课程默认不允许改时间；管理员可修正，但必须写变更记录。
- 请假不自动生成补课，避免误排；由教师显式创建补课。
- 同一学生同一时段也不允许两节课，即使教师不同；校验同时覆盖 `teacher_id` 与 `student_id`。

### 9.4 冲突校验

写入前在事务内执行：

```sql
SELECT id FROM lessons
WHERE teacher_id = :teacher_id
  AND status IN ('scheduled', 'completed')
  AND starts_at < :new_end
  AND ends_at > :new_start
  AND id <> :editing_id
LIMIT 1;
```

学生对同一时段做同样查询（条件换成 `student_id`）。`starts_at < new_end AND ends_at > new_start` 允许两节课首尾相接。

并发控制建议：

- 小规模下用教师行锁最简单：事务开始 `SELECT id FROM users WHERE id=:teacher_id FOR UPDATE`，把同一教师的排课操作串行化，再查冲突、写入、写变更记录、提交。
- 冲突返回 409，并给出冲突课程的 id、学生、时间，前端直接提示。
- 校验 `ends_at > starts_at`，单节课时长上限（例如 4 小时）作为参数校验。
- 时区假设为 `Asia/Shanghai`；若未来出现跨时区，改为 UTC 存储并在展示层转换。

### 9.5 周/日视图与前端

接口：

```text
GET  /api/teacher/schedule?from=2026-11-18&to=2026-11-24&student_id=
GET  /api/teacher/lessons/{id}
POST /api/teacher/lessons
PATCH /api/teacher/lessons/{id}          # 改时间/状态，写 lesson_changes
POST /api/teacher/lessons/{id}/makeup    # 基于请假课创建补课
GET  /api/student/schedule?from=&to=     # 学生只读自己的课
GET  /api/teacher/students/{id}/lessons?page=
```

- 周视图：7 列 × 时间行的 CSS Grid，每格显示学生名、状态、作业数；点击打开详情抽屉。
- 日视图：按开始时间排序的列表，适合手机。
- **推荐不引入日历库**：当前是一对一排课，原生 Vue + CSS Grid 足够，避免 FullCalendar 的体积、样式和许可复杂度。
- 需要拖拽改期、月视图、多教师资源时间线、外部日历同步时，再引入 FullCalendar（`@fullcalendar/vue3` + daygrid/timegrid），并把周视图替换为组件；数据接口不变。
- 移动端默认日视图，周视图仅桌面。

### 9.6 权限与阶段

- 教师：只能读写自己名下学生的课程；可改时间、记请假、建补课。
- 学生：只读自己的课表；不能自行调课/请假（后续可加「请假申请」流程）。
- 管理员：可查看全部课程，修正异常需写审计与变更记录。
- **阶段归属**：排课不需要回填历史数据，晚做不会造成结构性返工；推荐放在「第一批学生进来后、第一节课前」。如果首批学生与阶段 0 同批上线，则把 9.2 的两张表和关联字段并入阶段 0 同一版本，避免开课后再停机迁移。
- 工作量：M–L（两张表 + 冲突校验 + 接口约 M；周/日视图与详情约 M）。

### 9.7 提醒与通知扩展位

本期不实现通知，但保留边界：

- 所有提醒都可以从 `lessons.starts_at` 与状态推导，不需要现在加 `reminders` 表。
- 后续如需要「课前 30 分钟提醒」，新增 `notification_jobs(id, kind, ref_type, ref_id, scheduled_at, status, channel, payload)`，由定时任务扫描；渠道（站内/短信/微信/邮件）后续再定。
- 不把提醒方式写死进 `lessons` 表，避免每加一种渠道就改课程模型。

### 9.8 排课新增待定项

- 默认单节课时长（45/60/90 分钟）与可预约时间段。
- 学生是否可以看到自己的课表（推荐可以，只读）。
- 调课/请假是否允许学生发起申请（推荐先仅教师操作）。
- 补课是否必须关联原请假课（推荐必须关联）。
- 是否需要「试听课」类型（已预留 `trial`）。

---

## 10. 审计与访问日志（v1.1 补充）

### 10.1 两张日志表

#### login_logs（新增，只追加）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGINT PK | |
| `user_id` | Integer nullable | 成功时关联用户；失败时可为空 |
| `username_attempt` | String(64) | 登录输入的用户名 |
| `success` | Boolean | 成功/失败 |
| `failure_reason` | String(64) | `bad_password` / `user_not_found` / `disabled` / `rate_limited` 等 |
| `ip` | String(45) | IPv4/IPv6 完整地址 |
| `user_agent` | String(255) | 截断后的 UA |
| `device_type` | String(16) | `desktop` / `mobile` / `tablet` / `unknown` |
| `request_id` | String(36) | 关联同一次请求 |
| `created_at` | DATETIME | |

索引：`(created_at, id)`、`(user_id, created_at)`；`(ip, created_at)` 仅管理员查询用。

#### audit_logs（新增，只追加）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGINT PK | |
| `actor_id` | Integer nullable | 操作人；系统任务为空 |
| `actor_role` | String(16) | 冗余，便于查询 |
| `action` | String(64) | 统一命名，如 `user.create`、`user.reset_password`、`user.suspend`、`assignment.create`、`lesson.reschedule`、`session.delete`、`marks.clear` |
| `target_type` | String(32) | `user` / `student` / `assignment` / `lesson` / `session` / `word_list` |
| `target_id` | Integer nullable | 目标主键 |
| `target_user_id` | Integer nullable | 涉及的学生，便于教师按名下学生过滤 |
| `detail` | Text | JSON，白名单字段；禁止密码、令牌、完整请求体 |
| `ip` | String(45) | 操作来源 |
| `user_agent` | String(255) | |
| `request_id` | String(36) | |
| `created_at` | DATETIME | |

索引：`(created_at, id)`、`(actor_id, created_at)`、`(target_user_id, created_at)`、`(action, created_at)`。

### 10.2 写入方式

- 登录成功/失败在认证路由内写 `login_logs`；失败也要写，且不能被异常打断登录响应（best-effort）。
- 敏感操作（建号、重置密码、停用、删历史、清空错题、布置/修改作业、调课/请假）在业务事务内写 `audit_logs`，与业务同成败；避免「操作成功但日志丢失」。
- 请求进入时生成 `request_id`（中间件），响应头返回，便于把用户报错与日志对上。
- 所有日志表**只提供 INSERT 与 SELECT**，代码中不提供 UPDATE/DELETE；后续如有合规要求，再用独立数据库账号或触发器禁止修改。
- `detail` 采用白名单序列化，不记录密码、Cookie、Authorization、完整答案内容。

### 10.3 查询与分页

```text
GET /api/admin/login-logs?user_id=&success=&from=&to=&cursor=&limit=50
GET /api/admin/audit-logs?actor_id=&action=&target_user_id=&from=&to=&cursor=&limit=50
GET /api/teacher/audit-logs?student_id=&from=&to=&cursor=&limit=50   # 仅名下学生
```

- 使用**游标分页**（`created_at + id` 倒序），不使用大 OFFSET。
- `limit` 默认 50、上限 200；时间范围默认最近 7 天，最长 90 天。
- 管理员可导出 CSV；导出动作本身写一条 `audit.export`。
- 教师视图只返回与「自己操作」或「名下学生」相关的事件，且 IP 脱敏。
- 学生本期不提供审计查询；后续可给学生看自己的登录记录（脱敏 IP）。

### 10.4 隐私与保留

IP 属于个人信息，按最小必要原则处理：

| 角色 | 可见范围 | IP 展示 |
|---|---|---|
| 管理员 | 全部登录日志与审计日志 | 完整 IP |
| 教师 | 自己名下学生的账号、作业、排课相关事件 | 脱敏（IPv4 最后一段替换为 `*`，IPv6 保留前 48 位） |
| 学生 | 本期不可见 | — |

- 登录日志默认保留 **180 天**；90 天后 IP 脱敏。
- 操作日志默认保留 **24 个月**；90 天后 IP 脱敏，保留操作人、动作、目标与时间。
- 课时变更历史属于业务记录，随课程保留，不按日志策略删除。
- 备份中的日志同样受保留期约束；备份轮转时同步清理。
- 脱敏与清理用每日定时任务执行（一次 SQL 批量更新/删除，分批提交），并在执行前记录系统审计。
- UA 截断到 255 字符；不采集精确地理位置、不接入第三方分析 SDK。

### 10.5 对现有表结构、权限与接口的影响

- **表结构**：只新增 `login_logs`、`audit_logs`，不改现有业务表；`users.last_login_at` 保留并继续更新。
- **权限**：管理员可查全部；教师仅查自己与学生相关；学生不可查。新增 `require_admin` 与按学生范围过滤的 `require_teacher` 查询逻辑，不改变现有学习接口。
- **接口**：认证路由增加登录日志写入；账号、作业、排课、历史删除等路由增加审计写入；新增只读查询接口与管理员导出。
- **性能**：百人规模每天日志量很小，直接写 MySQL 即可；单表超过约 500 万行再考虑按月分区，不需要消息队列或 ELK。
- **失败处理**：登录日志失败只记应用日志，不影响登录；敏感操作审计与业务同事务，失败则回滚业务。

### 10.6 阶段与工作量

| 项 | 阶段 | 工作量 |
|---|---|---|
| `login_logs` + `audit_logs` 建表、请求 ID、登录日志 | 阶段 0（安全基线） | M |
| 建号/重置密码/停用/删历史等敏感操作审计 | 阶段 0（随账号功能） | S–M |
| 作业、排课、标记清空等审计 | 阶段 1（随功能上线） | S |
| 管理员审计查询页 + 筛选 + CSV 导出 | 阶段 1 | M |
| IP 脱敏与保留期清理任务 | 阶段 1 | S |
| 教师按名下学生查询审计（脱敏） | 阶段 1 | S–M |

> 登录日志现在就要做：一旦服务暴露到公网，没有失败登录记录就无法排查撞库和异常访问。操作日志表也建议现在建好，事件按功能逐步接入，避免以后集中补埋点。

### 10.7 审计新增待定项

- 登录日志与操作日志的最终保留期（本文默认 180 天 / 24 个月）。
- 教师是否能看名下学生的登录 IP（本文默认只能看脱敏值）。
- 管理员是否可导出审计日志（本文默认可以，并记录导出动作）。
- 是否需要把审计日志同步到外部日志系统（本期不做）。

---

## 11. 迁移策略

采用「扩展 → 回填 → 双读 → 收缩」，避免一次性破坏现有数据：

1. **扩展**：新增 `student_profiles`、`teacher_students`、`curricula`、`word_lists`、`word_list_items`、`assignments`、`assignment_items`，给 `users`、`practice_sessions` 加列；全部可空/有默认值。
2. **回填**：
   - 现有 `role=user` → `student`；
   - 现有 `admin` 作为默认教师，与学生建立 `teacher_students`；
   - 按 `words.list_no + source` 生成默认课程与词表；
   - 现有用户标记/会话不变，`assignment_id` 保持空。
3. **双读**：新代码优先走课程/词表/作业；没有新数据时回退旧 `list_no/source`。
4. **收缩**：确认稳定一个版本后，再考虑移除 `words.list_no/source` 的强依赖；本期不做。

要求：

- 所有迁移幂等，可在 SQLite 副本与 MySQL 克隆库连续执行两次。
- 迁移前备份；不删除任何现有表与列。
- 新增索引使用 `CREATE INDEX`（幂等检查存在性），避免锁表时间过长（当前数据量很小）。

---

## 12. 分阶段路线

### 阶段 0：现在必须做（有学生前）

| 项 | 内容 | 改动面 | 工作量 |
|---|---|---|---|
| 0.1 角色与关系 | `teacher`/`student`、`teacher_students`、`student_profiles`、`status`、`must_change_password` | 模型、迁移、依赖、账号接口、前端守卫 | M |
| 0.2 课程/词表/作业 | `curricula`、`word_lists`、`word_list_items`、`assignments`、`assignment_items`、`practice_sessions.assignment_id` | 模型、迁移、出题/会话、分配接口 | L |
| 0.3 账号生命周期 | 批量建号、强制改密、重置密码、停用/结课 | 账号接口、登录流程、前端 | M |
| 0.4 学段标签 | `curricula.stage`、`word_lists.stage`、筛选 | 模型、词库/练习筛选、前端 | M |
| 0.5 教师最小视角 | 学生列表、学生概览、作业列表 | 新路由、页面、索引 | M |
| 0.6 部署基线 | HTTPS 反代、备份、迁移与启动分离 | 部署脚本、systemd | S |
| 0.7 登录日志与审计基础 | `login_logs`、`audit_logs`、请求 ID、登录与账号操作埋点 | 中间件、认证/账号路由、迁移 | M |

**为什么现在必须做**：角色和关系决定所有接口的访问边界；`assignment_id` 和作业快照一旦有历史数据就无法准确回填；`must_change_password` 影响登录流程，后补会改所有前端入口；登录日志是暴露到公网后的安全基线。

### 阶段 1：第一批学生进来后

- **排课（第一节课前）**：`lessons` + `lesson_changes`、冲突校验、周/日视图、课时与作业/练习关联。若首批学生与阶段 0 同批上线，则排课并入阶段 0 同一版本。
- 教师工作台完善：趋势、卡住的词、作业完成率、批量提醒。
- 作业管理：编辑截止日期、取消、复制给另一个学生。
- 审计查询页、筛选与 CSV 导出；IP 脱敏与保留期清理任务；教师按名下学生查询审计（脱敏）。
- 学生端作业入口与到期提示。
- 内容：给默认课程补学段；按学段筛选词表。

### 阶段 2：30–100 人

- 班级/小组（若确实出现一对多授课）。
- 家长/旁听只读账号（若业务需要）。
- 单词级 CEFR/主题标签、多例句。
- `student_daily_stats` 物化表（仅当工作台变慢）。
- 更完整的监控与告警。

### 阶段 3：100–1000 人

- 多 worker 调优、连接池、慢查询治理。
- 音频/文件迁对象存储 + CDN。
- 只读副本（有实际瓶颈时）。
- 组织/多教师协作（如果从个人辅导变成机构）。

---

## 13. 必须由用户拍板的关键决策

> **状态：全部待定。** 此前列出的 12 项均未拍板，尤其用户已指出尚未答复的 5 项——教师账号创建方式、学生归属、课程/词表归属、作业粒度、初始密码策略。本文只给推荐，不替用户决定。
> 排课与审计新增的待定项见 9.8 与 10.7，同样未定。

1. **教师账号由谁创建**：仅管理员，还是允许教师自助注册/邀请？推荐仅管理员建教师，教师可建自己的学生。
2. **学生归属**：一个学生只能有一个当前主教师，还是允许同时多个教师？推荐一个主教师 + 历史关系。
3. **课程与词表归属**：全局共享词库由管理员维护，教师只能建私有课程；还是教师也能编辑全局词库？推荐前者。
4. **作业粒度**：按词表布置，还是按单词/每日计划布置？推荐先按词表，快照存储。
5. **初始密码策略**：统一 `123456` + 强制改密，还是随机临时密码？推荐统一 + 强制改密（小规模更易操作）。
6. **学段口径**：只分小学/初中/高中/雅思/成人，还是需要年级与 CEFR 双维度？推荐先学段，CEFR 以后补。
7. **家长/旁听**：现在就要只读家长账号，还是等明确需求？推荐暂不做。
8. **管理员数据权限**：管理员可查看全部学生学习数据（建议加审计），还是只看账号与系统配置？
9. **班级/小组**：是否近期会出现一个老师带一个班？如果会，`assignments` 需要现在预留 `group_id`。
10. **部署与运维**：是否已有域名/HTTPS/云主机？由谁负责备份与恢复演练？
11. **账号与隐私**：学生用户名是否使用真实姓名/学号？是否需要隐藏手机号等个人信息？
12. **旧接口**：`/api/quiz` 兼容期是否在本次组织改造后结束？

### 13.1 排课待定项

- 默认单节课时长与可预约时间段。
- 学生是否可查看自己的课表（推荐可以，只读）。
- 调课/请假是否允许学生发起（推荐先仅教师）。
- 补课是否必须关联原请假课（推荐必须）。
- 是否需要「试听课」类型（已预留 `trial`）。

### 13.2 审计待定项

- 登录日志保留期（默认 180 天）与操作日志保留期（默认 24 个月）。
- 教师看名下学生时，IP 是否只显示脱敏值（默认脱敏）。
- 管理员是否可导出审计日志（默认可以，并记录导出动作）。
- 是否需要把审计日志同步到外部日志系统（默认不做）。

---

## 14. 证据索引

| 结论 | 证据 |
|---|---|
| 当前只有 admin/user 两级 | `backend/app/models.py:46`、`backend/app/deps.py` |
| 管理员建号与逻辑删除 | `backend/app/routers/admin.py:16-100` |
| 词库只有 list_no/source | `backend/app/models.py:17-31` |
| 标记按用户隔离 | `backend/app/models.py:121-136` |
| 练习会话与逐题明细 | `backend/app/models.py:67-118` |
| 现有统计仅学生本人 | `backend/app/routers/stats.py` |
| 启动时建表与后台预热 | `backend/app/main.py:68-102` |
| systemd 单进程 uvicorn | `deploy.sh:222` |
| Cookie 在 HTTPS 下自动 Secure | `backend/app/routers/auth.py:60-66` |
| 现有索引 | `backend/app/models.py:72-73,103` |
