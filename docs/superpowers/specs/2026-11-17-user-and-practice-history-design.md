# 用户账号与个人练习历史技术规格

日期：2026-11-17

状态：定稿（v1.0）。本文只做设计，未修改代码、未提交、未重启服务。

## 1. 定稿决策

| # | 决策 | 结论 |
|---|---|---|
| D1 | 用户体系 | 账号登录 |
| D2 | 初始密码 | 新建账号初始密码统一为 `123456` |
| D3 | 数据隔离 | 熟词、错题、练习记录全部按账号隔离；词库全局共享 |
| D4 | 未完成练习 | 服务端持久化，同一账号换设备/浏览器可继续 |
| D5 | 会话状态 | `completed` / `abandoned` / `interrupted` 三种，均进历史 |
| D6 | 历史删除 | 允许删除单条练习历史 |
| D7 | 密码修改 | 允许用户修改自己的密码，入口与规则见 5.5 |
| D8 | 管理员角色 | 新增 `admin` 角色；本期账号只能由管理员后台创建，自助注册后续扩展 |
| D9 | 管理权限 | 词库增删改、PDF 导入、删除文件仅管理员可用 |
| D10 | 账号删除 | 允许删除账号，采用逻辑删除，数据保留 |
| D11 | 登录凭证 | 有效期固定 30 天，不做“记住我” |
| D12 | 旧数据归属 | 现有全局熟词/错题全部归第一个管理员账号 |
| D13 | 旧出题接口 | `/api/quiz` 保留一个版本周期 |
| D14 | 游客访问 | 未登录可浏览词库与文件；练习、熟词/错题、历史必须登录 |
| D15 | 未完成会话保留 | 仅最近一条可继续；更早的未完成会话转为 `interrupted` 历史，不再恢复 |

### 1.1 决策之间的一致性检查

| 潜在矛盾 | 定稿处理 |
|---|---|
| 仅管理员建号，但初始密码固定 `123456` | 无账号时由启动流程创建首个管理员（默认 `admin / 123456`）；之后由管理员后台建号并线下交付初始密码；用户登录后通过“修改密码”自行替换。初始密码只是交付凭证，不是长期密码 |
| 逻辑删除账号后，历史与错词怎么办 | 数据全部保留、只对本人不可用；令牌吊销、活动会话置为放弃、用户名保留；其他账号不可见；本期不提供恢复 |
| 未登录浏览词库，但错词是按账号隔离的 | 公开读接口不返回任何个人标记；熟词/错题接口一律 401；单词学习页对游客隐藏熟词数量与标熟/隐藏熟词功能，不读取本地缓存的标记 |
| 仅最近一条未完成会话可继续，但又要保留三态历史 | 用 `superseded_at` 区分：被取代的会话仍是 `interrupted`（历史可见），`superseded_at` 非空即不可继续；只有 `superseded_at=''` 的一条是活动会话 |
| 旧数据归第一个管理员，但账号可能被逻辑删除 | 认领发生在启动引导阶段，归给 `id` 最小的未删除管理员；后续删除不迁移数据，历史归属保持不变 |

## 2. 现状与改造边界

### 2.1 现状（基于当前代码）

- `backend/app/models.py`：只有 `Word` 和 `WordMark`；`WordMark` 唯一约束为 `(word_id, kind)`，无用户维度。
- `backend/app/routers/quiz.py`：`POST /api/quiz` 只生成题目、不落库；`only_wrong` / `exclude_familiar` 读取全局标记。
- `backend/app/routers/marks.py`：熟词/错题接口全部全局。
- `frontend/src/views/Quiz.vue`：题目只在内存；答错时客户端 `addMark('wrong')`；重练题由前端动态插入；完成后清空本地快照。
- `frontend/src/composables/quizSession.js`：把未完成练习快照存到 `vocab-hub-quiz-session-v1`，仅同浏览器可恢复。
- `frontend/src/views/WordSearch.vue`：加载全局熟词数量/列表，提供标熟与隐藏熟词。
- `frontend/src/views/Admin.vue`：词库管理、PDF 导入，无权限控制。
- 数据库时间统一 `String(32)`，格式 `YYYY-MM-DD HH:MM:SS`；启动时 `create_all` + 轻量 `_migrate`。

### 2.2 改造后职责

| 能力 | 现在 | 改造后 |
|---|---|---|
| 身份 | 隐式单用户 | 账号 + 角色 + 服务端 Cookie 会话 |
| 熟词/错题 | 全局 | 按账号 |
| 题目生成 | `/api/quiz` 无状态 | 开始练习时生成并落库；`/api/quiz` 保留但新前端不调用 |
| 作答进度 | localStorage | 服务端逐题持久化 |
| 重练调度 | 前端 | 后端插入并持久化 |
| 练习历史 | 无 | 会话 + 题目明细，三态可查可删 |
| 词库管理 | 所有人 | 仅管理员 |

## 3. 总体方案

```text
浏览器
  │ HttpOnly Cookie: vocab_session
  ▼
FastAPI
  ├─ /api/auth/*        登录、登出、当前账号、修改密码
  ├─ /api/practice/*    开始、作答、下一题、放弃、恢复、历史、删除
  ├─ /api/marks/*       熟词/错题（必须登录，按账号）
  ├─ /api/quiz          保留一个版本的旧出题接口（必须登录）
  ├─ /api/admin/*       账号管理（仅管理员）
  ├─ /api/words/*       GET 公开；写操作仅管理员
  └─ /api/files/*       GET 公开；删除仅管理员
        │
        ▼
SQLite / MySQL
  users / auth_tokens
  practice_sessions / practice_questions
  words / word_marks(user_id)
```

核心原则：

1. 服务端是练习状态的唯一事实源。
2. Cookie 会话凭证，不把令牌放进 localStorage。
3. 逐题落库，关闭浏览器或换设备后可恢复。
4. 错题次数只在服务端递增，前端不再调用 `addMark('wrong')`。
5. 权限分三层：游客、普通用户、管理员。

## 4. 数据模型

