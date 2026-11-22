# 英译中自评练习（认识 / 不认识）设计方案

- 日期：2026-11-21
- 范围：仅方案与评审，不改代码
- 代码基线：`master`（本地工作区 2026-11-21）
- 目标模块：新的「英译中自评」练习，一课一个词，自评 → 选义/揭示 → 同族词 → 下一题

---

## 0. 结论速览

| 议题 | 推荐结论 |
|---|---|
| 载体 | **新建 `/recall` 页面 + 复用现有练习会话/历史/续练能力**，不把两段式流程塞进 `Quiz.vue` |
| 会话与数据 | 复用 `practice_sessions` / `practice_questions`，新增模式值 `recall`；只加 2 个字段（`self_rating`、`unknown_count`），不新建业务表 |
| 提交方式 | **两步提交**：自评单独落库（`POST /self-rating`），认识后再提交选项；保证看释义后直接退出也能正确记录 |
| 认识+选错 | 记入错题本（沿用 `crud.add_mark(kind="wrong", increment=True)`），第一版**不插入 3 次重练** |
| 不认识 | 只记在题干与会话统计（`unknown_count`），**不进错题本、不改 SRS 到期**；第一版不单独建表 |
| 干扰义项 | 完全复用现有 `generate_distractors`（同词性 → 释义冲突剔除 → 拼写相似），同难度用「同词表/同来源」近似；不足 3 个时补池，仍不足则该题降级为「直接揭示」 |
| 同族词 | 取 `words.roots_data.kin` / `words.kin`（现有字段，**不在会话创建时调模型实时生成**）；释义用本地词典 `dict_local.lookup` 补全，取不到再查项目词库，最后显示「本地词典未收录」 |
| 同族词面板 | **复用 `WordRootsCard.vue`**，增加 `kinDetails` 入参（只读展示释义），现有练习页行为不变 |
| 历史与统计 | 进练习历史（三态不变）；正确率分母剔除「不认识」，教师周统计同步修正 |
| 每日计划 | 第一版不接入「不认识」；计划仍固定 `en2zh` |

需要拍板的选项见第 11 节 **D1–D10**。

---

## 1. 现状核实

