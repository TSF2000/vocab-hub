# 每日复习计划：设计与实现方案

- 日期：2026-11-21
- 状态：设计待确认，未改代码
- 范围：学生每日复习词单（规则预筛 + 本地模型取舍），教师只读查看
- 依赖：现有 `word_marks`、`practice_sessions`、`practice_questions`、`assignments`、`assignment_items`、`lessons`、`app_settings`、`services/llm_settings.py`

## 1. 结论摘要

1. 每天为每名学生生成一份**复习词单**，默认 12 个词（允许 10–15），只从学生已有错词与练习记录中选，不引入未学新词。
2. 生成流程固定为：**规则预筛（最多 40 个候选）→ 本地模型挑选并写理由 → 严格校验 → 失败则纯规则 Top N**。规则负责所有数值计算，模型只做取舍和写一句中文理由。
3. 新增两张表：`daily_review_plans`（一份计划一行）和 `daily_review_plan_items`（选中的词、理由与生成快照）。不为统计新增任何冗余字段。
4. 计划是**只读的建议**：不创建作业、不创建课时、不改作业完成度；开始练习时复用现有 `POST /api/practice/sessions` 的 `word_ids` 能力。
5. 学生进入首页时按需生成；教师打开学生详情时读取同一份计划，缺失时用同一服务生成。不做定时任务。
6. 模型不可用、超时、返回非 JSON、字段不合格、选了候选外的词，任何一种情况都退回规则 Top N，接口仍返回 200，学生侧不中断。

## 2. 现状与可复用的基础

| 能力 | 现有实现 | 本功能怎么用 |
|---|---|---|
| 错词本 | `word_marks`：`kind="wrong"`、`wrong_count`、`due_at`、`correct_streak`、`last_at` | 规则评分的主信号 |
| 熟词本 | `word_marks`：`kind="familiar"` | 候选排除，避免把已掌握词排进复习 |
| 答题记录 | `practice_questions`：`word_id`、`is_correct`、`answered_at` | 近 14 天错误次数、最近作答时间 |
| 作业归属 | `assignments` / `assignment_items`，可带 `lesson_id` | 候选加权与上下文理由，不改变作业完成度 |
| 练习入口 | `POST /api/practice/sessions`，支持 `word_ids` 指定词出题 | 计划开始练习直接复用 |
| 本地模型 | `services/llm_settings.py` 提供 `base_url` / `model` / `timeout`，管理员在 `/admin/settings` 配置 | 不新增模型配置 |
| 时间口径 | `timeutil.now()` 固定 `Asia/Shanghai` | 计划日期按自然日划分 |
| 审计 | 不写 `audit_logs` | 计划行自带模式、降级原因与模型快照，避免每日噪声 |

不需要新建统计表，也不需要给 `word_marks` 增加“计划分”等字段。

## 3. 总体流程

```text
学生进入首页
   │
   ├─ 查当天计划（student_id + plan_date）
   │     └─ 已存在 → 直接返回（不再调用模型）
   │
   └─ 不存在 → 生成
         1. 规则预筛：错词 + 近 14 天错题 + 作业/课时上下文 → 最多 40 个候选
         2. 规则评分排序，截断
         3. 若候选为空 → 落 empty 计划，结束
         4. 读取 llm_settings 快照（地址、模型名、超时）
         5. 调用本地模型，要求只从候选里选 10–15 个并给理由
         6. 严格校验
               ├─ 通过 → mode=model，落库
               └─ 失败 → 规则 Top N，mode=rule，记录降级原因
         7. 落库并返回
```

关键原则：

- **模型不做数值计算**：候选的 `wrong_count`、`due_days`、`days_since_last`、`rule_score` 都由后端算好，模型只做排序取舍。
- **计划当天稳定**：同一学生同一天只有一份计划，重复进入首页、刷新、教师查看都返回同一份，不重复调用模型。
- **不产生新内容**：计划只包含候选词，不生成新词、不创建作业/课时。