### 4.1 通用约定

- 主键 `Integer autoincrement`；时间 `String(32)`；布尔用 `Integer` 0/1；列表用 `Text` 存 JSON。
- 新表带 `mysql_charset=utf8mb4` / `utf8mb4_unicode_ci`。
- 账号与练习表由 `create_all` 自动创建；`word_marks` 需结构升级（见第 10 节）。

### 4.2 `users`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `username` | String(64) NOT NULL | 登录名，唯一；trim 后 2–32 字符；忽略大小写判重；逻辑删除后仍占用 |
| `password_hash` | String(255) NOT NULL | PBKDF2-SHA256 编码串 |
| `role` | String(16) NOT NULL default `'user'` | `admin` / `user` |
| `created_at` | String(32) | 创建时间 |
| `last_login_at` | String(32) default `''` | 最近登录时间 |
| `password_changed_at` | String(32) default `''` | 最近改密时间；空表示仍为初始密码 |
| `deleted_at` | String(32) default `''` | 非空表示已逻辑删除 |

索引：`username` 唯一索引、`role` 普通索引。

不建 `is_deleted` 布尔字段，统一用 `deleted_at` 是否为空判断。

### 4.3 `auth_tokens`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `user_id` | Integer NOT NULL, index | 所属账号 |
| `token_hash` | String(64) NOT NULL | Cookie 原始令牌的 SHA-256 |
| `created_at` | String(32) | 签发时间 |
| `expires_at` | String(32) | 过期时间，固定 30 天 |
| `revoked_at` | String(32) default `''` | 登出、改密、删号时写入 |

索引：`token_hash` 唯一索引、`user_id` 普通索引。

### 4.4 `practice_sessions`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `user_id` | Integer NOT NULL, index | 归属账号 |
| `status` | String(16) NOT NULL | `interrupted` / `abandoned` / `completed` |
| `mode` | String(16) | `mix` / `en2zh` / `zh2en` |
| `sources` | Text default `'[]'` | 词表范围 JSON；空数组表示全部 |
| `list_nos` | Text default `'[]'` | List 范围 JSON；当前前端未传，存空数组 |
| `exclude_familiar` | Integer default 0 | 是否过滤熟词 |
| `only_wrong` | Integer default 0 | 是否只做错题 |
| `question_count` | Integer default 0 | 原始题量（不含重练） |
| `current_position` | Integer default 0 | 当前题在全部题目行（含重练）中的顺序号 |
| `answered_count` | Integer default 0 | 已作答的原始题数 |
| `correct_count` | Integer default 0 | 原始题答对数 |
| `wrong_count` | Integer default 0 | 原始题答错数 |
| `duration_seconds` | Integer default 0 | 累计有效答题秒数 |
| `started_at` | String(32) | 服务端开始时间 |
| `last_activity_at` | String(32) | 最近作答/切题时间 |
| `finished_at` | String(32) default `''` | 完成或放弃时间 |
| `superseded_at` | String(32) default `''` | 非空表示已被新练习取代，不再可继续 |

约束与索引：

- 索引 `(user_id, started_at)`、`(user_id, status)`。
- 活动会话判定：`status='interrupted' AND superseded_at=''`；同一账号最多一条。
- 正确率不入库，按 `correct_count / answered_count` 计算。

### 4.5 `practice_questions`

一行代表一次“题目出现”（原始题或某次重练），同时是续练数据与历史明细。

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `session_id` | Integer NOT NULL, index | 所属会话 |
| `position` | Integer NOT NULL | 会话内顺序号，从 0 开始；插入重练时重排 |
| `kind` | String(8) | `original` / `retry` |
| `retry_no` | Integer default 0 | 0 为原始题，1–3 为第几次重练 |
| `origin_question_id` | Integer nullable | 重练对应的原始题行 ID |
| `word_id` | Integer NOT NULL, index | 单词 ID |
| `question_type` | String(8) | `en2zh` / `zh2en` |
| `payload` | Text | 完整题目 JSON（word/cn/ipa/pos/options/answer_idx/例句/词根等） |
| `selected_idx` | Integer nullable | 未作答为 NULL |
| `is_correct` | Integer nullable | 未作答为 NULL，否则 0/1 |
| `answered_at` | String(32) default `''` | 作答时间 |

约束与索引：`UniqueConstraint(session_id, position)`、索引 `(session_id, position)`、`word_id`。

说明：

- `payload` 是出题时的完整快照，单词后续被改/删也能复盘。
- 重练题的选项顺序与答案下标在插入时生成并保存，换设备恢复后完全一致。
- 不另建 `practice_answers` 表。

### 4.6 `word_marks` 改造

| 变更 | 说明 |
|---|---|
| 新增 `user_id` | Integer NOT NULL，索引；迁移期默认 0 表示待认领的旧数据 |
| 唯一约束 | `(word_id, kind)` → `(user_id, word_id, kind)` |
| 其余字段 | `wrong_count`、`created_at`、`last_at` 语义不变 |

错词沉淀仍只用这张表：

- 当前错词集合与累计次数 = `user_id + kind='wrong'` 的唯一记录。
- 答错事件明细 = `practice_questions` 中 `kind='original' AND is_correct=0` 的行。
- 重练答错不增加 `wrong_count`。

### 4.7 状态与“仅最近一条可继续”

```text
开始练习
   │
   ▼
interrupted（superseded_at=''，活动，可继续）
   │
   ├─ 答完最后一题并 advance ──▶ completed
   ├─ 用户点击“放弃进度” ──────▶ abandoned
   └─ 用户开始新练习（force）──▶ interrupted + superseded_at=now
                                  （历史可见，不再可继续）
```

- 活动会话（可继续）：`status='interrupted' AND superseded_at=''`，全账号最多一条。
- 被取代的未完成会话仍是 `interrupted`，历史标签为“中断未完成”，但 `is_active=false`，不再提供继续入口。
- `abandoned`：用户明确点击放弃，不可继续。
- `completed`：全部题目推进完毕，不可继续。

## 5. 认证、角色与密码