| 项目 | 事实（含位置） |
|---|---|
| 练习会话 | `practice_sessions` 为服务端权威会话，状态 `interrupted / abandoned / completed`，另有 `superseded_at` 表示被新会话顶掉（`backend/app/models.py:245`、`backend/app/routers/practice.py:32`、`:101-112`） |
| 题目存储 | 每题一行 `practice_questions`，完整题面存 `payload` JSON，另有 `selected_idx / is_correct / kind(original|retry) / retry_no`（`backend/app/models.py:277-288`、`routers/practice.py:74-98`） |
| 出题 | `build_quiz` 为每个词生成 `en2zh` + `zh2en` 两题，按模式过滤后打乱（`backend/app/services/distractor.py:85-151`） |
| 干扰项 | 同词性优先 → 中文释义冲突剔除（同义项/≥3 字包含）→ 按拼写相似度排序取前 10 随机 3 个（`services/distractor.py:30-82`） |
| 提交与重练 | 提交时判定对错、更新会话计数；答错插入 3 条 `retry` 题（错题重练），答对调用 `advance_wrong_mark`（`routers/practice.py:425-512`） |
| 错题本 / SRS | `word_marks(kind=wrong)`：答错 `wrong_count+1`、`correct_streak=0`、`due_at=now+10min`；答对走 1/3/7 天阶梯，连续两次答对删除（`backend/app/crud.py:917-981`） |
| 熟词/错题计数 | `GET /api/marks/counts` 返回 `familiar/wrong/due`（`routers/marks.py:47-52`、`schemas.py:245-248`） |
| 练习历史三态 | 历史页按 `completed/abandoned/interrupted` 与 `mix/en2zh/zh2en` 筛选（`frontend/src/views/History.vue:13-24`） |
| 历史详情 | 逐题显示题型、是否错题重练、你的答案/正确答案（`frontend/src/views/HistoryDetail.vue:52-76`） |
| 词根词缀面板 | `WordRootsCard.vue` 接收 `parts/explanation/kin/rawRoots`；点同族词时用 **`/api/words` 项目词库** 精确匹配，未命中显示「词库未收录该词」（`frontend/src/components/WordRootsCard.vue:14-34`、`:75-108`） |
| 同族词来源 | `words.roots_data.kin`（JSON，≤3 个）与 `words.kin`（逗号串）；由内置词根词典的示例词（`services/roots.py:155-173`）或本地模型生成（`services/roots.py:236-281`），批量填充写入 `routers/words.py:177-188`；**没有独立的「词族」数据表或索引** |
| 本地词典 | SQLite 只读 ECDICT：`dict_entries`（`headword/word/phonetic/translation/definition/pos/tags/collins/oxford/bnc_rank/frq_rank/exchange`）+ `dict_forms`；精确查询含词形回退（`services/dict_local.py:29-92`、`routers/dict.py:17-23`） |
| 每日计划 | 规则预筛 + 模型取舍，允许降级；计划开练时强制 `mode="en2zh"` 且一词一题（`services/daily_plan.py:171-258`、`routers/practice.py:214-228`） |
| 学习概览 | `today_answered/today_correct/today_accuracy` 直接按 `practice_questions` 统计（`routers/stats.py:25-37`）；教师周统计用会话 `answered_count/correct_count`（`routers/teacher.py:353-408`） |
| 迁移方式 | 启动不建表，部署时跑 `scripts/init_db.py` → `database.init_db()`，逐项 `_add_column` 幂等迁移（`backend/app/database.py:259-262`、`:615-630`） |

**截图对应现象**：`lat` 这类词根与 `lateral / latitude / latus` 同族词来自本地模型生成的 `roots_data`，其中 `latus` 不在项目词库，因此现有面板在 `/api/words` 查不到，显示「词库未收录该词」。这说明新模块必须**先查本地词典**，不能沿用项目词库查询。

---

## 2. 交互流程与页面状态

### 2.1 单题状态机

```
[rate 自评]
  ├─ 认识 → [choose 选中文释义] ─ 选对 → [feedback 认识·答对]
  │                              └ 选错 → [feedback 认识·答错 + 正确释义]
  └─ 不认识 → [feedback 不认识 + 直接展示正式词义]
                              ↓
                     [family 同族词词义]（与 feedback 同屏，向下展开）
                              ↓
                     [next 下一题]（手动；认识+答对可受「自动下一题」开关控制）
```

- `rate` 阶段只展示英文单词、音标、发音按钮；**不提前露出任何中文**。
- `choose` 阶段展示 4 个中文义项（A–D），支持键盘 1–4 / A–D 与点击，提交后锁定。
- `feedback` 阶段：
  - 认识+答对：绿色「认识 · 答对」，展示完整词义。
  - 认识+答错：红色「认识 · 答错」，标出正确项，提示「已记入错题本」。
  - 不认识：中性提示「不认识 · 已记录」，直接展示正式词义（词性 + 完整释义 + 例句/翻译），**不显示选项**。
- 三种结果都进入同一块「同族词」区域：同族词 chip + 每个词的音标与中文释义；下方保留「词根词缀」成分说明。无数据时整块不渲染，不显示错误。
- 音频沿用现有 `/api/words/{id}/audio`、`/api/words/{id}/example-audio`，失败静默。

### 2.2 页面级状态