## 4. 数据模型

### 4.1 `daily_review_plans`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `student_id` | Integer, not null, index | 学生 `users.id` |
| `plan_date` | String(10), not null | `YYYY-MM-DD`，Asia/Shanghai 自然日 |
| `status` | String(16), not null, default `ready` | `ready` / `in_progress` / `completed` / `empty` |
| `mode` | String(8), not null, default `rule` | `model` / `rule` |
| `degraded` | Integer, not null, default 0 | 1 表示模型路径失败、使用规则结果 |
| `degrade_reason` | String(64), default `""` | `timeout` / `unreachable` / `invalid_json` / `invalid_ids` / `count_out_of_range` / `model_missing` 等 |
| `model_base_url` | String(200), default `""` | 生成时实际使用的地址快照 |
| `model_name` | String(128), default `""` | 生成时实际使用的模型名 |
| `prompt_version` | String(16), default `""` | 例如 `drp-v1` |
| `candidate_count` | Integer, default 0 | 进入模型前的候选数 |
| `item_count` | Integer, default 0 | 最终词数 |
| `latency_ms` | Integer, default 0 | 模型调用耗时，规则模式记 0 |
| `practice_session_id` | Integer, nullable | 最近一次从该计划开始的练习会话 |
| `generated_at` | String(32) | 生成完成时间 |
| `started_at` | String(32), default `""` | 首次开始练习时间 |
| `completed_at` | String(32), default `""` | 关联练习完成时间 |
| `created_at` / `updated_at` | String(32) | |

约束与索引：

- `UNIQUE (student_id, plan_date)`：一天一份，天然处理并发。
- `INDEX (plan_date, status)`：教师按天查看、运维排查。
- `INDEX (student_id, plan_date)` 可被唯一键覆盖，无需重复建。

### 4.2 `daily_review_plan_items`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `plan_id` | Integer, not null, index | |
| `word_id` | Integer, not null, index | |
| `seq` | Integer, not null | 计划内顺序，从 0 开始 |
| `reason` | String(80) | 展示给学生的短理由，例如“错 3 次，已到期” |
| `rule_score` | Integer, default 0 | 生成时的规则分快照 |
| `wrong_count` | Integer, default 0 | 生成时错词次数快照 |
| `due_at` | String(32), default `""` | 生成时到期时间快照 |
| `last_wrong_at` | String(32), default `""` | 生成时最近答错时间快照 |
| `selected_by` | String(8), default `rule` | `model` / `rule` |

约束：

- `UNIQUE (plan_id, word_id)`，避免模型重复选同一个词。
- `INDEX (plan_id, seq)`。

说明：`rule_score`、`wrong_count` 等是**生成时快照**，用于解释“为什么当天选它”，不是可更新的统计冗余。后续错词次数变化不会回写计划。

### 4.3 不改的表

- `practice_sessions` 不增加 `plan_id`；计划侧保存 `practice_session_id` 即可追溯。
- `word_marks`、`practice_questions` 不加字段。
- `assignments` / `lessons` 不加字段。

## 5. 规则评分与候选筛选细则

### 5.1 数据读取

一次生成最多三次查询：

1. **错词**：`word_marks` where `user_id=:sid`、`kind='wrong'`，join `words`（`deleted_at=''`）。
2. **近 14 天答题**：`practice_questions` join `practice_sessions`（同一学生、未删除），按 `word_id` 聚合：
   - `recent_wrong = SUM(is_correct=0)`；
   - `recent_answered = COUNT(*)`；
   - `last_answered_at = MAX(answered_at)`。
3. **作业上下文**：`assignments`（`student_id=:sid`、`status in ('assigned','in_progress')`）join `assignment_items`，得到 `assignment_words` 集合与 `lesson_ids`；再查 `lessons` 中 `starts_at` 在今天到未来 3 天、`status='scheduled'` 的 `lesson_id` 集合。