### 5.1 首个管理员与账号创建

- 启动完成数据库迁移后，若 `users` 表为空：
  - 创建管理员账号：用户名取 `VOCAB_ADMIN_USERNAME`（默认 `admin`），密码 `123456`，`role='admin'`；
  - 在同一事务中把 `word_marks.user_id=0` 的旧数据归到该账号（见 10.3）。
- 若已存在账号但没有未删除的管理员（异常场景）：把 `id` 最小的未删除账号提升为 `admin` 并记录日志；若连未删除账号都不存在，只记录严重日志、不自动建号（用户名已被逻辑删除账号占用，需人工处理）。正常流程下“最后一个管理员不可删除”可避免该状态。
- 本期**不提供自助注册**：登录页只有登录和“修改密码”（登录后），没有创建账号入口。
- 账号创建只走管理员后台：`POST /api/admin/users`，由管理员指定用户名和角色，初始密码固定 `123456`。
- 管理员创建账号后，通过线下方式把用户名和初始密码告知使用者；管理列表展示 `password_changed_at`，未改密的账号标注“仍为初始密码”。
- `README` 与部署文档必须写明首次启动会创建管理员（默认 `admin / 123456`，用户名可用 `VOCAB_ADMIN_USERNAME` 覆盖），并要求登录后立即修改密码。

### 5.2 登录与登出

| 接口 | 行为 |
|---|---|
| `POST /api/auth/login` | 校验用户名/密码；成功签发令牌并 `Set-Cookie`，更新 `last_login_at` |
| `POST /api/auth/logout` | 吊销当前令牌并清 Cookie，返回 204 |
| `GET /api/auth/me` | 返回当前账号；未登录 401 |

- 登录失败统一 401 `{"detail": "用户名或密码错误"}`，不区分用户名不存在与密码错误。
- 已逻辑删除的账号禁止登录，返回同样的 401。
- 登录成功返回 `{id, username, role, created_at, last_login_at, password_changed_at}`，不返回 `password_hash`。

### 5.3 密码存储

- 使用标准库 `hashlib.pbkdf2_hmac("sha256", password, salt, 260000)`，不新增第三方依赖。
- 存储格式：`pbkdf2_sha256$260000$<salt_b64>$<hash_b64>`。
- 校验使用 `hmac.compare_digest`。
- 初始密码常量 `123456` 放在认证服务中，不通过接口入参传入。

### 5.4 Cookie 与令牌

- Cookie 名 `vocab_session`；属性 `HttpOnly; Path=/; SameSite=Lax; Max-Age=2592000`（30 天）。
- HTTPS 请求附加 `Secure`；本地 HTTP 调试不附加。
- 原始令牌 `secrets.token_urlsafe(32)`；数据库只存 SHA-256。
- 每次请求：Cookie → SHA-256 → 查 `auth_tokens`（未过期、未吊销）→ 校验账号未删除 → 取 `user_id` 与 `role`。
- 同一账号允许多条有效令牌（多设备）；登出只吊销当前令牌。
- 不做“记住我”，不做自动续期；过期后重新登录。

### 5.5 修改密码

**入口**

- 顶栏用户菜单 → “修改密码”对话框。
- 字段：原密码、新密码、确认新密码；确认在前端完成。

**接口**

`POST /api/auth/password`（必须登录）

请求：

```json
{ "old_password": "123456", "new_password": "NewPass2026" }
```

规则：

1. 原密码必须正确，否则 400 `{"detail": "原密码错误"}`。
2. 新密码长度 8–64 字符。
3. 至少包含一个字母和一个数字。
4. 不能与原密码相同。
5. 修改成功后更新 `password_hash` 与 `password_changed_at`，吊销该账号**除当前令牌外**的全部令牌，返回 204。
6. 登录流程不校验密码复杂度；初始密码 `123456` 仍可正常登录，直到用户主动修改。

**边界**

- 本期不提供管理员重置他人密码、忘记密码找回。
- 不强制首次登录改密；管理列表用 `password_changed_at` 提示“仍为初始密码”。

### 5.6 角色与权限

- `admin`：全部**功能**权限，含账号管理、词库管理、PDF 导入、删除文件。
- `user`：浏览词库与文件、练习、熟词/错题、历史、修改自己的密码。
- 游客（未登录）：浏览词库与文件，不涉及任何个人数据。
- 管理员同样只能查看自己的熟词、错题与练习历史；账号管理仅涉及账号元数据，不提供查看他人学习数据的能力。

服务端用两个依赖实现：

- `require_user`：未登录 401。
- `require_admin`：未登录 401；已登录但非管理员 403。

## 6. 练习会话流程

### 6.1 开始练习

`POST /api/practice/sessions`（必须登录）

请求：

```json
{
  "mode": "mix",
  "count": 20,
  "sources": ["List 20.pdf"],
  "list_nos": [],
  "exclude_familiar": true,
  "only_wrong": false,
  "force": false
}
```

处理：

1. 查询当前账号的活动会话（`status='interrupted' AND superseded_at=''`）。
   - 存在且 `force=false`：返回 409，附带 `active_session_id`、`current_position`、`question_count`。
   - 存在且 `force=true`：给旧会话写 `superseded_at=now`（状态仍为 `interrupted`），再创建新会话。旧会话进入历史，不可继续。
2. 复用现有出题逻辑：`crud.get_words_by_lists` + 当前账号的熟词/错题过滤 + `services.distractor.build_quiz`。
3. 没有可用单词返回 400 `{"detail": "没有可用题目"}`。
4. 创建会话：`status='interrupted'`、`started_at=now`、`last_activity_at=now`、`question_count=len(questions)`、`current_position=0`。
5. 逐题写入 `practice_questions`：`position` 0..n-1、`kind='original'`、`retry_no=0`、`payload` 为完整题目。
6. 返回会话摘要 + 完整题目列表。

响应示例：