| 状态 | 表现 |
|---|---|
| 配置态 | 选择词表范围、题量（以「词数」计）、过滤熟词、只做错题；**没有混合/中→英选项**，模式固定为自评 |
| 进行中 | 顶部：第 x / N 词 + 进度条；无「错题重练」标识（第一版不插重练） |
| 恢复态 | 进入页面先 `GET /api/practice/sessions/active`；若 active 会话是 `recall`，显示「上次练习未完成」横幅与「继续 / 放弃进度」 |
| 冲突态 | active 会话是其它模式 → 409 弹窗：「开始自评练习会结束当前练习（旧练习保留在历史中）」→ `force: true` |
| 结果态 | 认识 X（答对 Y / 答错 Z）· 不认识 M · 正确率 = Y / X；错词列表 +「只用这些错词再练一轮」（走现有 `en2zh`）；「查看本次详情」；「返回练习中心」 |

### 2.3 中途退出与重复进入

- **自评后即落库**：点「认识/不认识」就发请求，服务端记录 `self_rating`，因此关页、切后台、刷新都不会丢自评。
- **恢复到正确步骤**（由服务端字段推导，前端不缓存在 localStorage）：
  - `self_rating = ""` → 回到自评；
  - `self_rating = known` 且 `selected_idx = NULL` → 回到选项；
  - `self_rating = known` 且有 `selected_idx` → 回到反馈；
  - `self_rating = unknown` → 回到揭示 + 同族词。
- **被新会话顶掉**：旧会话 `superseded_at` 置位、状态仍为 `interrupted`，历史可见但不能再作答（现有行为，接口返回 409）。
- **从历史详情重复进入已完成会话**：只读，不提供作答；「再练一次」按现有方式新建会话。
- **两个标签页同时答**：位置校验会拒绝后到请求（见 9.4）。

---

## 3. 结果记录与错题本 / SRS 衔接

### 3.1 记录矩阵（推荐）

| 用户动作 | `practice_questions` | 会话计数 | 错题本 `word_marks(wrong)` | SRS |
|---|---|---|---|---|
| 认识 + 选对 | `self_rating=known`、`selected_idx`、`is_correct=1`、`answered_at` | `answered_count+1`、`correct_count+1` | 不新增；若已是错题则 `advance_wrong_mark`（1/3/7 阶梯，连续两次答对移除） | 按现有规则推进 |
| 认识 + 选错 | `self_rating=known`、`selected_idx`、`is_correct=0`、`answered_at` | `answered_count+1`、`wrong_count+1` | `add_mark(wrong, increment=True)` → `wrong_count+1`、`correct_streak=0`、`due_at=now+10min` | 立即回到待复习 |
| 不认识 | `self_rating=unknown`、`selected_idx=NULL`、`is_correct=NULL`、`answered_at` | `answered_count+1`、`unknown_count+1` | **不写入** | **不修改**（不调用 `advance_wrong_mark`，也不改 `due_at`） |
| 自评后退出 | 只写 `self_rating`；`answered_at` 为空 | 不计入 | 不写入 | 不修改 |

**为什么「不认识」的 `is_correct` 用 NULL**：现有所有统计与详情页都以 `is_correct` 判断对错；NULL 表示「已作答复但无对错」，天然不会被算成答错，也不会误显示为「错误」。

**为什么 `answered_count` 包含「不认识」**：它是「已完成题数」的口径，用于进度与恢复横幅；正确率单独计算（见 3.2）。

### 3.2 统计口径

- 结果页：`正确率 = correct_count / (correct_count + wrong_count)`，分母为「自评认识」的题数；「不认识」单独展示，不稀释正确率。
- 学习概览 `GET /api/stats/overview`：`today_answered` 继续统计所有 `answered_at`（含不认识，代表今天确实练了）；`today_correct / today_accuracy` 的分母改为 `is_correct IS NOT NULL` 的题，避免不认识把正确率拉低。
- 教师周统计（`routers/teacher.py` 聚合 `PracticeSession.answered_count/correct_count`）：改为按 `practice_questions` 统计 `is_correct IS NOT NULL` 的题，保持与自评模式一致；否则教师看到的学生正确率会无故下降。
- 连续打卡 `streak_days`：只要当天有 `answered_at` 即算学习日（不认识也是学习行为），不改。
- 到期复习数 `due`：不受影响（不认识不写 `word_marks`）。

