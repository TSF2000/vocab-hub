# 本地模型内容异步生成设计方案

- 日期：2026-11-21
- 状态：待评审（本轮只出设计，不改业务代码）
- 代码基线：`master` 本地工作区 2026-11-21
- 目标：词根词缀、例句等依赖本地模型的内容改为异步生成，前端页面不再同步干等
- 约束：不引入 Redis；不改变现有学生/教师流程；模型未配置或不可达时必须有确定行为

---

## 0. 结论速览

| 议题 | 推荐结论 |
|---|---|
| 任务载体 | 新增 `generation_tasks` 表，数据库即队列；不引入 Redis / Celery |
| 执行方式 | 生产推荐「Web 进程 + 独立 worker 进程」；V1 先用同构的进程内执行器，单机部署零新增服务 |
| 任务粒度 | 单任务 = 一个单词 × 一类内容；批量任务 = 父任务 + 逐词子任务 |
| 并发约束 | **每种内容类型全局最多 1 个执行位**（`roots#1` / `examples#1`），两类可并行；由任务表 `execution_slot` 唯一索引硬保证 |
| 状态 | `pending / running / succeeded / failed / skipped / cancelled` 六态；前端只呈现四态，并区分「排队中 / 正在生成」 |
| 可靠性 | 原子领取 + 按类型执行位唯一约束 + 租约 + 心跳 + 完成 fencing + 启动/周期回收；多 worker 与重启均不丢、不重复执行 |
| 前端获取 | 轮询（提交即显示排队中，超过 10s 补充预计等待；运行 60s 后提示「仍在生成」；单任务最多 5 分钟、批量最多 30 分钟）；SSE 作为后续增强；不推荐 WebSocket |
| 缓存 | 同词 + 同类内容 + 同 `prompt_version` 复用；结果写回现有 `words` 列，任务行保留快照 |
| 接口 | 新增 `/api/generation/tasks` 系列；现有 words 接口保留或做增量适配，不破坏已有调用 |
| 兼容 | 只新增表与接口，不改现有表结构；迁移幂等；模型缺失返回 `skipped`，不返回 500 |
| 分期 | V1 覆盖 6 个现有阻塞入口 + 四态 UI + 按类型单飞；V2 独立 worker 与任务中心；V3 推送与每日计划迁移 |

需要拍板的选项见第 11 节 **D1–D8**。

---

## 1. 现状核实：哪些生成在阻塞页面

### 1.1 阻塞点清单

| # | 场景 | 入口 | 当前调用链 | 当前超时口径 | 阻塞位置 |
|---|---|---|---|---|---|
| 1 | 词根预览 | 管理员新增/编辑词点「生成拆解」 | `POST /api/words/roots/parse` → `generate_roots` → `fetch_roots_local` | 服务端 `LOCAL_LLM_TIMEOUT=180s`；前端 200s | 请求线程等模型返回；结果不落库 |
| 2 | 词根批量补全 | 管理员「批量补词根」 | 前端循环 `POST /api/words/fill-roots`，服务端逐词调模型 | 每词最多 180s；单次请求预算 120s | 每个批次请求全程占用连接；前端循环推进游标 |
| 3 | 例句批量补全 | 管理员「批量补例句」 | 前端循环 `POST /api/words/fill-examples`，服务端线程池 2 并发调模型 | 每词最多 2×180s（失败会二次尝试）；前端 300s | 单批 15 词时远超 300s，客户端先超时 |
| 4 | 单句例句重生成 | 词库/单词页管理员点「换一个」「补例句」 | `POST /api/words/{id}/regenerate-example` | 最多 2×180s；前端 200s | 按钮停在「生成中…」，客户端超时后服务端仍继续 |
| 5 | 自动填充 | 管理员新增词弹窗「自动填充」 | `POST /api/words/lookup`：有道词典 → 例句 → 词根串行 | 有道 10s；本地模型 180s；前端 **30s** | 本地模型只要超过 30s，本次必然失败且结果丢失 |
| 6 | 每日复习计划 | 学生进入首页 | `GET /api/student/daily-plan` → 规则预筛 + 模型取舍 | 模型 20s 后降级规则 | 首页请求内最多等 20s |

对应代码位置：