熟词集合：`word_marks kind='familiar'` 的 `word_id`，候选阶段直接排除。

### 5.2 候选池

1. 基础集合 = 错词集合 ∪ 近 14 天答错过的词（后者用于“近期反复错但错词本已被连续答对移除”的边缘情况）。
2. 排除：熟词、已删除词。`cn` 为空的词不排除（避免把有效错词丢掉），提示词中该词省略释义，理由只使用学习信号。
3. 分桶：
   - **到期桶**：`due_at` 为空、为空串或 `<= now`，按规则分降序，最多 30 个。
   - **高风险桶**：未到期但 `wrong_count >= 2` 或近 14 天答错次数 `>= 1`，按规则分降序，补足到总数 40。
4. 如果到期桶不足 30，高风险桶可以补到 40；两桶合计不超过 40。
5. 如果总候选为 0，生成 `status=empty` 的计划并返回，不调用模型。

### 5.3 规则评分

所有分量为整数，便于复现与写测试：

```text
score = 0
if 已到期: score += 40
score += min(wrong_count, 5) * 6                     # 0–30
score += min(overdue_days, 14) * 1                   # 0–14
score += min(days_since_last_wrong, 30) / 2          # 0–15
if correct_streak == 0: score += 8                   # 连续答对 1 次后降权
if 在未完成作业中: score += 6
if 作业关联未来 3 天课时: score += 4
score += min(recent_wrong_14d, 3) * 3                # 0–9
```

- `overdue_days = max(0, today - due_at.date())`；`due_at` 为空按已到期处理。
- `days_since_last_wrong = max(0, today - last_at.date())`。
- 同分排序：`due_at` 升序 → `wrong_count` 降序 → `last_at` 升序 → `word_id` 升序，保证结果稳定。
- 规则模式直接取排序后的前 N 个；模型模式把候选按 `score` 降序后交给模型，并附带每项信号。

### 5.4 目标数量

- `target = 12`（推荐值，位于 10–15 区间）。
- `target = min(12, len(candidates))`；候选少于 10 时全选，不补新词。
- 模型返回数量要求：候选 `>= 10` 时必须返回 10–15 个；候选 `< 10` 时必须恰好返回全部候选。否则按“数量不合格”降级。

### 5.5 规则理由模板

规则模式或降级时，理由由模板拼接，最多两段：

- 到期：`已到期 N 天`；当天到期：`今天到期`。
- 错次：`错 N 次`。
- 久未复习：`N 天未复习`（≥7 天才显示）。
- 作业/课时：`本周作业词` / `近期课时相关`。

示例：`已到期 3 天 · 错 4 次`、`错 2 次 · 本周作业词`。理由不参与评分，只做解释。

## 6. 提示词与输出结构

### 6.1 模型配置

复用 `services.llm_settings.snapshot()`：

- 地址：`base_url`（管理员在后台设置，或环境变量锁定）。
- 模型：`model`；为空时直接走规则降级，`degrade_reason="model_missing"`。
- 超时：不复用全局 180 秒；本功能单独使用 `VOCAB_DAILY_PLAN_TIMEOUT`，默认 20 秒。
- 不新增任何模型配置项，也不读写新的 `app_settings` 键。

### 6.2 请求

系统提示：

```text
你是一名英语词汇复习助手。你只能从给定的候选词中选择今天要复习的词，
不能添加候选之外的词，不能编造词义或学习数据。
候选中的数字已经算好，不要重新计算或修改数字。
只输出 JSON，不要 Markdown，不要解释。
```

用户消息（JSON 序列化后放入 `content`）：