### 3.3 「不认识」是否需要单独字段/统计

| 方案 | 优点 | 缺点 | 结论 |
|---|---|---|---|
| A. 只加会话计数 + 题干标记（推荐） | 迁移最小；可回溯每个词；不污染错题本语义 | 不能直接列出「我的生词」 | **第一版采用** |
| B. 复用 `word_marks` 新增 `kind="unknown"` | 无需改表结构（唯一键已含 kind） | `wrong_count` 字段被复用为「不认识次数」，语义混淆；计数接口、熟词/错题页都要过滤，易出错 | 后置（P1） |
| C. 新建 `word_recall_stats` 表 | 语义最干净，可做生词本与复习加权 | 新表 + 新接口 + 新页面，超出本轮范围 | 后置（P2） |

推荐 A，并预留升级路径：`practice_questions.self_rating` 已经是逐词事实，P1 可以据此生成「生词本」而不必回填历史。

### 3.4 与每日复习计划的关系（第一版）

- 计划生成仍只看 `word_marks(wrong)` + 近 14 天练习中的错题（`services/daily_plan.py:61-120`、`:171-258`），**不认识不进入候选**。
- 计划开练仍强制 `en2zh`，与本模块互不影响；两者共用 409 冲突与历史。
- P1 可选项：把「近 N 天自评不认识」作为低权重信号（如规则分 +4），仍只从已学词中选，不引入新词。

---

## 4. 干扰义项生成

直接复用 `generate_distractors` 的三段式规则，不另写一套：

1. **候选池**：当前会话的词集合（与现有练习一致），排除原词与释义冲突项。
2. **同词性优先**：`pos` 集合有交集优先；不足 3 个再并入其它词性。
3. **避免歧义**：沿用 `_conflict`（共享义项、≥3 字包含）剔除；新增两条硬约束：
   - 选项字符串去重（不同词的 `cn` 完全相同只保留一个）；
   - 空 `cn` 的词不进入选项池。
4. **同难度近似**：`words` 表没有难度字段，推荐用「同来源 / 同 `list_no`」作为同难度代理（同一份教材 = 同一层级）；补池时再用本地词典 `frq_rank` 分桶（前 5k / 5k–20k / 其它）匹配。
5. **选项文本**：展示「词性 + 首义」的压缩形式（如 `adj. 侧面的`），完整释义在揭示后展示；正确答案也做同样压缩，保证 4 个选项视觉等长。
6. **数量兜底**（D5）：
   - 会话词池不足 3 个干扰词 → 从全库按同词性 + 同频段补足（限制查询条数）；
   - 仍不足 → 该题自动降级为「揭示型」：不显示选项，自评「认识」后直接展示词义，并提示「本题缺少干扰项」；不计答错、不进错题本。降级数量在结果页以「N 题直接揭示」体现。

**选错后的反馈**：锁定选项，正确项高亮绿色、所选错误项红色高亮，其余淡化；展示完整词义 + 例句；按钮区提示「已记入错题本」。不做「再选一次」。

---

## 5. 同族词：来源、取数、降级

### 5.1 数据来源

- **唯一来源**：`words.roots_data.kin`（结构化 JSON）→ 回退 `words.kin`（逗号串）。
- 该字段由内置词根词典的示例词或本地模型生成，已被批量填充任务写入；**会话创建时不调用模型**（避免 20–40 个词串行等模型导致开练卡顿，也避免未配置模型时行为不确定）。
- 现有数据最多 3 个同族词（`services/roots.py:166-172`、`:217-225`），与截图一致。

### 5.2 释义取数顺序（每个同族词）