```json
{
  "session": {
    "id": 42,
    "status": "interrupted",
    "mode": "mix",
    "question_count": 20,
    "current_position": 0,
    "answered_count": 0,
    "correct_count": 0,
    "wrong_count": 0,
    "duration_seconds": 0,
    "started_at": "2026-11-17 21:03:11"
  },
  "questions": [
    {
      "position": 0,
      "kind": "original",
      "retry_no": 0,
      "id": "en2zh-123",
      "type": "en2zh",
      "word": "abandon",
      "cn": "放弃",
      "ipa": "/əˈbændən/",
      "pos": "[\"v.\"]",
      "options": ["放弃", "吸收", "宣布", "适应"],
      "answer_idx": 0,
      "example": "",
      "example_zh": "",
      "roots": "",
      "roots_data": {},
      "kin": ""
    }
  ]
}
```

`answer_idx` 保留给现有 UI 高亮；判分、错题累计、重练插入一律以服务端为准。

### 6.2 作答

`POST /api/practice/sessions/{session_id}/answers`

请求：

```json
{ "position": 0, "selected_idx": 2, "elapsed_seconds": 12 }
```

处理（单事务）：

1. 校验会话属于当前账号、`status='interrupted'` 且 `superseded_at=''`；已结束或已被取代返回 409。
2. `position` 必须等于 `current_position`；否则 400。
3. 若该行已作答：返回已记录结果，`already_answered=true`，不重复累计错题、不重复插入重练。
4. 写入 `selected_idx`、`is_correct`、`answered_at`。
5. 若为原始题且答错：
   - 对当前账号 `word_marks(kind='wrong')` 执行 `wrong_count + 1` 并更新 `last_at`（新错词则创建）。
   - 插入 3 条重练题：插入位置为“当前位置 + 3~5”之间，逐条向后递推；选项重新洗牌、正确答案下标重新计算；`kind='retry'`、`retry_no=1..3`、`origin_question_id` 指向原始题行。
   - 插入后对被推后的题目重排 `position`。
6. 更新会话：`answered_count/correct_count/wrong_count` 只统计原始题；`duration_seconds += clamp(elapsed_seconds, 0, 600)`；`last_activity_at=now`。
7. 返回判分结果与插入的重练题。

响应示例：

```json
{
  "position": 0,
  "selected_idx": 2,
  "correct_idx": 0,
  "is_correct": false,
  "already_answered": false,
  "inserted_retries": [
    { "position": 4, "kind": "retry", "retry_no": 1, "question": { "...": "同题目结构" } },
    { "position": 8, "kind": "retry", "retry_no": 2, "question": { "...": "同题目结构" } },
    { "position": 12, "kind": "retry", "retry_no": 3, "question": { "...": "同题目结构" } }
  ],
  "session": {
    "answered_count": 1,
    "correct_count": 0,
    "wrong_count": 1,
    "duration_seconds": 12
  }
}
```

重练题答对或答错都只记录明细，不增加 `wrong_count`、不再插入新重练。

### 6.3 下一题与完成

`POST /api/practice/sessions/{session_id}/advance`

请求：`{ "position": 0 }`

处理：

1. 校验会话为活动会话，当前题已作答，否则 400。
2. `current_position = position + 1`。
3. 若超出最后一题：`status='completed'`、`finished_at=now`、`current_position` 置为题目行总数（含重练）。
4. 更新 `last_activity_at`，返回状态与摘要。

响应示例：

```json
{
  "status": "completed",
  "current_position": 29,
  "session": {
    "question_count": 20,
    "answered_count": 20,
    "correct_count": 17,
    "wrong_count": 3,
    "duration_seconds": 701,
    "finished_at": "2026-11-17 21:14:52"
  }
}
```

重复调用同一 `position` 幂等，返回当前状态。

### 6.4 中断与跨设备恢复

`GET /api/practice/sessions/active`

- 返回当前账号唯一活动会话（`interrupted` 且 `superseded_at=''`）；没有则 `{"session": null}`。
- 返回会话摘要 + 完整题目列表（含已作答行的 `selected_idx`、`is_correct`）+ `current_position`。
- 前端按 `current_position` 定位；该题若已回答，直接展示反馈和“下一题”。
- 换设备/浏览器登录同一账号即可继续，无需任何本地数据。
- 被取代的 `interrupted` 会话不会返回；历史详情中也不能继续。

### 6.5 放弃

`POST /api/practice/sessions/{session_id}/abandon`

- 仅对活动会话有效；置为 `abandoned`，写 `finished_at`。
- 已产生的作答、错题标记、重练题全部保留，历史显示已答进度。
- 重复调用幂等；`completed`、已被取代的会话调用返回 400。

### 6.6 删除历史

`DELETE /api/practice/sessions/{session_id}`

- 任意状态均可删除，级联删除 `practice_questions`，返回 204。
- 删除 `interrupted` 会话等于丢弃进度，前端二次确认；若删的是活动会话，账号回到“无未完成练习”状态。
- 删除历史**不会**回滚 `word_marks`，错题本是独立学习状态。
- 只能删除自己的历史；管理员也不能查看或删除他人历史。

### 6.7 时间与用时口径

- 所有时间由服务端写，避免多设备时钟不一致。
- `duration_seconds` 为“题目展示到作答”的有效秒数，单题上限 600 秒；不含离开页面、换设备、关闭浏览器的时间。
- 未完成会话展示已累计用时。

## 7. 接口清单与权限矩阵

### 7.1 权限矩阵

| 能力 | 游客 | 普通用户 | 管理员 |
|---|---|---|---|
| 词库列表/搜索/详情/发音/词根/例句查看 | ✅ | ✅ | ✅ |
| 文件列表/预览/下载 | ✅ | ✅ | ✅ |
| 练习（开始/作答/恢复/历史） | ❌ | ✅ | ✅ |
| 熟词本/错题本 | ❌ | ✅ | ✅ |
| 修改自己的密码 | ❌ | ✅ | ✅ |
| 词库新增/编辑/删除/批量操作 | ❌ | ❌ | ✅ |
| 例句/词根生成、自动填充、lookup | ❌ | ❌ | ✅ |
| PDF 导入、删除文件 | ❌ | ❌ | ✅ |
| 账号管理（创建/列表/逻辑删除） | ❌ | ❌ | ✅ |