- 词根预览与批量：[words.py](file:///e:/Projects/vocab-hub/backend/app/routers/words.py#L128-L214)、[roots.py](file:///e:/Projects/vocab-hub/backend/app/services/roots.py#L236-L298)
- 例句批量与重生成：[words.py](file:///e:/Projects/vocab-hub/backend/app/routers/words.py#L367-L482)、[examples.py](file:///e:/Projects/vocab-hub/backend/app/services/examples.py#L126-L138)、[examples.py](file:///e:/Projects/vocab-hub/backend/app/services/examples.py#L214-L262)
- 自动填充：[words.py](file:///e:/Projects/vocab-hub/backend/app/routers/words.py#L217-L269)、[dictionary.py](file:///e:/Projects/vocab-hub/backend/app/services/dictionary.py#L183-L227)
- 每日计划：[daily_plan.py](file:///e:/Projects/vocab-hub/backend/app/services/daily_plan.py#L335-L403)、[daily_plan.py](file:///e:/Projects/vocab-hub/backend/app/services/daily_plan.py#L493-L530)
- 超时配置：[config.py](file:///e:/Projects/vocab-hub/backend/app/config.py#L54-L63)
- 前端超时：[api/index.js](file:///e:/Projects/vocab-hub/frontend/src/api/index.js#L154-L197)

### 1.2 逐个说明

**1）词根预览（`/roots/parse`）**
`generate_roots` 先查内置词根词典（毫秒级），未命中才调本地模型；模型请求是同步 `urllib`，最长 180s。前端 `parseRoots` 只等 200s，且返回值直接进表单，关闭弹窗即丢失。阻塞点是「请求线程 + 用户操作」同时被占住。

**2）词根批量（`/fill-roots`）**
服务端按 `after_id` 取一批（最多 20）逐词串行调模型，整体预算 120s（[words.py](file:///e:/Projects/vocab-hub/backend/app/routers/words.py#L167-L177)），到点返回部分结果。前端再循环下一批（[Admin.vue](file:///e:/Projects/vocab-hub/frontend/src/views/Admin.vue#L1303-L1350)）。用户切页或关浏览器，整批就停在中途，没有服务端记录。

**3）例句批量（`/fill-examples`）**
服务端用 2 个线程并发调模型（`LOCAL_LLM_MAX_WORKERS=2`），15 个词最坏要 8 轮；单句模型调用失败会重试一次（[examples.py](file:///e:/Projects/vocab-hub/backend/app/services/examples.py#L258-L262)），单句最坏约 360s。前端 axios 只等 300s，所以**页面报错时服务端仍在写库**，用户重试会叠加负载。前端循环见 [Admin.vue](file:///e:/Projects/vocab-hub/frontend/src/views/Admin.vue#L1207-L1263)。

**4）单句重生成（`/regenerate-example`）**
同步等模型，成功才写回 `words.example_*`；本地失败会自动回退免费词典（[words.py](file:///e:/Projects/vocab-hub/backend/app/routers/words.py#L457-L467)）。失败返回 502，前端只显示一条错误；若客户端先超时，模型结果仍可能稍后写入，造成「页面说失败、刷新后有例句」。

**5）自动填充（`/lookup`）**
三段串行：`fetch_dictionary`（有道，10s）→ `fetch_one`（本地模型，180s）→ `fetch_roots_kin_local`（本地模型，180s），最坏 6 分钟；而前端只等 30s（[api/index.js](file:///e:/Projects/vocab-hub/frontend/src/api/index.js#L154-L155)）。这是当前最容易被误判为「功能坏了」的路径。

**6）每日复习计划**
`GET /api/student/daily-plan` 在请求内同步等模型，最多 20s，然后**必定**返回规则结果（超时、不可达、非法 JSON、候选外 ID 都降级）。开练路径 `POST /api/practice/sessions` 只读 `plan_word_ids`（[practice.py](file:///e:/Projects/vocab-hub/backend/app/routers/practice.py#L214-L228)），不调模型。这一口径（规则预筛 + 唯一键 + 全路径降级）可以复用为异步任务的失败策略，但每日计划**本轮不改**。

### 1.3 同类的慢点（确认不在本轮范围）

| 慢点 | 现状 | 结论 |
|---|---|---|
| TTS 单词/例句/中文音频 | 磁盘缓存 + 单飞锁 + 原子替换；失败 503（`services/audio.py`） | 不迁移，保持同步短请求 |
| 音标回填 | `POST /api/words/backfill-ipa` 起 `threading.Thread` 后立即返回（[words.py](file:///e:/Projects/vocab-hub/backend/app/routers/words.py#L336-L364)） | 是有损后台线程，无状态、重启即丢；仅作为现状对照 |
| 本地模型探活 | `GET /api/words/local-model` 每次 3s 探活 | 保留同步，供前端判断「模型未配置」 |
| 模型连通性测试 | `POST /api/admin/settings/local-llm/test` 同步 30–45s | 管理员诊断接口，保留同步 |

### 1.4 可复用的现成经验

- **降级口径**：每日计划「规则预筛 + 模型只做取舍 + 超时降级 + 唯一键防重」。
- **进程内后台写入**：访客日志有界队列 + 后台线程批量写入（[access_log.py](file:///e:/Projects/vocab-hub/backend/app/services/access_log.py)），但队列有损，不能当任务队列。
- **单飞与原子替换**：音频缓存，避免同词并发写坏文件。
- **部署期独立步骤**：建表/预热已从启动流程拆出（[main.py](file:///e:/Projects/vocab-hub/backend/app/main.py#L120-L122)、[init_db.py](file:///e:/Projects/vocab-hub/backend/scripts/init_db.py#L47-L52)）。
- **幂等迁移**：`init_db()` 内逐项 `_migrate_*`（[database.py](file:///e:/Projects/vocab-hub/backend/app/database.py#L669-L677)）。
- **部署形态**：当前是单机单进程 uvicorn（[deploy.sh](file:///e:/Projects/vocab-hub/deploy.sh#L295-L317)、[deploy.ps1](file:///e:/Projects/vocab-hub/deploy.ps1#L97-L115)），没有 `--workers`。

---

## 2. 任务模型

### 2.1 任务类型与粒度

| task_type | 单任务粒度 | 结果落点 | prompt_version |
|---|---|---|---|
| `roots` | 1 个单词 | `words.roots_data` / `words.roots` / `words.kin` | `roots-v1` |
| `examples` | 1 个单词 | `words.example_en` / `example_zh` / `example_hw` | `examples-v1` |
| `daily_plan`（预留，不实现） | 1 学生 × 1 天 | `daily_review_plans` | `drp-v1` |

批量操作不新造执行模型：**父任务只是聚合进度**，真正执行的是逐词子任务。这样同一个词无论从预览、单词页还是批量进入，都共用同一条幂等记录。

### 2.2 表结构 `generation_tasks`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | 自增 |
| `task_type` | String(24) | `roots` / `examples`，建索引 |
| `status` | String(12) | `pending / running / succeeded / failed / skipped / cancelled`，(status, created_at) 索引 |
| `execution_slot` | String(24) NULL | 执行位，**唯一索引**；取值 `roots#1` / `examples#1`，仅 running 持有 |
| `cancel_requested` | Integer | 运行中收到取消请求时置 1，完成后丢弃结果 |
| `parent_id` | Integer NULL | 批量父任务 id，索引 |
| `priority` | Integer | 领取优先级：单任务 100、批量子任务 50；配合入队时间排序 |
| `subject_type` | String(16) | `word` / `text` / `batch` |
| `subject_id` | Integer NULL | `word_id`；预览未入库时为空 |
| `subject_key` | String(191) NULL | 规范化后的单词或筛选指纹 |
| `cache_key` | String(191) | 幂等/缓存键，普通索引 |
| `active_key` | String(191) NULL | 活跃期去重键，**唯一索引**；终态置空 |
| `provider` | String(16) | `auto / builtin / local / api` |
| `prompt_version` | String(24) | 提示词版本，用于缓存失效 |
| `input_json` | Text | 原始请求（word、filters、force 等） |
| `result_json` | Text | 结果快照（单任务）或计数汇总（父任务） |
| `progress_total` | Integer | 批量子任务数 |
| `progress_done` | Integer | 已完成子任务数（含失败） |
| `attempts` | Integer | 已尝试次数 |
| `max_attempts` | Integer | 默认 2 |
| `next_run_at` | String(32) | 下次可领取时间，用于退避 |
| `error_code` | String(32) | 机器可读错误码 |
| `error_message` | String(255) | 脱敏后的说明，不存原始堆栈 |
| `worker_id` | String(64) | 当前持有者 |
| `lease_until` | String(32) | 租约到期时间 |
| `model_name` | String(128) | 实际使用的模型，便于追溯 |
| `model_base_url` | String(200) | 实际地址，仅管理员可见 |
| `created_by` | Integer | 提交者（管理员） |
| `created_at` | String(32) | 创建时间 |
| `started_at` | String(32) | 首次开始时间 |
| `finished_at` | String(32) | 终态时间 |
| `updated_at` | String(32) | 最近更新时间 |

设计要点：

- 时间统一用 `timeutil.now_str()` 的 `YYYY-MM-DD HH:MM:SS` 字符串，与现有表一致；该格式可直接做字典序比较。
- `String(191)` 是 utf8mb4 下唯一索引的安全长度（191×4=764 < 767），兼顾 MySQL 5.7/8 与 SQLite。
- `active_key` 唯一索引保证「同一个词、同一类内容、同一 provider 同时只有一个活跃任务」，终态置 `NULL` 后允许历史多行（MySQL 与 SQLite 的唯一索引都允许多个 NULL）。
- 任务表与 `words` 解耦：预览未入库的单词也能有任务和结果。

### 2.3 状态流转

```
                    ┌──────────── retry（手动/自动重试且未超上限） ────────────┐
                    ▼                                                       │
 [pending]（排队）──claim + 占执行位──▶ [running]（持有 slot）──success──▶ [succeeded]（释放 slot）
     │  │                  │                                                │
     │  │                  ├──retryable fail─┴──▶ [pending]（释放 slot + next_run_at 退避）
     │  │                  │
     │  │                  ├──non-retryable / attempts 用尽──▶ [failed]（释放 slot）
     │  │                  ├──租约过期且 attempts 用尽──────────▶ [failed]（释放 slot）
     │  │                  └──cancel_requested && 调用返回──────▶ [cancelled]（丢弃结果 + 释放 slot）
     │  │
     │  └──model_unconfigured / no_work──▶ [skipped]
     └──cancel（pending / 父任务取消）──────▶ [cancelled]

 [failed] / [skipped] / [cancelled] ──手动 retry──▶ [pending]（attempts 清零）
```

| 起始 | 触发 | 条件 | 目标 |
|---|---|---|---|
| pending | worker 领取并占用执行位 | `status='pending'`、`next_run_at<=now`、该类型有空闲 slot | running |
| running | 处理成功 | 结果有效且 fencing 成功 | succeeded（释放 slot） |
| running | 可重试错误 | `attempts < max_attempts` | pending（释放 slot + 写 `next_run_at`） |
| running | 可重试错误 | `attempts >= max_attempts` | failed（释放 slot） |
| running | 不可重试错误 | 任意 | failed（释放 slot） |
| running | 模型未配置 | 地址为空 | skipped（释放 slot） |
| running | 取消请求 | `cancel_requested=1` 且模型调用返回 | cancelled（丢弃结果 + 释放 slot） |
| running | 租约过期回收 | `attempts >= max_attempts` | failed（`lease_expired`，释放 slot） |
| pending/running | 管理员取消 | 批量父任务 | cancelled（释放 slot） |
| failed/skipped/cancelled | 手动重试 | 管理员操作 | pending（重新排队等 slot） |

父任务不参与领取：子任务全部进入终态后，worker 汇总子任务状态，把父任务置为 `succeeded`（含失败计数）或 `failed`。

### 2.4 超时、重试、失败与降级

| 错误码 | 触发场景 | 可重试 | 前端文案 |
|---|---|---|---|
| `model_unconfigured` | `base_url` 为空 | 否（落 `skipped`） | 未配置本地模型 |
| `model_unavailable` | `/models` 探活为空、连接被拒 | 是 | 本地模型不可达，可重试 |
| `timeout` | 读取超时 | 是 | 生成超时，可重试 |
| `unreachable` | DNS/连接错误 | 是 | 本地模型不可达，可重试 |
| `http_error` | 模型返回 4xx/5xx | 5xx 是，4xx 否 | 模型服务报错，可重试 |
| `invalid_json` / `invalid_schema` | 模型输出无法解析或结构不符 | 是（最多 1 次） | 模型返回格式异常，可重试 |
| `empty_result` | 解析成功但无有效词根/例句 | 是 | 未生成有效内容，可重试 |
| `word_missing` | 提交的 `word_id` 已删除 | 否 | 单词不存在 |
| `lease_expired` | 执行进程崩溃/被重启 | 是（受上限约束） | 生成中断，已重新排队 |
| `cancelled` | 管理员取消 | 手动 | 已取消 |

超时与重试口径：

- 任务级超时：`roots` 60s、`examples` 45s（均可配置）；租约按「任务超时 + 60s」计算，确保执行期间不会被误回收。
- 租约使用绝对上限：`lease_until = started_at + 任务超时 + 60s`；心跳只证明进程还活着，不会无限延长占位，到点即回收。
- 模型调用超时取 `min(任务级超时, LOCAL_LLM_TIMEOUT)`；当前例句内部还会二次尝试，异步 handler 里**只允许一次模型尝试**，把重试交给任务层统一控制，避免 2×180s 叠加。
- `max_attempts` 默认 2；退避 5s → 30s；失败后不自动无限重试，防止模型关机时刷屏。
- 单飞下重试会重新排队并重新占用执行位；可重试失败**立即释放执行位**，不会「占着位置等退避」。
- 熔断：同一类型连续 3 次可重试失败（`timeout/unreachable/invalid_json/empty_result`）后，暂停该类型领取 120s，任务保持 pending，前端提示「模型异常，已暂停该类型 2 分钟」；避免唯一执行位被注定失败的重试反复消耗。
- 模型未配置不是失败：任务落 `skipped`，前端显示「模型未配置」，配置好后可手动重试。
- 批量任务部分失败不影响整体：父任务记录 `{total, succeeded, failed, skipped}`，前端显示「已完成，N 条失败」，失败子任务可单条重试。

**降级策略（需要拍板，见 D3）**：

- 词根 `provider=auto`：worker 内先跑内置词根词典，命中即 `succeeded`（`source=builtin`），不调模型。
- 例句 `provider=local`：V1 建议**批量任务不回退**免费词典（避免一次批量里混入不同来源且拖慢队列）；单句「换一个」保留现有回退行为，并在结果里记录 `source=api, degraded=true`，前端提示「本地模型不可用，已用免费词典生成」。

### 2.5 结果存放

| 场景 | 存放位置 | 说明 |
|---|---|---|
| 单词已存在 | `words.roots_data/roots/kin` 或 `words.example_*` | 现有页面（学生、教师）继续直接读这些列，零改动 |
| 结果快照 | `generation_tasks.result_json` | 用于幂等复用、未入库单词预览、问题追溯 |
| 批量父任务 | `result_json` 存计数 | 子任务成功不存完整结果，失败存 `error_code` |
| 预览未保存的词 | 仅 `result_json` | 前端填入表单，保存仍走现有 `POST/PUT /api/words` |

写入顺序：同一个数据库事务里先按 fencing 条件更新任务行，再写 `words` 投影；事务提交后结果才对前端可见，避免「任务成功但单词没数据」。

### 2.6 批量任务的父子结构

- 提交批量时**同步展开**子任务行（只插数据库，不调模型），单次上限 500 个词；插入耗时在毫秒级。
- 父任务 `progress_total = 子任务数`，worker 每完成一个子任务 `progress_done+1`。
- 子任务成功写 `words`；失败保留 `error_code`，可单条重试。
- `scope=missing` 时只展开缺失的词；`scope=all` 且 `force=false` 时，已有数据的词直接计入 `skipped_existing`，不建子任务。
- 父任务重复提交：父任务 `active_key` 含筛选指纹，重复点击返回同一个父任务。

---

## 3. 执行方式对比与推荐

### 3.1 四种方案对比

| 方案 | 单进程 | 多 worker | 进程重启 | 是否阻塞请求 | 可查询进度 | 部署成本 | 结论 |
|---|---|---|---|---|---|---|---|
| FastAPI `BackgroundTasks` | 响应后在本进程执行 | 每个请求只在其所在 worker 执行一次，不会重复，但无法协调并发 | 未执行的任务直接丢失，无法恢复 | 不阻塞响应，但会占用线程池；async 函数里用同步 urllib 会阻塞事件循环 | 需要额外建表才有状态 | 最低 | 只适合一次性、可丢的工作，不满足「不丢任务」 |
| 进程内自建线程池 + DB 队列 | 可用 | 各进程各有一个池，靠 DB 原子领取不会重复；单飞后实际并发由 `execution_slot` 限制为每类型 1 | 需要启动回收；执行中的任务靠租约恢复 | 不阻塞请求 | 是 | 低 | **V1 推荐**，单机零新增服务 |
| 独立 worker 进程 + DB 队列 | 可用 | 天然支持，多 worker 抢同一队列 | Web 重启不影响；worker 重启自动回收 | 与 Web 完全隔离 | 是 | 多一个 systemd unit / 计划任务 | **生产推荐** |
| 不引入 Redis，仅 DB 队列 | 可用 | 可用 | 可用 | 取决于执行位置 | 是 | 无额外中间件 | 与上面两种组合，是本方案的基础 |

补充说明：

- **FastAPI BackgroundTasks 不推荐**：它没有持久化、没有重试、没有状态查询，进程重启就丢；而本项目最需要的恰恰是「关掉页面/重启服务后任务还在」。
- **进程内线程池**的并发会随 worker 数线性增长；启用按类型单飞后，执行位由数据库唯一索引裁决，多 worker 不会重复执行，但本地线程池仍应只保留每类型 1 个线程，避免空转抢槽。
- **独立 worker** 的最大价值是把「长模型调用」与「API 请求」解耦：部署重启 Web 不会打断正在生成的词根，模型慢也不会拖慢任何页面。
- **为什么不引入 Redis/Celery**：本项目是单机、百人以内、管理员单人触发生成；DB 队列的行锁领取已经足够，Redis 带来的延迟与优先级收益不成立，反而增加部署与运维面。

### 3.2 推荐形态

- **目标形态**：Web 进程只负责入队与查询；独立 worker 进程执行模型调用。
- **V1 落地**：同一套领取/回收代码，两种运行方式：
  - `VOCAB_GENERATION_EXECUTOR=inline`（默认）：Web 启动时拉起进程内执行器，单机部署零新增服务；
  - `VOCAB_GENERATION_EXECUTOR=external`：Web 不执行，只由 `python -m app.worker` 执行；
  - `off`：只入队，用于调试或人工观察。
- **并发上限**：V1 默认「每种内容类型 1 个执行位」，`roots` 与 `examples` 可并行；参数保留但默认锁死为 1，放开需显式开关（见 3.3）。

### 3.3 按类型全局单飞（新增约束）

产品约束：**同一种内容类型在同一时刻只能有一个任务在执行**（全库范围最多一个 `roots`、最多一个 `examples`），两类之间可并行。

#### 3.3.1 机制选型

| 机制 | 跨进程 / 多机 | 重启后 | 复杂度 | 结论 |
|---|---|---|---|---|
| 进程内 `Semaphore` | 否 | 失效 | 低 | 只能做本进程削峰，不能作为保证 |
| MySQL `GET_LOCK` 咨询锁 | 是 | 连接断开自动释放，但连接池复用下持有关系不可靠 | 中 | 不采用 |
| 独立类型锁行（`generation_type_locks`） | 是 | 需租约 | 中 | 备选；将来要在执行位上挂更多调度状态时可用 |
| 任务表 `execution_slot` + 唯一索引 | 是 | 回收时清空 | 低 | **推荐**，保证落在数据库层 |
| 唯一索引 + 进程内信号量 | 是 | 是 | 低 | 推荐组合：信号量只做本地快速过滤，唯一索引做最终裁决 |

选择任务表字段而不是锁表的原因：执行位本身就是任务状态的一部分，少一张表、少一次同步；唯一索引天然原子，单进程、多 worker、多机共库都成立。

#### 3.3.2 字段与约束

- `generation_tasks.execution_slot`：`String(24) NULL`，**唯一索引**。
- 取值 `"{task_type}#{n}"`，`n` 从 1 开始；V1 实际只有 `roots#1`、`examples#1`。
- `pending` 任务 slot 为 `NULL`；`running` 必须持有 slot；进入终态、回收、取消时置 `NULL`。
- MySQL 与 SQLite 的唯一索引都允许多个 `NULL`，因此「排队任务不占执行位」成立。

这样「每种类型最多 1 个执行中任务」由数据库唯一索引硬保证，不依赖任何进程内变量。

#### 3.3.3 领取与释放

领取一个候选任务时：

```
1. 查该类型当前已占用的 slot 集合 S；
2. 取 1..N 中第一个不在 S 的 n（V1 的 N=1）；
3. UPDATE ... SET status='running', execution_slot='type#n', worker_id=:w,
       lease_until=:lease, attempts=attempts+1
   WHERE id=:candidate AND status='pending'；
4. 若唯一键冲突，说明该槽被其他 worker 抢走：回到 1 重新判断，或改领另一类型；
5. 所有槽都占用则该类型本轮不领取，worker 去处理另一类型或等待下一轮。
```

- MySQL 候选查询用 `FOR UPDATE SKIP LOCKED`；SQLite 用 `BEGIN IMMEDIATE`。
- 唯一冲突会抛 `IntegrityError`：必须回滚本次 UPDATE 后重新判断槽位，不能把整个领取事务判失败。
- 释放与状态更新在同一事务：`execution_slot=NULL` 必须和 `succeeded/failed/cancelled/pending` 同时写入。
- 回收语句先清 slot 再改状态，避免「状态已回 pending 但 slot 没释放」导致类型永久堵死。
- 租约已过期但尚未回收的 slot 仍占用唯一索引；领取方需等回收线程清空，最坏多等一个回收周期（30s），随后自动恢复。
- `provider` 不改变执行位归属：`examples` 无论是 `local` 还是 `api` 都占同一个 `examples#1`，避免两类例句同时打外部服务。

#### 3.3.4 各部署形态下的成立方式

| 形态 | 成立方式 |
|---|---|
| 单进程 inline | 每类型一个执行线程 + 本地信号量快速过滤；唯一索引兜底 |
| 独立 worker 单进程 | 每类型一个执行线程（总线程数 = 类型数 × N）；slot 保证 |
| 多 worker 进程 | 多进程抢同一类型时，唯一索引只放行一个；其余去抢另一类型或下一轮再试 |
| 多机共库 | 同上；建议只在一台机器跑 worker，避免模型服务被打爆 |
| SQLite | 唯一索引同样有效；但建议 inline 或单 worker，避免 Web 与 worker 同时写库 |

#### 3.3.5 「执行中」的口径与排队行为

- **执行中** = `status='running'` 且持有有效 `execution_slot`（slot 非空且租约未过期）；`pending` 一律算排队，不占执行位。
- 同类型已有任务在跑时，新请求**排队**，返回 `queue_position`；不合并到现有批量（批量筛选语义不同），也不直接拒绝。
- `queue_position` = 同类型 pending 中排序在本任务之前的数量 + 1；正在执行的任务位置为 0。
- 同一个词（同 `cache_key`）已有 pending/running 任务时，直接返回该任务；即使它是某个批量的子任务，也返回该子任务 id 与 `parent_id`，前端可直接跟踪。
- 前端「生成中」拆成两个子文案：`排队中（前方 N 个）` 与 `正在生成…`；两者仍归入四态中的「生成中」。

#### 3.3.6 对耗时、轮询与参数的影响

按模型 10s/词 与 20s/词 估算：

| 场景 | 原总并发 2 | 每类型 1 |
|---|---|---|
| 40 词批量（10s/词） | 约 3.3 分钟 | 约 6.7 分钟 |
| 40 词批量（20s/词） | 约 6.7 分钟 | 约 13.3 分钟 |
| 两个 40 词批量先后提交（10s/词） | 约 3.3–6.7 分钟 | 第二个约 13.3 分钟完成 |
| 批量为例句、中途插入一个词根请求 | 可能并行 | 词根可立即执行；若同为例句则等当前词结束 |

调整项：

- 任务超时不变：`roots` 60s、`examples` 45s；租约改为绝对上限 `started_at + 超时 + 60s`。
- 回收间隔从 60s 降到 30s，坏任务最多多占约 30s。
- 轮询阈值：提交后立即显示「排队中」，超过 10s 补充预计等待；运行超过 60s 显示「仍在生成，可离开页面」；单任务最多跟踪 5 分钟，批量最多 30 分钟，之后停止轮询并提示手动刷新。
- 排队等待上限 ≈ 前方同类型 pending 数 × 单任务超时（含一次重试时约 ×2），前端只展示估算，不做硬承诺。
- 熔断参数：连续 3 次可重试失败后该类型暂停领取 120s，避免唯一执行位被坏模型持续消耗。熔断状态写入 `app_settings`（如 `generation.circuit.roots`，值含连续失败计数与截止时间），领取前检查，跨进程一致且重启不丢。

#### 3.3.7 队列顺序与公平性

排序键：`priority DESC, next_run_at ASC, id ASC`。

- 单任务（`parent_id IS NULL`）`priority=100`，批量子任务 `priority=50`：单个词请求优先于批量，交互式操作不会被大批量长期压住。
- 同一父任务内按 `seq` 顺序；跨父任务做轮转：worker 记住上一个执行的 `parent_id`，若还有其他父任务有待执行子任务，优先换一个父任务，避免一个大批量独占执行位。
- 每个管理员同时最多 2 个未完成批量（提交时校验），防止一个人刷满队列。
- 老化兜底：若最老的批量子任务已等待超过 10 分钟，下一次领取优先它，即使还有单任务在排队；保证单任务持续涌入时批量也不会无限等待。
- `next_run_at` 保留原始入队时间，同优先级下先到先得，不做额外加权。
- 结论：单任务不会被批量饿死；多个批量之间轮转；单个大批量仍会长时间占位，这是单飞的固有代价，用「队列位置 + 取消」缓解。

#### 3.3.8 取消、失败、重试与回收

- `pending` 取消：直接 `cancelled`，本来就不占 slot。
- `running` 取消：写 `cancel_requested=1`，UI 显示「正在取消」；模型调用返回后丢弃结果、置 `cancelled`、释放 slot。不做线程强杀。
- 失败：可重试失败立即释放 slot 并进入退避，不会占着执行位等下一次。
- 租约过期：回收线程清 slot 并重置状态；旧 worker 完成时因 `worker_id/status` fencing 失败而丢弃结果。
- 坏任务占位时间有界：绝对租约上限 + 30s 回收 + 连续失败熔断，最坏约为「任务超时 + 60s + 回收间隔」。
- 极端情况下（线程卡在 HTTP 调用中）：以「持有有效租约」作为执行中的定义；租约被回收后旧执行视为放弃，结果不可写回。同一进程内回收器知道本地线程仍活着时不会强抢，跨进程只按租约处理。

#### 3.3.9 与幂等的关系

- 幂等键不变，单飞只决定「何时执行」，不决定「是否复用」。
- 同词重复提交返回同一任务；不同类型互不影响（slot 按类型区分）。
- `force` 允许新建任务，但仍受同类型单飞约束：连点只保留一个活跃任务，其余排队或复用。

#### 3.3.10 参数与放开方式

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `GENERATION_TYPE_CONCURRENCY_ROOTS` | 1 | 词根执行位数 |
| `GENERATION_TYPE_CONCURRENCY_EXAMPLES` | 1 | 例句执行位数 |
| `GENERATION_ALLOW_MULTI` | 0 | 为 0 时强制夹到 1；设为 1 才允许调大 |
| `GENERATION_CIRCUIT_FAILURES` | 3 | 连续失败触发熔断的阈值 |
| `GENERATION_CIRCUIT_COOLDOWN` | 120 | 熔断暂停秒数 |
| `GENERATION_RECLAIM_INTERVAL` | 30 | 回收扫描间隔秒数 |

V1 把 `ALLOW_MULTI` 默认设为 0，保证产品约束不被环境变量误改；将来要放开时改这一个开关并调整两个并发参数即可，无需改表结构。

---

## 4. 服务重启与多 worker 的可靠性

### 4.1 原子领取

MySQL 8（利用 `SKIP LOCKED`，多 worker 不互相等待）：

```sql
-- 同一事务内
SELECT id FROM generation_tasks
WHERE status = 'pending'
  AND task_type = :type
  AND next_run_at <= :now
ORDER BY priority DESC, next_run_at, id
LIMIT 1
FOR UPDATE SKIP LOCKED;

UPDATE generation_tasks
SET status = 'running',
    execution_slot = :slot,
    worker_id = :worker,
    lease_until = :lease,
    attempts = attempts + 1,
    started_at = CASE WHEN started_at = '' THEN :now ELSE started_at END,
    updated_at = :now
WHERE id = :id AND status = 'pending';
```

SQLite 回退（单写者）：

```sql
-- BEGIN IMMEDIATE，保证拿写锁
SELECT id FROM generation_tasks
WHERE status = 'pending' AND task_type = :type AND next_run_at <= :now
ORDER BY priority DESC, next_run_at, id LIMIT 1;

UPDATE generation_tasks SET status='running', execution_slot=:slot, worker_id=:worker, ...
WHERE id = :id AND status = 'pending';
-- 检查 rowcount == 1，否则放弃本轮；唯一键冲突表示该类型执行位已被占用
```

要点：领取必须带 `status='pending'` 条件并检查受影响行数；不能先查后改而不加条件。

### 4.2 租约与心跳

- `lease_until = started_at + 任务超时 + 60s`，是一个绝对上限；心跳只刷新到该上限以内，不会无限延长占位。
- 每个运行中的任务由一个守护线程每 20s 续租：

```sql
UPDATE generation_tasks SET lease_until = :new_lease, updated_at = :now
WHERE id = :id AND worker_id = :worker AND status = 'running';
```

- 续租失败（rowcount=0）说明任务已被回收或转交，当前执行结果必须丢弃。

### 4.3 完成写回与 fencing

```sql
UPDATE generation_tasks
SET status = 'succeeded', result_json = :result, finished_at = :now,
    error_code = '', error_message = '', lease_until = '', execution_slot = NULL,
    updated_at = :now
WHERE id = :id AND worker_id = :worker AND status = 'running';
```

- 失败、跳过、取消路径同样在更新状态时把 `execution_slot` 置 `NULL`，否则该类型会被永久占位。
- 受影响行数为 0 表示租约已丢失（被回收/被他人接管），此时**不写 `words`**，直接丢弃结果并记日志。
- 写任务行与写 `words` 投影放在同一事务；先写任务行（fencing 通过）再写投影。

### 4.4 启动与周期回收

worker 启动时、以及运行期间每 30s（`GENERATION_RECLAIM_INTERVAL`）执行：

```sql
-- 先处理超过重试上限的僵尸任务
UPDATE generation_tasks
SET status='failed', error_code='lease_expired', error_message='执行中断',
    finished_at=:now, worker_id='', lease_until='', execution_slot=NULL, updated_at=:now
WHERE status='running' AND lease_until < :now AND attempts >= max_attempts;

-- 其余过期租约重新排队
UPDATE generation_tasks
SET status='pending', worker_id='', lease_until='', execution_slot=NULL,
    next_run_at=:now, updated_at=:now
WHERE status='running' AND (lease_until = '' OR lease_until < :now);
```

- 回收语句幂等，多个 worker 同时执行也安全。
- 进程被 kill -9、机器断电、部署重启都覆盖在内；最坏情况是任务在租约到期后重新执行一次。
- Web 侧 inline 执行器启动时执行同一套回收，保证「之前由 Web 执行、重启后没人认领」的任务能恢复。

### 4.5 如何避免重复执行

| 风险 | 机制 |
|---|---|
| 同一请求重复点击 | `active_key` 唯一索引；第二个提交直接返回已有任务 |
| 同一类型并发执行 | `execution_slot` 唯一索引；抢不到槽的 worker 改领另一类型或等待 |
| 多个 worker 同时抢同一任务 | 领取语句带 `status='pending'` 条件，只有一个 UPDATE 成功 |
| 执行中被回收后原 worker 又完成 | 完成写回带 `worker_id` fencing，旧 worker 写不进去 |
| 结果重复写入 `words` | 同词覆盖写本身幂等；fencing 保证只有当前持有者能写 |
| 批量重复展开 | 父任务 `active_key` 去重；子任务 `cache_key` 去重 |
| `force` 并发重生成 | `force` 允许新任务，但同一时刻仍只有一个 `active_key` 活跃，后提交返回进行中的任务 |

### 4.6 部署形态差异

| 形态 | 支持情况 | 说明 |
|---|---|---|
| 单进程 uvicorn + inline | 支持（V1 默认） | 当前部署形态，无需改脚本 |
| 多 worker uvicorn + inline | 可行 | 每个 worker 一个执行器，执行位由 DB 唯一索引裁决，不会重复执行；但会有空转抢槽线程，建议 `external` |
| 独立 worker + 多 worker Web | 推荐 | Web 重启不影响任务；worker 可单独重启/扩容 |
| SQLite | 仅建议 inline 或单个 worker | Web 与 worker 同时写 SQLite 会 `database is locked`；外部 worker 仅用于 MySQL |
| 多机共用一个 MySQL | 支持 | 建议只在一台机器跑 worker，避免模型服务被多机并发打爆 |

---

## 5. 前端获取结果

### 5.1 轮询 / SSE / WebSocket 取舍

| 维度 | 轮询 | SSE | WebSocket |
|---|---|---|---|
| 实现成本 | 低，复用 axios | 中，需长连接与重连 | 高，需协议与心跳 |
| 代理/部署兼容 | 最好 | 需关闭代理缓冲 | 需升级协商与额外配置 |
| 多 worker | 天然支持（查 DB） | 事件只在当前进程内，跨 worker 需 DB 轮询或 Redis | 同 SSE 且更复杂 |
| 刷新/断线恢复 | 天然恢复 | 需重连 + 补查 | 需重连 + 补查 |
| 实时性 | 1–5s | 近实时 | 近实时 |
| 本项目必要性 | 足够 | 可选增强 | 不需要 |

**推荐轮询**。理由：生成耗时是秒到分钟级，1–3s 的延迟没有体验差异；轮询没有长连接数、代理、跨 worker 事件总线的问题，页面刷新后天然可恢复。

### 5.2 轮询策略

- 提交成功后本地立即置为 `pending`，界面马上显示「生成中」，不等待第一次响应。
- 间隔：1.5s × 10 次 → 3s × 10 次 → 5s，进入终态立即停止。
- 跟踪上限：单任务 5 分钟、批量 30 分钟；到点停止轮询并提示「后台仍在生成，稍后刷新查看」。
- 排队超过 10s 补充「预计等待」；运行超过 60s 显示「仍在生成，可离开页面」，不按失败处理。
- `document.hidden` 时暂停；`visibilitychange` 恢复时立即查一次。
- 批量页优先轮询 `parent_id` 的进度；不到 200 个 id 时也可用批量查询一次拿全。
- 批量查询：`ids` 一次不超过 200；批量任务用 `parent_id` 拉取进度；单任务用 `GET /tasks/{id}`。
- 组件卸载用 `AbortController` 取消在途请求；同一个任务 id 在 composable 内只保留一个 poller，多个组件订阅同一份状态。

### 5.3 四种页面状态

| 状态 | 判定依据 | 呈现 | 用户可做什么 |
|---|---|---|---|
| 生成中（排队） | `pending` | 小型 spinner + 「排队中（前方 N 个）」；同类型正在执行另一个任务 | 可继续操作；批量可取消排队（V1 提供取消） |
| 生成中（执行） | `running` | spinner + 「词根生成中…」「例句生成中…」；批量显示进度条 `已处理 X / N` | 可继续搜索、翻页、编辑其他词；可关闭弹窗，任务继续；可离开页面再回来 |
| 已完成 | `succeeded` 且结果有效 | 直接渲染词根卡片 / 例句；批量显示「完成 X 条，失败 Y 条」 | 「重新生成」「换一个」 |
| 失败可重试 | `failed`，且错误码可重试；或 `succeeded` 但 `empty_result` | 灰色/红色提示 + 「重试」按钮；hover 显示中文原因 | 单条重试；批量可只重试失败项（V2） |
| 模型未配置 | 任务 `skipped` + `model_unconfigured`，或探活 `available=false` | 灰色提示「未配置本地模型」+「去设置」链接；生成按钮禁用 | 管理员去 `/admin/settings` 配置；配好后重试 |

前两行同属四态中的「生成中」：后端只区分 `pending/running`，前端不再造新状态，只切换文案与是否显示队列位置。

边界处理：

- 「已配置但连不上」归入「失败可重试」，不显示成「未配置」，避免误导。
- 单词页/词根卡片在**没有数据且没有任务**时，保持现有「暂无词根数据」空态（[WordRootsCard.vue](file:///e:/Projects/vocab-hub/frontend/src/components/WordRootsCard.vue#L37-L42)），不主动创建任务。
- 生成失败不弹模态框、不阻塞页面其他卡片；错误只出现在对应条目上。

### 5.4 生成期间用户能做什么

- 页面不锁定、不加全屏遮罩；可以继续搜索、翻页、编辑其他单词。
- 管理员批量补全对话框可以关闭；任务在服务端继续，重新打开按 `cache_key` 查到进行中的任务。
- 看到「排队中（前方 N 个）」时用户可以继续做别的事，也可以取消排队（V1 提供取消按钮）。
- 可以切到其他页面；返回时 `useGenerationTasks` 恢复跟踪并立即查询一次。
- 学生端与教师端完全不感知任务：练习、错题本、每日计划只读 `words` 表。

### 5.5 状态呈现层级

| 层级 | 位置 | 内容 |
|---|---|---|
| 条目级 | 单词行、词根卡片 | 四态 badge、重试按钮 |
| 弹窗级 | 新增/编辑词弹窗的「生成拆解」 | 按钮态 + 预览区四态 |
| 页面级 | 批量补词根/补例句对话框 | 进度条、计数、停止/取消 |
| 全局（V2） | 管理导航「任务」入口 | 运行中任务数、最近失败 |

---

## 6. 幂等与缓存

### 6.1 幂等键构成

```
cache_key = "{task_type}|{prompt_version}|{provider}|{subject}"
```

| 任务 | subject 取值 | 示例 |
|---|---|---|
| 单词已入库 | `word:{word_id}` | `roots|roots-v1|auto|word:123` |
| 未入库预览 | `text:{norm(word)}` | `roots|roots-v1|local|text:abandon` |
| 批量父任务 | `batch:{type}|{prompt_version}|{provider}|{scope}|{filter_hash}` | 同筛选条件重复提交复用 |

- `norm(word)` 复用现有合并键规则（小写、去空格/连字符），与 `word_merge.norm_key` 一致。
- `provider` 参与键：`local` 与 `api` 的例句结果不同，不能混用缓存。
- 模型名**不**参与键：换模型后旧结果仍可用，需要新结果时由管理员 `force`。

### 6.2 命中规则

| 顺序 | 条件 | 行为 |
|---|---|---|
| 1 | 存在同 `cache_key` 的 `pending/running` 任务 | 直接返回该任务，`reused=true` |
| 2 | `force=false` 且 `words` 已有有效内容（`roots_data.parts` 非空 / `example_en` 非空） | 不建任务，直接返回 `{reused:true, status:"succeeded", result:...}` |
| 3 | `force=false` 且存在同 `prompt_version` 的 `succeeded` 任务 | 返回该任务的 `result_json` |
| 4 | 其他 | 新建 `pending` 任务 |
| 5 | `force=true` | 跳过 2/3；若已有活跃任务仍返回活跃任务，避免同词并发两次 |

复用返回不创建数据库行，任务 id 为 `null`；前端把它当作「瞬间完成」处理。同一个词如果已经作为某个批量的子任务在排队或执行，也直接返回该子任务（含 `parent_id`），不会因为走了单任务入口就多排一份。

### 6.3 结果存放与历史数据

- `words` 列是页面读取的唯一事实源，学生/教师/quiz/错题本无需改动。
- 任务表保留结果快照，作为缓存与追溯；批量父任务只存计数，避免表膨胀。
- 已有词根/例句数据不迁移、不回填；批量默认 `scope=missing`，只处理缺失项。
- `prompt_version` 常量放在 `roots.py` / `examples.py`；修改提示词或校验规则必须 bump，旧缓存自动失效。
- 词根的内置词典结果也记任务（`source=builtin`），但耗时为毫秒级。

### 6.4 `force` 与重复生成

- 「生成拆解」「换一个例句」= `force=true`。
- `force` 会新建任务；成功后写回 `words`，旧任务保留为历史。
- 同一时刻仍受 `active_key` 限制：连点 5 次只会有 1 个活跃任务，其余请求复用。
- 同样受按类型单飞限制：`force` 任务也要排队，不会与当前执行中的同类型任务并行。
- 写回采用「最新完成者生效」；如果两个 `force` 任务先后完成，后完成的覆盖先完成的，符合用户直觉。

### 6.5 过期清理

- 终态任务保留 90 天；`succeeded` 建议保留 180 天作为缓存。
- 新增 `backend/scripts/cleanup_generation_tasks.py`，默认只统计不删除；`--delete --days N` 才执行，风格对齐 `cleanup_audit_logs.py`。
- 删除任务不影响 `words` 中的已生成内容。

---

## 7. 接口设计

### 7.1 通用约定

- 前缀 `/api/generation`，全部 `require_admin`；教师、学生、游客不可见。
- 模型失败不返回 5xx：任务落 `failed`/`skipped`，HTTP 仍为 200，前端按 `status` 渲染。
- 时间均为 `Asia/Shanghai` 字符串。
- V1 不做提交限流；V2 增加每管理员每分钟批量提交上限。

### 7.2 提交单个/少量任务

`POST /api/generation/tasks`

```json
{
  "type": "roots",
  "targets": [{ "word_id": 123 }, { "word": "abandon" }],
  "provider": "auto",
  "force": false
}
```

返回：

```json
{
  "tasks": [
    {
      "id": 901,
      "type": "roots",
      "status": "pending",
      "reused": false,
      "queue_position": 2,
      "type_busy": true,
      "progress": null,
      "result": null
    },
    {
      "reused": true,
      "status": "succeeded",
      "task_id": null,
      "result": { "parts": [], "explanation": "", "kin": [], "source": "builtin" }
    }
  ]
}
```

- `targets` 上限 50；`word_id` 必须存在，`word` 长度 ≤ 80。
- `provider` 取值按类型校验：`roots` 支持 `auto/builtin/local`，`examples` 支持 `local/api`。
- 一个目标命中缓存时返回 `reused=true`，不产生数据库行。
- 同类型已有任务执行时，新任务返回 `status="pending"`、`type_busy=true` 与 `queue_position`；不阻塞请求，也不直接报错。

### 7.3 提交批量任务

`POST /api/generation/batches`

```json
{
  "type": "examples",
  "scope": "missing",
  "ids": [],
  "search": "",
  "sources": [],
  "letter": "",
  "limit": 200,
  "provider": "local",
  "force": false
}
```

返回：

```json
{
  "task": {
    "id": 1201,
    "type": "examples",
    "status": "pending",
    "queue_position": 1,
    "type_busy": true,
    "progress": { "total": 200, "done": 0 },
    "result": null
  }
}
```

- `scope`：`missing / all / ids / filters`；`ids` 与 `filters` 互斥。
- `limit` 上限 500；没有需要处理的词时返回 `status="skipped"` 与 `result.no_work=true`。
- 展开子任务只插数据库，不调模型；响应时间与词数线性但量级在毫秒。

### 7.4 查询单个任务

`GET /api/generation/tasks/{id}`

```json
{
  "id": 901,
  "type": "roots",
  "status": "failed",
  "reused": false,
  "attempts": 2,
  "error_code": "timeout",
  "error_message": "生成超时，可重试",
  "progress": null,
  "result": null,
  "created_at": "2026-11-21 20:30:00",
  "finished_at": "2026-11-21 20:32:10"
}
```

`succeeded` 时 `result` 为结果对象；批量父任务 `result` 为 `{total, succeeded, failed, skipped_existing}`。

### 7.5 批量查询

- `GET /api/generation/tasks?ids=901,902,903`：一次最多 200 个。
- `GET /api/generation/tasks?parent_id=1201&status=failed&page=1&page_size=200`。
- `GET /api/generation/status`：返回每种类型的执行中任务、pending 数量与熔断截止时间，供批量对话框展示「排队中 / 已暂停」。
- 返回 `{items: [...], summary: {pending, running, succeeded, failed, skipped}}`。
- 轮询只关心 `status/result/error_code/queue_position`，响应字段保持精简。

### 7.6 重试与取消

- `POST /api/generation/tasks/{id}/retry`：`failed/skipped/cancelled` → `pending`，`attempts=0`、`next_run_at=now`；`succeeded` 需带 `force=true` 才允许。
- `POST /api/generation/batches/{id}/cancel`：未开始的子任务直接置 `cancelled`；正在执行的子任务写 `cancel_requested=1`，UI 显示「正在取消」，模型调用返回后丢弃结果并置 `cancelled`，随后释放执行位。
- `POST /api/generation/batches/{id}/retry-failed`：V2，批量重试失败子任务。

### 7.7 与现有接口的对接

| 现有接口 | 处理方式 |
|---|---|
| `POST /api/words/roots/parse` | 前端改用任务接口；旧接口保留一个版本，仅 `provider=builtin` 走同步快路径，标记 deprecated |
| `POST /api/words/fill-roots` | 前端改用批量任务；旧接口保留，供脚本/回滚使用 |
| `POST /api/words/fill-examples` | 同上 |
| `POST /api/words/{id}/regenerate-example` | 前端改用单任务；旧接口保留 `provider=api` 的同步兜底 |
| `POST /api/words/lookup` | **增量字段**：返回同步字段（ipa/pos/cn）+ `tasks` 数组；`provider=local` 时不再同步等模型 |
| `GET /api/student/daily-plan` | 本轮不动；V3 再评估迁移 |
| `GET /api/words/local-model` | 保留，作为前端「模型未配置/不可达」的判定来源 |

`lookup` 增量返回示例：

```json
{
  "ipa": "/əˈbændən/",
  "pos": ["v."],
  "cn": "放弃；抛弃",
  "roots": "",
  "kin": "",
  "example_en": "",
  "example_zh": "",
  "example_hw": "abandon",
  "tasks": [
    { "field": "examples", "task_id": 901, "status": "pending" },
    { "field": "roots", "task_id": 902, "status": "pending" }
  ]
}
```

前端先填同步字段，模型字段到位后按 `task_id` 合并；用户在这期间可以继续编辑其他字段。

### 7.8 错误码与前端文案

| error_code | HTTP | 前端文案 | 是否可重试 |
|---|---|---|---|
| `model_unconfigured` | 200 | 未配置本地模型，去设置 | 配置后重试 |
| `model_unavailable` | 200 | 本地模型不可达，稍后重试 | 是 |
| `timeout` | 200 | 生成超时，可重试 | 是 |
| `unreachable` | 200 | 本地模型不可达，可重试 | 是 |
| `http_error` | 200 | 模型服务报错，可重试 | 视状态码 |
| `invalid_json` | 200 | 模型返回格式异常，可重试 | 是 |
| `empty_result` | 200 | 未生成有效内容，可重试或手动填写 | 是 |
| `invalid_payload` | 400 | 参数不合法 | 否 |
| `forbidden` | 403 | 无权限 | 否 |

---

## 8. 改动范围（按文件）

### 8.1 后端

| 文件 | 改动 | 说明 |
|---|---|---|
| [models.py](file:///e:/Projects/vocab-hub/backend/app/models.py) | 新增 `GenerationTask` | 不动现有表 |
| [database.py](file:///e:/Projects/vocab-hub/backend/app/database.py) | 新增 `_migrate_generation_tasks` 并在 `init_db()` 调用 | 只建新表/索引，幂等；已有库可重复执行 |
| [config.py](file:///e:/Projects/vocab-hub/backend/app/config.py) | 新增执行器、每类型并发、`ALLOW_MULTI`、超时、熔断、回收间隔、批量上限、保留天数 | 环境变量可覆盖；V1 默认把每类型并发夹到 1 |
| `app/services/generation_queue.py` | 新增 | 入队、领取、心跳、完成、失败、回收、取消、序列化 |
| `app/services/generation_handlers.py` | 新增 | `roots` / `examples` handler，复用现有生成函数与校验 |
| `app/worker.py` | 新增 | 独立 worker 入口；`--concurrency`、`--types`、`--once`；SIGTERM 优雅退出 |
| `app/routers/generation.py` | 新增 | 提交、批量提交、查询、批量查询、重试、取消 |
| [main.py](file:///e:/Projects/vocab-hub/backend/app/main.py) | 注册路由；lifespan 启动/停止 inline 执行器 | 不阻塞启动；执行器异常不影响服务 |
| [words.py](file:///e:/Projects/vocab-hub/backend/app/routers/words.py) | `lookup` 增加 `tasks`；抽取结果落库 helper；旧接口标注 deprecated | 保持现有同步接口可用 |
| [roots.py](file:///e:/Projects/vocab-hub/backend/app/services/roots.py) | 增加 `PROMPT_VERSION`、结果校验 helper | 生成逻辑不变 |
| [examples.py](file:///e:/Projects/vocab-hub/backend/app/services/examples.py) | 增加 `PROMPT_VERSION`；提供单次尝试入口 | 异步侧不再内部重试两次 |
| [llm_settings.py](file:///e:/Projects/vocab-hub/backend/app/services/llm_settings.py) | 增加 `is_configured()`（不发网络请求） | 仅判断地址/模型是否为空 |
| `scripts/cleanup_generation_tasks.py` | 新增 | 默认 dry-run，`--delete --days N` 才删除 |
| `scripts/init_db.py` | 不改 | 已经调用 `init_db()`，自动带上新表 |

### 8.2 前端

| 文件 | 改动 | 说明 |
|---|---|---|
| [api/index.js](file:///e:/Projects/vocab-hub/frontend/src/api/index.js) | 新增 generation 接口 | 提交/查询/批量查询/重试/取消 |
| `src/composables/generationTasks.js` | 新增 | 提交、轮询、退避、页面隐藏暂停、按 id 共享；区分排队中/执行中 |
| `src/components/GenerationStatus.vue` | 新增 | 四态 badge、队列位置、进度、重试按钮、文案映射 |
| [WordRootsCard.vue](file:///e:/Projects/vocab-hub/frontend/src/components/WordRootsCard.vue) | 增加 `status/error` 入参与 `generate/retry` 事件 | 学生端不传这些参数时行为不变 |
| [Admin.vue](file:///e:/Projects/vocab-hub/frontend/src/views/Admin.vue) | 生成拆解、批量补词根、批量补例句改用任务 | 去掉客户端 while 循环 |
| [WordSearch.vue](file:///e:/Projects/vocab-hub/frontend/src/views/WordSearch.vue) | 「补例句/换一个」改用任务；缺词根时可生成 | 仅 `isAdmin` 可见 |
| [Settings.vue](file:///e:/Projects/vocab-hub/frontend/src/views/Settings.vue) | 「模型未配置」引导链接 | 配置页已有检测能力 |
| [Quiz.vue](file:///e:/Projects/vocab-hub/frontend/src/views/Quiz.vue) / [Marks.vue](file:///e:/Projects/vocab-hub/frontend/src/views/Marks.vue) | 不改 | 只读 `words`，避免学生触发模型 |
| [router/index.js](file:///e:/Projects/vocab-hub/frontend/src/router/index.js) | 不改（V1） | 任务中心页属于 V2 |

### 8.3 部署与运维

| 文件 | 改动 | 阶段 |
|---|---|---|
| [deploy.sh](file:///e:/Projects/vocab-hub/deploy.sh) | 新增 `vocab-hub-worker.service`，`ExecStart=python -m app.worker` | V2 |
| [deploy.ps1](file:///e:/Projects/vocab-hub/deploy.ps1) | 新增第二个计划任务运行 worker | V2 |
| `README.md` | 补充 `VOCAB_GENERATION_*` 环境变量 | V2 |

---

## 9. 风险与边界

| 风险 | 说明 | 缓解 |
|---|---|---|
| 并发打爆模型 | LM Studio 单模型通常串行，过多并发只会排队并放大超时 | 每类型 1 个执行位，两类最多并行 2；心跳避免租约误回收 |
| 单飞队头阻塞 | 一个慢任务会让同类型后续任务全部等待 | 任务超时 + 绝对租约上限 + 30s 回收；单任务优先于批量；UI 显示排队位置 |
| 大批量独占执行位 | 200 词批量在 10s/词下约 33 分钟 | 批量上限 500（建议默认 200）；跨父任务轮转；每管理员最多 2 个未完成批量；可取消 |
| 执行位泄漏 | 崩溃/异常导致 slot 未释放，该类型永久停摆 | 回收线程清 slot；唯一索引 + 租约；启动回收；`GET /api/generation/status` 可观测 |
| 熔断误判 | 模型短暂抖动导致类型暂停 | 连续失败阈值 3、冷却 120s；任务保持 pending，不丢失 |
| 队列积压 | 一次批量 500 词，模型 10s/词 → 约 40 分钟 | 批量上限 500；进度可见；支持取消；失败不无限重试 |
| 数据库写入压力 | 每个词一次小事务，500 词约 500 次写入 | 单次事务很小；父任务进度每完成 10 个子任务更新一次（可选） |
| 多 worker 重复执行 | 无 DB 协调时必然重复 | 唯一 `active_key` + 条件领取 + fencing 写回 |
| 任务卡在 running | 进程被杀、机器重启 | 租约到期回收；超过重试上限落 `failed` |
| 轮询压力 | 多管理员同时开批量页 | 仅管理员使用；批量查询上限 200；页面隐藏暂停 |
| 模型关机时刷屏 | 每次任务都尝试并失败 | 退避 5s/30s、最多 2 次；连续失败可在配置页提示 |
| 结果来源混杂 | 本地失败自动回退免费词典 | 仅单句回退并标注 `degraded/source`；批量不回退（见 D3） |
| SQLite 并发写 | Web 与 worker 同时写会锁库 | SQLite 仅建议 inline；外部 worker 只用于 MySQL |
| 权限泄露 | 任务结果含模型原文与内网地址 | 全接口 `require_admin`；错误信息脱敏；学生端不可见 |
| 审计缺失 | 谁在什么时候批量生成 | 入队/重试/取消写 `audit_logs`，不记录模型原文 |
| 时区错乱 | 租约、退避时间比较 | 全部 `timeutil.now_str()`，固定 Asia/Shanghai |
| 清理误删 | 误删仍在用的缓存 | 脚本默认 dry-run；只删终态；保留成功任务 180 天 |

**明确不做**：不改动排课、审计查询页、学生练习链路；不引入 Redis/Celery；不做通用工作流引擎；不在本轮迁移每日复习计划。

---

## 10. 分期建议

### V1：最小可用（推荐先做）

- `generation_tasks` 表 + 幂等迁移（含 `execution_slot`、`cancel_requested`）
- 队列服务（入队/领取/心跳/完成/失败/回收/释放执行位）+ 进程内执行器
- 按类型全局单飞：`execution_slot` 唯一索引 + 每类型 1 个执行线程
- `roots` / `examples` handler：内置词根优先、模型单次尝试、超时、重试、降级、连续失败熔断
- 接口：单任务提交、批量提交、单查、批量查、类型状态、重试、取消
- 前端：轮询 composable + 四态组件；区分排队中/执行中、显示队列位置；接入 5 个管理员入口（词根预览、词根批量、例句批量、例句重生成、自动填充）
- 启动与周期回收、租约、fencing、slot 释放
- 队列公平性：单任务优先、跨父任务轮转、每管理员批量数上限
- 清理脚本

验收标准：

1. 模型故意延迟 60s 时，提交接口 200ms 内返回，页面可继续搜索/翻页。
2. 提交后刷新页面、重启 Web 进程，任务仍在；重启 worker 后自动续跑。
3. 同一个词连点 5 次只产生 1 个活跃任务。
4. 未配置模型时接口返回 `skipped`，前端显示「未配置本地模型」，无 500、无控制台报错。
5. 批量 200 词时进度可见，单条失败可重试。
6. 同时启动两个执行器，不出现同一任务结果重复写。
7. 同时提交两个 `roots` 批量与一个 `examples` 批量：任意时刻只有一个 `roots` running，`examples` 可并行 running。
8. 40 词批量（10s/词）总耗时约 6.7 分钟，排队位置与「仍在生成」提示符合预期。
9. 执行中 `kill -9` worker，30–90s 内执行位释放，任务自动续跑且结果不重复。
10. 同一类型连续失败 3 次触发熔断，冷却 120s 后自动恢复领取。

### V2：生产化

- 独立 worker 进程 + 部署脚本（systemd / 计划任务），Web 默认 `external`
- 批量重试失败项、取消运行中任务的交互完善
- 管理端「任务中心」页：运行中、最近失败、按类型筛选
- `GET /api/generation/stats`：队列深度、成功率、平均耗时
- 提交限流与审计完善
- （可选）SSE 推送

### V3：增强

- 每日复习计划迁移到同一任务框架（保留规则降级）
- 通用 `generation_results` 缓存表，支持跨词/跨版本查询
- 模型路由与优先级（交互式优先于批量）
- 提示词版本管理与批量按新版本重生成

---

## 11. 待确认选项

| 编号 | 议题 | 选项与优缺点 | 推荐 |
|---|---|---|---|
| D1 | V1 执行器默认值与并发策略 | A. `inline` + 每类型 1 个执行位：零部署改动，满足单飞；B. `external` + 每类型 1：更稳，但部署脚本要同步改；C. 沿用总并发 2、不区分类型：不满足新约束 | **A**；保留 `GENERATION_TYPE_CONCURRENCY_*` 与 `ALLOW_MULTI=0`，将来显式放开 |
| D2 | V1 是否包含独立 worker 部署 | A. 包含：一次到位，改动面大；B. 不包含：先验证任务模型 | **B** |
| D3 | 例句本地失败是否自动回退免费词典 | A. 自动回退：用户总能拿到例句，但来源混杂、批量变慢；B. 不回退，提供「改用免费词典」按钮：来源清晰 | **单句 A（标注来源）、批量 B** |
| D4 | 批量任务结构 | A. 父 + 子任务：可逐词重试、幂等；B. 单个循环任务：表更简单，但失败粒度粗 | **A** |
| D5 | 是否保留旧同步接口 | A. 保留一版：回滚安全，代码有双路径；B. 直接替换：干净，但脚本/旧前端会断 | **A**，标注 deprecated |
| D6 | 轮询总时长 | A. 单任务 5 分钟 / 批量 30 分钟；B. 统一 10 分钟；C. 不限 | **A** |
| D7 | 任务快照保留 | A. 成功 180 天 / 失败 90 天；B. 全部 90 天；C. 不清理 | **A** |
| D8 | 每日复习计划是否本轮迁移 | A. 迁移；B. 不动 | **B**，避免扩大范围 |
| D9 | 队列公平性 | A. 纯 FIFO：简单，大批量会长期占位；B. 单任务优先 + 跨父任务轮转 + 每管理员最多 2 个批量 | **B** |
| D10 | 类型级熔断 | A. 不熔断：坏模型会把唯一执行位耗在重试上；B. 连续 3 次失败暂停 120s | **B** |

确认以上选项后，再按 V1 范围实施。