```
1) 本地词典 dict_local.lookup(word)   → 命中：cn / ipa
2) 项目词库 words 表精确匹配（大小写不敏感）
3) 都未命中 → cn 为空，标记 found=false
```

- 会话创建时一次性批量查询：复用同一个 SQLite 连接，逐个 `lookup`，结果写入该题 `payload.kin_detail`。
- 结果结构：`[{word, ipa, cn, found, source: "dict"|"words"|""}]`，前端直接渲染，点击不再发请求。
- 词典释义可能多行多义，展示时取前 1–2 个义项并截断（≤40 字），完整内容保留在 tooltip/展开中。

### 5.3 展示与降级

| 情况 | 表现 |
|---|---|
| 有同族词且有释义 | chip + 音标 + 释义，全部直接可见（不需要点开） |
| 有同族词、词典/词库都未收录 | chip 仍显示，释义位显示「本地词典未收录」；**不弹错误、不阻塞** |
| `kin` 为空但有词根成分 | 只展示词根词缀（前缀/词根/后缀 + 说明），不显示同族词区 |
| `roots_data` 与 `roots` 都为空 | 整块隐藏；单词与流程照常 |
| 同族词过多（未来放开） | 去重、排除原词及原词变形，按「词典命中优先 → frq_rank 升序」取前 5 |

**与现有面板的关系（D8）**：复用 `WordRootsCard.vue`，新增可选 `kinDetails` 入参；传入时按只读列表渲染释义（不点击、不请求），未传入时保持现在的点击查询 `/api/words` 行为。现有 `Quiz.vue` 调用点不变，风险可控。同族词区在新页面**常驻展示**，不放在「词根」折叠按钮后面。

---

## 6. 与现有会话 / 历史 / 计划 / 用户隔离的兼容

| 维度 | 处理方式 |
|---|---|
| 会话表 | 继续用 `practice_sessions`，`mode="recall"`；`question_count` = 词数（一词一题） |
| 会话状态 | 沿用三态 + `superseded_at`，不新增状态 |
| 续练 | 沿用 `GET /practice/sessions/active`；恢复位置由 `current_position` + 题干字段决定，前端不存进度 |
| 历史三态 | 自动生效；`History.vue` 只需补一个模式筛选值与文案 |
| 历史详情 | `HistoryDetail.vue` 增加 `recall` 题型展示：自评标签、未知时隐藏「你的答案」、显示「已直接揭示词义」 |
| 作业 | 允许用自评模式开作业（学生自选）；完成度仍按「原题答对过的不同单词数」累计，`unknown` 不计入，规则不变 |
| 每日计划 | 第一版不接入；计划开练仍为 `en2zh` |
| 用户隔离 | 全部接口继续 `Depends(require_user)`；会话按 `user_id` 校验归属，`deleted_at=""`；游客不可用 |
| 软删除 | 删除会话仍只写 `deleted_at`，不回退作业完成度与统计（现有行为） |
| 词被删除 | 题干是快照，仍可作答；同族词查不到时显示「未收录」 |

---

## 7. 改动范围

### 7.1 数据表（2 个字段，幂等迁移）

| 表 | 字段 | 类型 | 说明 |
|---|---|---|---|
| `practice_questions` | `self_rating` | `VARCHAR(16) DEFAULT ''` | `'' / known / unknown` |
| `practice_sessions` | `unknown_count` | `INTEGER DEFAULT 0` | 结果页与历史列表直接读，避免逐会话聚合 |

- 迁移：在 `backend/app/database.py` 新增 `_migrate_practice_recall(conn)`，内部用现有 `_add_column`，并在 `init_db()` 调用链中追加；对已有库可重复执行。
- 无需改任何部署脚本（`scripts/init_db.py`、bootstrap、deploy 均已调用 `init_db`）。

### 7.2 后端接口