说明：游客浏览词库时不返回任何个人标记；熟词/错题相关请求一律 401。

### 7.2 认证与账号

| 方法 | 路径 | 权限 | 入参 | 出参 |
|---|---|---|---|---|
| POST | `/api/auth/login` | 公开 | `{username, password}` | `{user}` + Set-Cookie |
| POST | `/api/auth/logout` | 登录 | — | 204 |
| GET | `/api/auth/me` | 公开（未登录 401） | — | `{user}` |
| POST | `/api/auth/password` | 登录 | `{old_password, new_password}` | 204 |
| GET | `/api/admin/users` | 管理员 | `include_deleted?` | `{items: [user]}` |
| POST | `/api/admin/users` | 管理员 | `{username, role}`（`role` 仅 `admin` / `user`） | `{user}`；初始密码 123456；重名 409 |
| DELETE | `/api/admin/users/{id}` | 管理员 | — | 204，逻辑删除 |

`user` 结构：`{id, username, role, created_at, last_login_at, password_changed_at, deleted_at}`。

管理员账号规则：

- 不能删除自己。
- 不能删除最后一个未删除的管理员。
- 逻辑删除时：写 `deleted_at=now`，吊销该账号全部令牌，把其活动 `interrupted` 会话置为 `abandoned`；熟词、错题、历史全部保留，但任何非管理员接口不再可访问。
- 不提供恢复账号与管理员重置密码；用户名在逻辑删除后仍被占用。