```json
{
  "date": "2026-11-21",
  "student": {"stage": "junior", "grade": "初二", "target_exam": "中考"},
  "target_count": 12,
  "rules": [
    "优先选择已到期、错误次数多、久未复习的词",
    "兼顾未完成作业和近期课时相关的词",
    "理由使用简体中文，不超过 20 个字，只引用给定数据"
  ],
  "candidates": [
    {
      "word_id": 123,
      "word": "achieve",
      "cn": "v. 实现；达到",
      "wrong_count": 4,
      "due": "2026-11-18 20:00:00",
      "overdue_days": 3,
      "days_since_last_wrong": 12,
      "correct_streak": 0,
      "in_open_assignment": true,
      "in_upcoming_lesson": false,
      "rule_score": 88
    }
  ]
}
```

参数建议：`temperature=0.2`、`max_tokens=1200`、`stream=false`。不强制 `response_format`，以兼容本地模型的差异；靠提示词和解析兜底。

### 6.3 期望输出

```json
{
  "picks": [
    {"word_id": 123, "reason": "已到期 3 天，错 4 次"},
    {"word_id": 456, "reason": "错 3 次，两周未复习"}
  ]
}
```

- 只允许 `picks` 数组；顺序即计划顺序。
- `word_id` 必须是候选中的整数 ID；`reason` 1–40 个字符。
- 不要求模型输出分数、日期计算或统计值。

## 7. 校验与降级

### 7.1 校验步骤