| 方法 | 路径 | 改动 |
|---|---|---|
| POST | `/api/practice/sessions` | 允许 `mode="recall"`；走新的出题函数（一词一题）；其余参数（`sources/list_nos/exclude_familiar/only_wrong/word_ids/count`）语义不变 |
| POST | `/api/practice/sessions/{id}/self-rating` **新增** | 请求 `{position, rating: "known"|"unknown", elapsed_seconds}`；返回 `{position, self_rating, already_rated, reveal, session}`；未知时计入 `unknown_count` |
| POST | `/api/practice/sessions/{id}/answers` | 自评模式要求 `self_rating="known"`；答错不插 `retry`；其余判定/错题本/SRS 逻辑不变 |
| POST | `/api/practice/sessions/{id}/advance` | 放行条件改为：`selected_idx` 非空 **或** `self_rating="unknown"` |
| GET | `/api/practice/sessions` `/active` `/{id}` | `session` 增加 `unknown_count`；题干透出 `self_rating`、`kin_detail` |
| GET | `/api/stats/overview` | 正确率分母改为 `is_correct IS NOT NULL` |
| GET | `/api/teacher/students/{id}/overview` 等 | 周统计改为按题统计 `is_correct IS NOT NULL` |

### 7.3 后端服务

| 文件 | 改动 |
|---|---|
| `backend/app/services/recall.py` **新增** | `build_recall_questions(words)`：压缩释义、调用 `generate_distractors`、解析 `roots_data.kin`、批量查本地词典生成 `kin_detail`、单词无释义跳过 |
| `backend/app/services/distractor.py` | 仅抽/复用现有函数，不改 `build_quiz` 行为（必要时把 `_cn_terms` 等公开给 recall 使用） |
| `backend/app/services/quiz_service.py` | 按 mode 分派：`recall` 走新函数，其它保持原样 |
| `backend/app/services/dict_local.py` | 复用 `lookup(word, conn=...)`；不改查询逻辑 |
| `backend/app/schemas.py` | `PracticeStartIn` 注释补 `recall`；新增 `PracticeRateIn` |
| `backend/app/routers/practice.py` | 模式校验、创建分发、`_summary`、新接口、answer/advance 守卫 |
| `backend/app/models.py` + `database.py` | 两个字段 + 幂等迁移 |
| `backend/app/routers/stats.py`、`routers/teacher.py` | 正确率口径修正 |

### 7.4 前端

| 文件 | 改动 |
|---|---|
| `frontend/src/views/Recall.vue` **新增** | 配置态 / 进行中 / 恢复横幅 / 结果页；四段状态机；键盘操作；音频；错误静默处理 |
| `frontend/src/router/index.js` | 新增 `/recall`（`requiresAuth`） |
| `frontend/src/App.vue` | 顶部导航在「翻译练习」旁增加「自评练习」（学生/教师/管理员均可见，与原练习一致） |
| `frontend/src/api/index.js` | 新增 `ratePracticeQuestion(sessionId, data)`；其余复用 |
| `frontend/src/components/WordRootsCard.vue` | 增加可选 `kinDetails` 只读模式；现有调用不变 |
| `frontend/src/views/History.vue` | 模式筛选加「英译中·自评」；列表展示「不认识 N」 |
| `frontend/src/views/HistoryDetail.vue` | 自评题型展示（标签、隐藏未选项、显示揭示状态） |
| `frontend/src/views/Marks.vue` | **不改**（不认识不进错题本） |

### 7.5 明确不做

- 不改现有 `mix / en2zh / zh2en` 三种模式的出题与计分。
- 不新建词族表、不做词根聚类、不在会话创建时调用本地模型。
- 不改每日计划候选与权重、不改排课/审计/账号。
- 不做教师端新页面；教师只看现有概览口径修正后的数据。

---

## 8. 出题与响应结构（示意）

会话创建返回的题干（`payload`）新增/复用字段：