### 7.3 练习

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/api/practice/sessions` | 登录 | 开始练习；有活动会话时 409，`force=true` 取代旧会话 |
| GET | `/api/practice/sessions/active` | 登录 | 获取活动会话，无则 `session: null` |
| POST | `/api/practice/sessions/{id}/answers` | 登录 | 提交一题，返回判分与重练题 |
| POST | `/api/practice/sessions/{id}/advance` | 登录 | 下一题；最后一题后完成 |
| POST | `/api/practice/sessions/{id}/abandon` | 登录 | 主动放弃 |
| GET | `/api/practice/sessions` | 登录 | 历史列表 |
| GET | `/api/practice/sessions/{id}` | 登录 | 历史详情/续练数据 |
| DELETE | `/api/practice/sessions/{id}` | 登录 | 删除单条历史 |

**历史列表**

`GET /api/practice/sessions?page=1&page_size=20&status=&mode=&from=&to=`

- `status`：`completed` / `abandoned` / `interrupted`；空为全部。
- `from` / `to`：按 `started_at` 日期过滤。
- 按 `started_at` 倒序。

```json
{
  "total": 12,
  "page": 1,
  "page_size": 20,
  "items": [
    {
      "id": 42,
      "status": "interrupted",
      "is_active": true,
      "mode": "mix",
      "sources": ["List 20.pdf"],
      "question_count": 20,
      "answered_count": 8,
      "correct_count": 6,
      "wrong_count": 2,
      "accuracy": 0.75,
      "duration_seconds": 260,
      "started_at": "2026-11-17 21:03:11",
      "last_activity_at": "2026-11-17 21:08:40",
      "finished_at": ""
    }
  ]
}
```

`accuracy = correct_count / answered_count`（`answered_count=0` 时为 0）；`is_active` 仅对未被取代的 `interrupted` 为 true。

**历史详情**

`GET /api/practice/sessions/{id}`

- 按 `user_id` 过滤，跨账号一律 404。
- 返回会话摘要 + `questions`（按 `position` 升序，含 `selected_idx`、`is_correct`、`answered_at`）。
- 被取代的 `interrupted` 详情只读，不提供继续。

**删除**：`DELETE /api/practice/sessions/{id}` → 204。

### 7.4 现有接口的权限变化

| 接口 | 权限 |
|---|---|
| `GET /api/words`、`GET /api/words/{id}`、`GET /api/words/sources`、`GET /api/words/random` | 公开 |
| `GET /api/words/{id}/audio`、`/cn-audio`、`/example-audio`、`/audio/*` | 公开 |
| `GET /api/lists` | 公开 |
| `GET /api/files`、文件预览/下载 | 公开 |
| `POST /api/quiz` | 登录（保留一个版本周期，新前端不调用） |
| `/api/marks/*` | 登录，按当前账号 |
| `POST/PUT/DELETE /api/words*`、批量删除、lookup、自动填充、例句/词根生成、统计接口、本地模型状态 | 管理员 |
| `/api/import/pdf/*` | 管理员 |
| `DELETE /api/files/*` | 管理员 |

### 7.5 错误码

| 状态码 | 场景 |
|---|---|
| 400 | 参数不合法、position 与当前题不一致、未作答就 advance、completed/被取代会话的 abandon、改密规则不满足或原密码错误 |
| 401 | 未登录、登录失败、令牌过期/吊销、账号已删除 |
| 403 | 已登录但无管理员权限 |
| 404 | 用户/会话不存在，或会话不属于当前账号 |
| 409 | 已有活动会话、用户名重复、会话已被取代 |
| 422 | Pydantic 校验失败 |

## 8. 前端设计

### 8.1 路由与守卫

| 路径 | 页面 | 访问权限 |
|---|---|---|
| `/` | 单词学习 | 公开（个人操作需登录） |
| `/files` | 文件下载 | 公开（删除按钮仅管理员） |
| `/login` | 登录 | 公开 |
| `/quiz` | 翻译练习 | 登录 |
| `/marks` | 复习本 | 登录 |
| `/history` | 练习历史 | 登录 |
| `/history/:id` | 练习详情 | 登录 |
| `/admin` | 词库与账号管理 | 管理员 |

- 新增 `frontend/src/composables/auth.js`：保存当前用户、`fetchMe()`、`login()`、`logout()`、`changePassword()`。
- 应用启动先 `GET /api/auth/me`：401 视为游客；登录后保存 `user`（含 `role`）。
- `router.beforeEach`：
  - 目标为登录页：已登录则跳首页。
  - 目标需要登录且为游客：跳 `/login?redirect=<目标>`。
  - 目标为 `/admin` 且非管理员：跳首页并提示无权限。
- Axios 响应拦截器：`/api/auth/me` 的 401 只清空登录态、不跳转（用于游客探测）；其他受保护接口 401 清空登录态并跳登录页（登录请求除外）；403 提示“无权操作”。

### 8.2 登录页

- 字段：用户名、密码；按钮“登录”。
- 说明文案：“账号由管理员创建，初始密码请向管理员获取”。
- 没有“创建账号”入口（本期）。
- 登录成功回到 `redirect` 或首页。

### 8.3 顶栏

- 游客：显示“登录”按钮。
- 登录用户：用户名菜单，包含：
  - “修改密码”（打开对话框）；
  - “管理后台”（仅 `role='admin'`）；
  - “退出登录”。
- `password_changed_at` 为空时，菜单内提示“当前为初始密码，建议修改”。
- 不再有“切换用户”，切换账号即退出后重新登录。

### 8.4 修改密码对话框

- 字段：原密码、新密码、确认新密码。
- 前端校验：两次新密码一致、长度 8–64、含字母和数字。
- 成功后提示“密码已修改，其他设备需重新登录”，后端已吊销其他令牌。
- 失败按后端错误展示（原密码错误、规则不满足）。

### 8.5 单词学习页（`WordSearch.vue`）

- 游客可用：搜索、字母/来源筛选、查看释义/音标/词根/例句、播放发音、文件来源展示。
- 游客不可用：
  - 不请求 `/api/marks/counts`、`/api/marks`，不显示熟词数量；
  - “标熟”按钮点击时提示“登录后可标记熟词”并跳登录；
  - “隐藏熟词”开关禁用并附提示；
  - 例句/词根生成、写词库等按钮不显示（仅管理员可见）。
- 登录用户：恢复现有标熟、隐藏熟词、连续播放等能力，数据按账号。
- 管理员：额外显示词库编辑、例句/词根生成入口。

### 8.6 翻译练习页（`Quiz.vue`）

**进入页面**

1. 调用 `GET /api/practice/sessions/active`。
2. 有活动会话：显示“上次练习未完成（第 X/Y 题）· 继续 / 放弃并重新开始”。
   - 继续：用返回的题目和 `current_position` 进入答题区；当前题已回答则展示反馈。
   - 放弃并重新开始：先 `POST /abandon`，再开始新练习。
3. 无活动会话：显示配置面板（模式、题量、词表范围、过滤熟词、只做错题）。

**开始练习**

- 调用 `POST /api/practice/sessions`。
- 409（其他标签页/设备已开始）时提示“已有未完成练习”，提供：
  - “继续那次”：调用 active 并恢复；
  - “开始新的（旧的转为历史）”：`force=true`，提示旧练习会保留为历史但不能再继续。
- 用服务端返回的题目初始化列表，每题保留 `position`。

**作答**

- `choose(i)` 调用作答接口，携带 `position`、`selected_idx`、`elapsed_seconds`。
- 用响应设置 `is_correct`、`correct_idx`、`answered`，并按 `inserted_retries` 的 `position` 升序插入本地重练题。
- 删除前端 `createRetryQuestion`、`scheduleRetries`、`recordWrongAnswer`；重练与错题累计全部由后端完成。
- 提交失败：停留当前题，提示“提交失败，请重试”；不提供离线作答。

**下一题**

- 调用 advance。
- `completed` 进入结果页，分数与用时使用服务端摘要。
- `interrupted` 更新 `current_position` 并展示下一题。

**结果页**

- 展示正确数/题量、正确率、用时、状态；提示“已记录到练习历史”。
- 提供“查看本次详情”（跳 `/history/{id}`）与“返回练习中心”。

**其他**

- 保留音频播放、标熟（`addMark('familiar')`）、词根展示。
- 保留 `migrateLocalWrong()`：登录后若存在 `vocab-hub-wrong`，调用 `/api/marks/import` 导入当前账号后删除旧键。
- 移除本地快照恢复相关代码。

### 8.7 历史列表（`/history`）

- 筛选：状态（全部/完成/放弃/中断未完成）、模式、日期范围。
- 列表项：开始时间、模式、词表范围、题量、已答/答对、正确率、用时、状态徽标。
- `is_active=true` 的中断会话显示“继续”；被取代的中断会话只显示“已中断”，无继续按钮。
- 每条提供“删除”，二次确认；提示“删除记录不影响错题本”。
- 分页沿用现有 `el-pagination` 风格，每页 20。

### 8.8 历史详情（`/history/:id`）

- 头部：开始/结束时间、模式、词表范围、题量、已答、正确率、用时、状态。
- 题目明细：序号、单词 + 音标 + 发音、题型、你的答案、正确答案、对错、作答时间。
- 重练行显示“错题重练 · 第 n/3 次”，不计分。
- 未作答行显示“未作答”并置灰。
- 操作：“继续本次”（仅 `is_active` 的中断会话）、“删除记录”。

### 8.9 管理后台（`/admin`）

- 仅管理员可进入；普通用户导航中不显示入口。
- 现有词库管理、PDF 导入保留。
- 新增“账号管理”区：
  - 列表：用户名、角色、创建时间、最近登录、是否已改密、状态（正常/已删除）。
  - 创建账号：用户名 + 角色（默认普通用户）；成功后提示初始密码 `123456`。
  - 逻辑删除：二次确认；自己与最后一个管理员不可删除。
  - 不提供恢复账号与重置他人密码。

### 8.10 文件页（`/files`）

- 游客与普通用户可查看、预览、下载。
- “删除文件”按钮仅管理员可见，接口同时做权限校验。

## 9. 与现有 `quiz` 接口和 `quizSession.js` 的衔接

### 9.1 `POST /api/quiz`

- 保留路径与请求/响应结构，保留一个版本周期（D13）。
- 逻辑不变，仅把熟词/错题过滤改为当前登录账号；未登录 401。
- 新前端不再调用；开始练习接口直接复用 `crud.get_words_by_lists` + `services.distractor.build_quiz`，不经过 HTTP 自调用。

### 9.2 `composables/quizSession.js`

- 删除快照写入与恢复逻辑，练习状态以服务端为准。
- 保留一个一次性清理函数（可留在原文件或并入 `auth.js`）：登录成功后移除 `vocab-hub-quiz-session-v1` 及历史变体键，并提示一次“旧版本地进度已不再使用”。
- 新增 `composables/practiceSession.js` 管理服务端会话调用（开始、作答、下一题、放弃、恢复、历史查询），避免逻辑堆在 `Quiz.vue`。

### 9.3 localStorage 去留

| 键 | 去留 | 作用 |
|---|---|---|
| 登录态 | **不存 localStorage** | HttpOnly Cookie 承载 |
| `vocab-hub-quiz-session-v1` | **删除** | 一次性清理旧快照 |
| `vocab-hub-wrong` | 保留到迁移完成 | 旧错题一次性导入当前账号 |
| `vocab-hub-sources` | 保留 | 词表范围 UI 偏好（浏览器级） |
| `vocab-hub-theme` | 保留 | 主题 |
| 播放模式、间隔、隐藏熟词、例句来源 | 保留 | 单词学习页 UI 偏好（非个人数据接口） |

结论：localStorage 不再承担练习进度；跨设备续练完全依赖服务端。

## 10. 数据迁移

### 10.1 启动顺序

`init_db()` 中依次执行：

1. `create_all` 创建 `users`、`auth_tokens`、`practice_sessions`、`practice_questions`。
2. `_migrate_users(conn)`：
   - `word_marks` 缺少 `user_id` 时加列（`INTEGER NOT NULL DEFAULT 0`）；
   - 重建唯一约束为 `(user_id, word_id, kind)`；
   - 建索引。
3. 确保管理员存在（5.1）：
   - `users` 表为空 → 创建 `VOCAB_ADMIN_USERNAME`（默认 `admin`）/ `123456` / `role='admin'`；
   - 有账号但无未删除管理员 → 提升 `id` 最小的未删除账号；
   - 无任何未删除账号但有已删除记录 → 只记录严重日志，等待人工处理。
4. 认领旧数据：若存在 `user_id=0` 的 `word_marks`，且有未删除管理员，则归给 `id` 最小的未删除管理员。

### 10.2 `word_marks` 结构升级

**SQLite**（旧唯一约束不能直接删除，必须重建表）：

1. `CREATE TABLE word_marks_new (..., user_id INTEGER NOT NULL DEFAULT 0, ..., UNIQUE(user_id, word_id, kind))`。
2. `INSERT INTO word_marks_new (user_id, word_id, kind, wrong_count, created_at, last_at) SELECT 0, word_id, kind, wrong_count, created_at, last_at FROM word_marks`。
3. `DROP TABLE word_marks`。
4. `ALTER TABLE word_marks_new RENAME TO word_marks`。
5. 重建 `word_id`、`user_id` 索引。

**MySQL**：

```sql
ALTER TABLE word_marks DROP INDEX uq_word_mark;
ALTER TABLE word_marks ADD COLUMN user_id INT NOT NULL DEFAULT 0;
ALTER TABLE word_marks ADD UNIQUE KEY uq_word_mark_user (user_id, word_id, kind);
ALTER TABLE word_marks ADD INDEX ix_word_marks_user (user_id);
```

要求：迁移前检查列/索引是否存在，保证幂等；执行前备份数据库。

### 10.3 旧全局 `word_marks` 的最终归属

1. 升级后旧标记先保留为 `user_id=0`。
2. 启动时确保管理员存在后，把 `user_id=0` 的标记全部归给 `id` 最小的未删除管理员。
3. 该管理员即“第一个创建的账号”（首次启动自动创建），因此满足“旧数据归第一个管理员”的决策。
4. 其他账号从空熟词本/错题本开始。

### 10.4 旧 localStorage 数据

| 数据 | 处理 |
|---|---|
| `vocab-hub-quiz-session-v1` | 登录成功后删除，不再恢复；提示一次 |
| `vocab-hub-wrong` | 登录后调用 `/api/marks/import` 导入当前账号，成功后删除 |
| 词表范围、主题等偏好 | 保留 |

`/api/marks/import` 需要登录；多人共用浏览器时，谁先登录谁认领旧错题。

### 10.5 部署顺序

1. 备份 `backend/data/vocab.db`（或 `mysqldump`）。
2. 部署新后端，首次启动完成建表、迁移、管理员创建与旧数据认领。
3. 构建前端：`npm run build`，同步 `frontend/dist` 到 `backend/dist`。
4. 重启后端，使用启动时创建的管理员账号登录（默认 `admin / 123456`）并立即修改密码。
5. 旧前端构建在新后端上会持续 401，必须前后端一起发布。

### 10.6 SQLite → MySQL 迁移脚本

`backend/scripts/migrate_sqlite_to_mysql.py` 需同步更新：

- 引入 `User`、`AuthToken`、`PracticeSession`、`PracticeQuestion`。
- 迁移顺序：`users` → `word_marks` → `practice_sessions` → `practice_questions`。
- 幂等键：`users.id` / `username`、`(user_id, word_id, kind)`、`practice_sessions.id`、`practice_questions.id`。
- 源库 `word_marks` 没有 `user_id` 时补 0；目标库按 10.3 归给首个管理员。
- 不复制 `auth_tokens`（令牌不跨库复制），用户重新登录；不复制音频与资料文件。

### 10.7 回滚

- 新表可整体删除；`word_marks` 结构变更需恢复迁移前备份。
- 前后端必须一起回滚，旧前端与新后端不兼容。

## 11. 安全与风险

| 风险 | 说明 | 处置 |
|---|---|---|
| 初始密码公开 | 所有新账号初始都是 `123456`，含自动创建的管理员 | 账号只能由管理员创建；文档要求首次登录立即改密；管理列表标记未改密账号；不强制改密 |
| 自助注册缺失 | 无管理员时无法建号 | 启动自动创建管理员；最后一个管理员不可删除 |
| 管理员账号被盗 | 可改词库、删文件、建号 | 改密 + 强密码；公网必须 HTTPS；后续可加登录限流 |
| 无登录限流 | 登录接口可被暴力尝试 | 本期不实现；公网需反向代理限流 |
| 逻辑删除不等于擦除 | 数据仍保留在库中 | 管理界面明确“已删除”；如需彻底删除另立需求 |
| 用户名不可复用 | 删除后仍占用 | 避免历史归属混乱；接受该限制 |
| 共用浏览器 | 游客浏览会缓存词表等 UI 偏好 | 个人数据不落 localStorage；离开时退出登录 |
| XSS | 页面脚本可代用户请求 | HttpOnly Cookie；保持输出转义 |
| 多标签页并发 | 同一账号抢 `current_position` | 作答接口校验 position，冲突 400，前端提示刷新 |
| 删除历史误解 | 以为会同时清错题 | 界面与文档明确“删除记录不影响错题本” |

## 12. 定稿假设与遗留事项

用户已确认第 1 节全部决策，**没有阻塞开工的待确认项**。

以下为实现层的最小必要假设，如不认可可在开工前调整，但不影响整体设计：

| # | 假设 | 说明 |
|---|---|---|
| A1 | 首个管理员用户名默认 `admin`，可用 `VOCAB_ADMIN_USERNAME` 覆盖；密码 `123456` | 仅用于无账号时的引导；不写死在接口入参 |
| A2 | 改密规则：8–64 位，至少一个字母和一个数字，不能与原密码相同 | 初始密码不受该规则限制，仅约束新密码 |
| A3 | 逻辑删除保留用户名与全部数据，不提供恢复 | 避免历史与错词归属混乱 |
| A4 | 本期不提供管理员重置他人密码、忘记密码找回 | 忘记密码只能由本人记得；后续扩展 |
| A5 | 被取代的未完成会话仍为 `interrupted`，仅 `is_active=false` | 与 D15 一致；历史中可见但不可继续 |
| A6 | 删除历史不回滚错题本 | 错题是独立学习状态 |

## 13. 验收要点

1. 未登录可浏览词库、查看详情、播放音频、下载文件；访问 `/quiz`、`/marks`、`/history` 跳登录。
2. 首次启动自动生成管理员（默认 `admin / 123456`）；登录后可改密，改密后其他设备令牌失效、当前会话可用。
3. 管理员可创建普通用户与管理员；普通用户看不到 `/admin`，调用管理接口返回 403。
4. 普通用户登录后可用 `123456` 登录；登录页没有注册入口。
5. 两个账号的熟词、错题、历史互不可见；词库内容一致。
6. 游客在单词学习页看不到熟词数量，标熟提示登录；登录后功能恢复。
7. 开始练习后关闭浏览器，换设备登录同一账号，恢复到同一题、同一选项顺序、同一重练进度。
8. 当前题已回答时恢复，仍显示反馈，不重复计分、不重复累计错题。
9. 答错插入 3 次重练；重练不计分、不再产生重练、不增加错题次数。
10. 完成、主动放弃、直接关闭分别得到 `completed`、`abandoned`、`interrupted`；开始新练习后旧的中断会话 `is_active=false`，不可继续。
11. 删除历史后列表与详情不可见，错题本不受影响。
12. 逻辑删除账号后：该账号无法登录、令牌失效、活动会话变为放弃；熟词/错题/历史仍在库中且其他账号不可见；不能删除自己或最后一个管理员。
13. 旧全局熟词/错题全部归首个管理员；其他账号为空。
14. 旧 `vocab-hub-quiz-session-v1` 被清理，旧 `vocab-hub-wrong` 只导入一次。
15. `npm run build` 通过，接口文档可正常打开。

## 14. 实施拆分与影响文件

**后端**

- `app/models.py`：新增 `User`、`AuthToken`、`PracticeSession`、`PracticeQuestion`；`WordMark` 加 `user_id` 与新约束。
- `app/schemas.py`：认证、账号、会话、题目、历史的请求/响应模型。
- `app/crud.py`：marks 按用户；用户、令牌、会话、题目 CRUD 与分页。
- `app/database.py`：`word_marks` 迁移、管理员引导、旧数据认领。
- `app/services/auth.py`（新增）：PBKDF2、令牌签发/校验、初始密码常量、改密规则。
- `app/deps.py`（新增）：Cookie 解析、`require_user`、`require_admin`。
- `app/routers/auth.py`、`routers/admin.py`、`routers/practice.py`（新增）。
- `app/routers/quiz.py`、`routers/marks.py`：按当前账号过滤。
- `app/routers/words.py`、`routers/files.py`、`routers/import_pdf.py`：公开读/管理员写的权限拆分。
- `app/main.py`：注册路由与统一权限依赖。
- `scripts/migrate_sqlite_to_mysql.py`：新表、角色、`user_id`。

**前端**

- `src/api/index.js`：401/403 拦截、认证与练习接口封装。
- `src/composables/auth.js`、`practiceSession.js`（新增）。
- `src/composables/quizSession.js`：删除快照读写，保留旧键清理。
- `src/views/Login.vue`、`History.vue`、`HistoryDetail.vue`（新增）。
- `src/views/Quiz.vue`：服务端会话、逐题提交、废弃本地重练与快照。
- `src/views/WordSearch.vue`：游客只读、登录后标熟、管理员生成入口。
- `src/views/Admin.vue`：权限守卫、账号管理区。
- `src/views/Files.vue`：删除按钮按角色显示。
- `src/router/index.js`：登录/管理员守卫与历史路由。
- `src/App.vue`：游客登录按钮、用户菜单、改密对话框。

**文档与部署**

- `README.md`：账号、角色、初始管理员、Cookie、部署顺序、旧数据归属。
- 发布说明：必须同时更新前端构建，旧 `dist` 不可用；首次登录立即改密。