1. 取 `choices[0].message.content`，去除 ```json 代码围栏，截取第一个 `{` 到最后一个 `}`。
2. `json.loads` 失败 → `invalid_json`。
3. 顶层必须是对象，`picks` 必须是数组 → `invalid_schema`。
4. 每项必须是对象，`word_id` 可转整数，`reason` 非空字符串 → `invalid_schema`。
5. `word_id` 去重后仍在候选集合内 → 否则 `invalid_ids`。
6. 数量：候选 ≥10 时 10–15 个；候选 <10 时等于候选数 → 否则 `count_out_of_range`。
7. `reason` 截断到 40 字，去掉控制字符；为空则 `invalid_schema`。

任何一步失败都不抛 5xx，直接进入规则降级。

### 7.2 降级

- 目标数量与候选相同规则：`min(12, len(candidates))`。
- 取规则分最高的 N 个，`selected_by="rule"`，理由用模板生成。
- 计划写 `mode="rule"`、`degraded=1`、`degrade_reason` 为上述分类；`model_base_url`/`model_name` 仍记录本次尝试值，便于排查。
- 学生侧只展示“规则复习”标记，不展示原始错误；教师侧可看到降级原因。
- 模型调用只尝试一次，不重试，避免首页等待叠加。

### 7.3 异常边界

- 模型地址为空、模型名为空：直接规则模式，`model_missing`。
- 连接拒绝、DNS 失败、HTTP 非 2xx、超时：规则模式，分别记录 `unreachable` / `http_error` / `timeout`。
- 返回内容为空：`empty_content`。
- 留痕：不写 `audit_logs`。计划行本身已记录 `mode`、`degraded`、`degrade_reason`、模型地址/名称、候选数与耗时，足够追溯；避免每天每名学生都产生一条审计噪声。教师视图只展示“规则复习”和可读原因。

## 8. 接口定义

### 8.1 学生获取/生成今日计划

`GET /api/student/daily-plan`

- 权限：`require_user`，且 `role=student`；教师/管理员无权调用学生端接口。
- 行为：查 `student_id=当前用户`、`plan_date=今天`；存在直接返回；不存在则生成。
- 响应：

```json
{
  "plan": {
    "id": 88,
    "plan_date": "2026-11-21",
    "status": "ready",
    "mode": "model",
    "degraded": false,
    "degrade_reason": "",
    "item_count": 12,
    "generated_at": "2026-11-21 07:32:10",
    "practice_session_id": null
  },
  "items": [
    {
      "word_id": 123,
      "word": "achieve",
      "ipa": "/əˈtʃiːv/",
      "cn": "v. 实现；达到",
      "seq": 0,
      "reason": "已到期 3 天，错 4 次",
      "selected_by": "model"
    }
  ]
}
```

- `status`：`ready` / `in_progress` / `completed` / `empty`。
- 空计划也返回固定结构，`items=[]`，不报错。
- 生成耗时上限约 20 秒；前端显示加载态。

### 8.2 开始计划练习

复用 `POST /api/practice/sessions`，扩展一个可选字段：

```json
{
  "mode": "en2zh",
  "count": 0,
  "daily_plan_id": 88
}
```

后端在 `start_session` 内：

1. 校验计划属于当前学生、`plan_date=今天`。
2. 用 `daily_review_plan_items` 的 `word_id` 覆盖 `payload.word_ids`，并强制 `mode="en2zh"`、`count=len(word_ids)`。
   - 原因：现有 `build_quiz` 在 `mix` 模式下会为每个词生成 en2zh 和 zh2en 两题，`count=0` 会得到双倍题量；固定 en2zh + 明确 count 才能保证“每个词一题”。
3. 走现有出题、会话创建逻辑，不新增答题链路。
4. 成功后更新计划：`practice_session_id=session.id`、`started_at`（首次）、`status="in_progress"`。
5. 计划已完成时仍允许再次练习，但不再把 `status` 从 `completed` 改回；只更新 `practice_session_id`。
6. 与作业的互斥保持现状：本入口不传 `assignment_id`/`lesson_id`，因此不计入作业完成度，也不归属课时；若同时传 `daily_plan_id` 与 `assignment_id`，返回 400。

为什么扩展而不是新增接口：现有入口已经支持 `word_ids`，增加一个计划校验分支即可；新增独立接口会复制会话创建逻辑。

### 8.3 教师查看学生计划

`GET /api/teacher/students/{student_id}/daily-plan?date=YYYY-MM-DD`

- 权限：`require_staff` + 现有 `_profile_for` 访问校验（教师只能看名下 active 关系学生，管理员可看全部）。
- 默认 `date=今天`；V1 只支持最近 7 天，超出返回 400 或空结构，避免无界查询。
- 行为：与 8.1 相同服务；`date=今天` 且不存在时生成，`date` 为过去时只读不生成。
- 响应：`{student: {...}, plan: {...}, items: [...]}`；`model_base_url` 不返回给教师，只返回 `mode/degraded/degrade_reason` 与词、理由。
- 教师无写权限：不能改词、不能重新生成、不能代替学生开始练习。

### 8.4 完成状态

- 当计划关联的 `practice_session` 变为 `completed` 时，下一次读取计划把 `status` 更新为 `completed` 并写 `completed_at`；避免在答题链路里增加耦合。
- 若会话被 `superseded`/`abandoned`，计划保持 `in_progress`，学生可重新开始，`practice_session_id` 指向最新一次。

## 9. 前端呈现

### 9.1 学生首页（`WordSearch.vue`）

在现有 `overview` 统计卡上方增加“今日复习”卡片，仅 `role=student` 且已登录时显示：

- 标题：`今日复习 · 12 词`；右侧徽标：`模型推荐` 或 `规则复习`。
- 词条：前 5 个词以 chip 展示，点击 chip 打开词条详情（复用现有词典跳转或词条弹层）；悬停显示理由。
- 展开：`查看全部 12 个`，展开后展示完整列表与每词理由。
- 主按钮：`开始今日复习`。
  - 点击直接 `router.push('/quiz?plan=88')`，不在首页创建会话。
  - `Quiz.vue` 挂载时读取 `plan` 查询参数：无未完成会话时直接调用 `POST /api/practice/sessions`（`daily_plan_id`）。
  - 已有未完成会话：弹确认框“继续上次练习 / 开始今日复习”，后者带 `force=true` 结束旧会话后开始；接口返回 409 时走同一确认逻辑。
- 空计划：显示“今天没有需要复习的词，去自由练习吧”，按钮跳 `/quiz`。
- 生成中：骨架屏 + “正在为你准备今天的复习…”，不阻塞页面其他内容。
- 降级：徽标显示“规则复习”，不向学生展示技术错误；可在小字说明“今天按错词优先级安排”。

### 9.2 练习页（`Quiz.vue`）

- 增加 `plan` 查询参数处理，与现有 `assignment` / `due` 分支一致：
  - 有活跃会话 → 确认“继续上次练习 / 开始今日复习”，选择后者时带 `force=true`；
  - 无活跃会话 → 调用 `startPracticeSession({daily_plan_id, mode:'en2zh', count:0})`。
- 结果页可显示“今日复习完成”，不新增答题逻辑。
- 手动自由练习不受影响。

### 9.3 教师学生详情（`Teacher.vue`）

当前教师页只有学生列表，没有详情页。V1 在列表行增加“详情”入口，打开右侧抽屉，内容：

- 学生基本信息 + 今日答题概览（复用 `GET /api/teacher/students/{id}/overview`）。
- “今日复习计划”卡片：与学生首页同样的词、理由、模式徽标、生成时间、状态。
- 教师只读：没有开始按钮、没有改词入口。
- 若当天尚未生成：调用 8.3 生成并展示；生成失败时展示“规则复习”而不是错误堆栈。
- 展示降级原因（如“模型超时，已按规则选词”），便于教师判断。

## 10. 与现有练习、作业的关系

- **练习**：计划只决定“练哪些词”，出题、判分、错词本更新、连续答对移除、历史记录全部沿用现有逻辑。
- **作业**：计划不创建作业，不修改 `assignments`/`assignment_items`；即使某个词同时属于未完成作业，通过计划练习也不会增加该作业的完成度。这是刻意的边界，避免“每日计划”被误当作作业提交。
- **课时**：不写入 `practice_sessions.lesson_id`，不改变课时统计；课时只作为候选加权信号。
- **统计**：教师今日答题量、正确率、待复习数继续从原表实时聚合，不读计划表。
- **删词/停用**：词被逻辑删除后，读取计划时过滤；计划仍保留快照。学生停用/结课后不再生成新计划，历史计划教师仍可查。

## 11. 边界与风险

| 风险 | 处理 |
|---|---|
| 模型慢导致首页卡顿 | 默认 20 秒超时；超时立即规则降级；前端有加载态 |
| 模型乱选/编造词 | 候选 ID 白名单 + 数量/去重/理由校验，不合格整体降级 |
| 并发打开首页生成两份 | `UNIQUE(student_id, plan_date)`；冲突时回滚并读取已有计划 |
| 同一天重复调用模型 | 已存在计划直接返回，不重新生成 |
| 新学生没有错词 | 返回空计划，不塞新词，不调用模型 |
| 模型配置被改 | 计划保存生成时的地址/模型名；当天不因配置变化而重算 |
| 隐私 | 只发送单词、释义、学习统计和学段，不发送用户名、姓名、邮箱 |
| SQLite/MySQL 差异 | 新表只用 Integer/String/Text；JSON 使用 Text 存字符串 |
| 时区 | 统一用 `timeutil.today_str()` / `now_str()`（固定 +08:00） |
| 数据量 | 每生每天 1 行 + ≤15 行明细；百人规模每年约 3.6 万明细行，可忽略 |

非目标（本期不做）：

- 定时预生成、消息推送、家长可见。
- 计划内调整词、教师改词、学生换一批。
- 计划与作业合并、自动创建作业。
- 多模型对比、A/B 测试、模型评分。
- 学习效果归因（计划是否提升正确率）的物化统计。

## 12. 验收用例

1. **正常模型路径**：有 ≥12 个到期错词，模型返回 12 个合法词 → `mode=model`、`degraded=0`、理由非空、`model_base_url` 与 `model_name` 已记录。
2. **模型不可用**：地址指向未启动端口 → 接口 200、`mode=rule`、`degraded=1`、`degrade_reason=unreachable`、词数为 12（或候选数）、学生可开始练习。
3. **模型超时**：模拟 20 秒无响应 → 规则降级、`timeout`，首页在可接受时间内出结果。
4. **非法 JSON**：模型返回 Markdown 或截断 JSON → 规则降级、`invalid_json`，无非法词进入计划。
5. **候选外 ID**：模型返回不存在的 `word_id` → 整体降级、`invalid_ids`。
6. **数量不合格**：候选 20 个、模型只返回 9 个 → 规则降级、`count_out_of_range`。
7. **同一天幂等**：连续两次 `GET /api/student/daily-plan` → 同一 `plan.id`、同一批词、第二次无模型调用。
8. **无候选**：新学生无错词/无错题 → `status=empty`、`items=[]`、不调用模型。
9. **开始练习**：点击开始 → 会话词集与计划词集完全一致、每题一个词、`practice_session_id` 写回计划。
10. **作业隔离**：计划词属于某未完成作业 → 通过计划练习后，该作业完成度不变。
11. **教师可见**：教师打开自己学生详情 → 看到同一份计划；打开非名下学生 → 403/404。
12. **教师只读**：教师界面无开始/改词入口；直接调用学生端接口返回 403。
13. **熟词排除**：同时存在 wrong 与 familiar 标记的词不出现在计划中。
14. **并发**：两个请求同时生成 → 只产生一条 `daily_review_plans`，两边返回同一份。
15. **完成状态**：完成关联练习后再次读取计划 → `status=completed`、`completed_at` 非空。
16. **停用学生**：状态非 active 的学生不再生成新计划；历史计划仍可查。

## 13. 待拍板项（含推荐值）

| # | 选项 | 推荐 | 影响 |
|---|---|---|---|
| P1 | 计划是否只复习已有错词，不引入新词 | **是，仅复习已有词** | 符合“复习计划”定位；新学生可能无计划 |
| P2 | 每日词数 | **12 个**（10–15 区间） | 首页与单次练习时长 |
| P3 | 教师打开详情时是否自动生成当天计划 | **自动生成** | 教师能立即看到；会消耗一次模型调用 |
| P4 | 是否提供“重新生成/换一批” | **V1 不提供** | 保持当天稳定，避免反复调用模型 |
| P5 | 开始练习时若已有未完成会话 | **前端确认后 force 覆盖** | 避免两个会话并存；需用户明确选择 |
| P6 | 降级时学生是否看到技术原因 | **只显示“规则复习”徽标** | 不暴露模型/网络细节；教师可看原因 |
| P7 | 模型地址是否对教师可见 | **不可见，仅管理员/后端可见** | 减少内部配置暴露 |
| P8 | 过去日期的计划是否可查 | **V1 仅今天；教师可查最近 7 天** | 控制查询范围 |
| P9 | 模型超时 | **20 秒，仅一次** | 首页等待与成功率平衡 |
| P10 | 规则候选上限 | **40 个（到期最多 30）** | 提示词长度与选择质量 |
| P11 | 空计划是否落库 | **落库 `status=empty`** | 避免当天重复生成 |
| P12 | 计划练习是否计入作业完成度 | **不计入** | 保持作业与计划语义分离 |

## 14. 实施拆分（确认后执行）

1. 数据层：`models.py` 两张表 + 幂等迁移；不触碰现有表。
2. 服务层：`services/daily_plan.py`（候选、评分、提示词、解析、降级、落库）。
3. 接口层：`routers/daily_plan.py` 学生/教师读取；`practice.py` 支持 `daily_plan_id`。
4. 前端：API 封装、`WordSearch.vue` 计划卡、`Quiz.vue` plan 参数、`Teacher.vue` 详情抽屉。
5. 验证：用临时 SQLite 克隆库跑 12 条验收用例；不调用真实模型时用假地址验证降级；最后在 MySQL 现网只执行幂等建表并重启验证。