```json
{
  "id": "recall-1024",
  "type": "recall",
  "word": "lateral",
  "ipa": "/ˈlætərəl/",
  "pos": "[\"adj.\"]",
  "cn": "adj. 侧面的；横向的",
  "stem": "lateral",
  "options": ["adj. 侧面的", "adj. 模糊的", "n. 纬度", "v. 延迟"],
  "answer_idx": 0,
  "example": "…",
  "example_zh": "…",
  "roots": "lat（边、侧）+ -eral（形容词后缀）",
  "roots_data": {"parts": [], "explanation": "", "kin": ["latitude", "latus"]},
  "kin_detail": [
    {"word": "latitude", "ipa": "/ˈlætɪtjuːd/", "cn": "n. 纬度", "found": true, "source": "dict"},
    {"word": "latus", "ipa": "", "cn": "", "found": false, "source": ""}
  ]
}
```

> 说明：与现有 `en2zh` 一样，正确答案随题面下发（服务端仍是判定权威）。如需完全隐藏，需要额外一次「揭示」请求，收益低，第一版不做。

自评接口返回的 `reveal` 只包含展示所需字段（`cn / pos / example / example_zh / kin_detail`），不含 `answer_idx`。

---

## 9. 边界与异常

### 9.1 无中文释义

- 出题时：`words.cn` 为空 → 用本地词典 `translation` 兜底；仍为空 → **跳过该词**，不进入会话。
- 若全部被跳过 → 400「没有可用的英译中题目（缺少中文释义）」，前端 `ElMessage` 提示，配置态保留。
- 结果页显示「已跳过 N 个无释义的词」。

### 9.2 词库 / 词典未收录

- 仅影响同族词释义，不影响答题；显示「本地词典未收录」，chip 保留（可点击复制/朗读可选，第一版不做）。
- 原词本身未收词典但项目词库有 `cn` 时，正常出题。

### 9.3 同族词过多 / 重复

- 去重（大小写不敏感）、排除原词与 `_alpha` 相同的变形；最多 5 个；不足则全部展示。
- `roots_data` 损坏/非法 JSON → 回退 `words.kin` 字符串；两者都不可用 → 隐藏该区。

### 9.4 重复提交与并发

- 自评接口：`self_rating` 已存在 → 返回 `already_rated: true` 与当前状态，**不重复计数**。
- 提交答案：`selected_idx` 已存在 → 返回既有结果（现有行为，`already_answered: true`），不重复加错题次数。
- 两个标签页：位置不一致返回 400「题目位置已变化，请刷新后重试」；前端捕获后重新拉取 `GET /sessions/{id}` 对齐状态。
- 会话被顶掉/结束：409；前端提示并回到配置态或历史。
- 前端所有提交按钮在请求中禁用，失败保留当前阶段可重试；不把答案写进 localStorage。

### 9.5 其它

- 单词含空格/连字符：出题不过滤，音频/词典查询按现有 `_WORD_RE` 校验，失败静默。
- `cn` 特别长：选项压缩到单行，揭示区完整展示并允许换行。
- 会话包含已软删除的词：题干快照可继续作答。
- 音频 503 / 网络异常：只影响播放按钮，不弹全局错误。

---

## 10. 分阶段实施

### P0（第一版必须）

1. 两个字段 + 幂等迁移，跑 `python scripts/init_db.py` 验证重复执行无报错。
2. `services/recall.py`：一词一题、压缩释义、干扰项（含补池与降级）、`kin_detail` 词典补全。
3. 会话创建支持 `recall`；新增自评接口；answer/advance 守卫调整。
4. `/recall` 页面：四段流程、恢复横幅、冲突弹窗、结果页（认识/答对/答错/不认识 + 错词重练入口）。
5. 历史与详情兼容；统计口径修正（学生概览 + 教师周统计）。
6. 验证：三种角色可见性、刷新恢复、双标签并发、词典未收录、无释义词、只做错题、词表筛选、作业入口。

### P1（观察一轮后再做）

- 「不认识」生词本（基于 `self_rating` 生成，不改历史数据）。
- 每日计划把「不认识」作为低权重候选。
- 结果页「再练一遍不认识的词」（复用 `word_ids` 开自评）。
- 干扰项按 `frq_rank` 做更细的难度匹配。

### P2（可选）

- 词族表（按词根聚合）与批量预生成，替代 `roots_data.kin` 的临时数据。
- 自评校准指标（「认识但答错率」），用于提示学生自评偏差。

---

## 11. 需要拍板的选项

| 编号 | 议题 | 选项 | 推荐 | 理由 |
|---|---|---|---|---|
| D1 | 页面载体 | A 新建 `/recall`；B 并入 `Quiz.vue` 新模式 | **A** | Quiz 已 900+ 行且三模式共用一套选项流程，两段式会显著增加条件分支；新页面可复用会话接口而不动老流程 |
| D2 | 提交方式 | A 自评单独落库；B 一次提交全部 | **A** | 看释义后直接退出也能记录「不认识」；恢复步骤准确 |
| D3 | 认识+选错是否插 3 次重练 | A 不插；B 沿用 3 次 | **A** | 自评模式一次一个词，插重练会打乱「自评—释义—同族词」节奏；错题本与结果页重练入口已覆盖巩固 |
| D4 | 「不认识」如何存 | A 仅题干+会话计数；B `word_marks(kind=unknown)`；C 新表 | **A** | 最小改动、语义清晰；B/C 留到 P1/P2 |
| D5 | 干扰项不足 | A 补池→仍不足则揭示型；B 允许少于 4 个选项；C 该词不出题 | **A** | 避免 2 选 1 的假难度，也不浪费词 |
| D6 | 作业能否用自评模式 | A 允许；B 仅练习中心可用 | **A** | 学生自选模式；完成度口径不变（只算答对的原题词） |
| D7 | 正确率口径 | A 剔除「不认识」；B 分母包含不认识 | **A** | 「不认识」不是答错，混入会误导；单独展示更有信息量 |
| D8 | 同族词面板 | A 复用 `WordRootsCard` 加 `kinDetails`；B 新建组件 | **A** | 样式与信息结构已匹配，改动局限在一个可选入参 |
| D9 | 每日计划接入不认识 | A 第一版不接；B 直接接入 | **A** | 先观察自评数据质量，避免污染现有计划排序 |
| D10 | 同族词是否实时生成 | A 只用已存字段；B 缺数据时调模型 | **A** | 开练不能等模型；未配置模型时行为必须确定 |

---

## 12. 验收清单（实施后）

- [ ] `scripts/init_db.py` 连续执行两次无报错，旧库自动多出两列。
- [ ] 学生可从导航进入 `/recall`，开始 20 词自评；每词只出现一次。
- [ ] 「认识 + 选对」不计错题；已存在的错题按 1/3/7 阶梯推进，连续两次答对移除。
- [ ] 「认识 + 选错」进入错题本，`wrong_count+1`，`due_at` 为 10 分钟后，结果页列为错词。
- [ ] 「不认识」不进错题本、`due_at` 不变，结果页与历史显示「不认识 N」。
- [ ] 自评后刷新页面，回到选项/反馈/同族词的正确步骤。
- [ ] 中途退出后重新进入出现恢复横幅；开始新练习时旧会话变「中断未完成」。
- [ ] 同族词释义来自本地词典；词典未收录时显示「本地词典未收录」且流程继续。
- [ ] 无中文释义的词被跳过；全部无释义时提示而不是 500。
- [ ] 教师端/学生端今日正确率不因「不认识」下降。
- [ ] 两个标签页同时答同一题，后提交者收到位置错误并被前端对齐。
- [ ] 教师、管理员账号看不到越权数据；游客访问 `/recall` 跳登录。
