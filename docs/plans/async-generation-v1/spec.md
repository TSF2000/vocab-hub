# 异步生成 V1 实施规格（Spec）

- 日期：2026-11-22
- 上游设计：[2026-11-21-async-model-generation-design.md](../2026-11-21-async-model-generation-design.md)
- 状态：已实施并通过隔离验证；MySQL 迁移与 8000 重启待批准
- 范围：严格按设计文档 V1，不包含独立 worker 部署、每日计划迁移、批量自动回退免费词典
- 约束：幂等迁移、不删旧字段/历史数据、旧同步接口保留并标记 deprecated、前端四态且页面不锁、不提交推送

---

## 1. 已确认决策（D1–D10）

| 编号 | 决策 |
|---|---|
| D1 | V1 执行器 `inline`；每种内容类型 1 个执行位；`GENERATION_ALLOW_MULTI=0` 时强制夹到 1 |
| D2 | 不包含独立 worker 部署；保留 `external`/`off` 开关与 `app/worker.py` 入口，但不改部署脚本 |
| D3 | 例句：单任务本地失败自动回退免费词典并标注 `degraded`；批量子任务不回退 |
| D4 | 批量 = 父任务 + 逐词子任务 |
| D5 | 旧同步接口保留，FastAPI 路由标 `deprecated=True` |
| D6 | 轮询上限：单任务 5 分钟、批量 30 分钟 |
| D7 | 清理：成功任务保留 180 天、其余终态 90 天；脚本默认 dry-run |
| D8 | 每日计划不迁移 |
| D9 | 队列：单任务优先、跨父任务轮转、每管理员最多 2 个未完成批量、批量等待 10 分钟老化优先 |
| D10 | 类型级熔断：连续 3 次可重试失败暂停 120 秒 |

---

## 2. 数据模型

### 2.1 新表 `generation_tasks`

文件：`backend/app/models.py` 新增 `GenerationTask`，不改动任何现有模型。

列（全部按设计文档 2.2）：

`id, task_type, status, execution_slot, cancel_requested, parent_id, priority, subject_type, subject_id, subject_key, cache_key, active_key, provider, prompt_version, input_json, result_json, progress_total, progress_done, attempts, max_attempts, next_run_at, error_code, error_message, worker_id, lease_until, model_name, model_base_url, created_by, created_at, started_at, finished_at, updated_at`

约束与索引：

- `UniqueConstraint("active_key", name="uq_generation_active_key")`
- `UniqueConstraint("execution_slot", name="uq_generation_execution_slot")`
- `Index("ix_generation_tasks_type_status", "task_type", "status")`
- `Index("ix_generation_tasks_status_created", "status", "created_at")`
- `Index("ix_generation_tasks_parent", "parent_id")`
- `Index("ix_generation_tasks_cache", "cache_key")`
- `Index("ix_generation_tasks_lease", "status", "lease_until")`

字符串长度：`cache_key/active_key/subject_key` 为 `String(191)`；时间列 `String(32)`；`result_json/input_json` 为 `Text`。

### 2.2 幂等迁移

文件：`backend/app/database.py`

- `init_db()` 在 `Base.metadata.create_all()` 之后调用 `_migrate_generation_tasks(conn)`。
- 该函数只在表存在时补齐缺失列（`inspect(conn).get_columns("generation_tasks")`），并用 `CREATE UNIQUE INDEX`/`CREATE INDEX` 的 `IF NOT EXISTS` 等价判断补齐索引；失败不破坏启动（与现有 `_migrate_*` 风格一致）。
- SQLite 不支持 `ALTER TABLE ... ADD COLUMN` 的某些约束时按现有代码分支处理；本表中所有新列均可空/有默认值。

### 2.3 配置

文件：`backend/app/config.py`，新增：

```
GENERATION_EXECUTOR = inline | external | off        默认 inline
GENERATION_TYPE_CONCURRENCY_ROOTS = 1
GENERATION_TYPE_CONCURRENCY_EXAMPLES = 1
GENERATION_ALLOW_MULTI = 0                          0 时强制夹到 1
GENERATION_ROOTS_TIMEOUT = 60
GENERATION_EXAMPLES_TIMEOUT = 45
GENERATION_LEASE_GRACE = 60
GENERATION_HEARTBEAT = 20
GENERATION_RECLAIM_INTERVAL = 30
GENERATION_CIRCUIT_FAILURES = 3
GENERATION_CIRCUIT_COOLDOWN = 120
GENERATION_BATCH_LIMIT = 500
GENERATION_MAX_BATCHES_PER_ADMIN = 2
GENERATION_RETENTION_FAILED_DAYS = 90
GENERATION_RETENTION_SUCCEEDED_DAYS = 180
```

所有数值项使用 `try/except ValueError` 回落默认值，非法环境变量不能让应用启动失败。

---

## 3. 后端服务层

### 3.1 `backend/app/services/model_errors.py`（新增）

```python
class ModelError(Exception):
    def __init__(self, code: str, message: str = ""): ...
RETRYABLE_CODES = {...}
```

错误码：`model_unconfigured / model_unavailable / timeout / unreachable / http_error / invalid_json / invalid_schema / empty_result / word_missing / lease_expired / cancelled`。

### 3.2 现有生成函数改造（不改变旧行为）

- `backend/app/services/roots.py`
  - 新增 `PROMPT_VERSION = "roots-v1"`。
  - 新增 `fetch_roots_local_strict(word, timeout=None)`：与 `fetch_roots_local` 同提示词，但把异常映射为 `ModelError`（`timeout`/`unreachable`/`http_error`），空结果映射为 `invalid_json`/`empty_result`。
  - `fetch_roots_local` 改为调用 strict 并捕获 `ModelError` 返回空字典，旧调用方行为不变。
  - 新增 `roots_has_content(data) -> bool`。
- `backend/app/services/examples.py`
  - 新增 `PROMPT_VERSION = "examples-v1"`。
  - 新增 `_lmstudio_pair_once(word, timeout)`：只调用一次模型，不内部重试，异常映射 `ModelError`。
  - 新增 `fetch_example_local_once(word, timeout)`，返回 `{"en","zh"}` 或抛 `ModelError`。
  - `_lmstudio_pair` 保持原两次尝试逻辑，供旧同步接口使用。
- `backend/app/services/llm_settings.py`
  - 新增 `is_configured() -> bool`：`snapshot()["base_url"].strip()` 非空，不发网络请求。
  - 新增 `configured()` 字段到 `local_model_status()` 返回体（`backend/app/services/examples.py`）。

### 3.3 `backend/app/services/generation_queue.py`（新增）

纯数据库队列，不依赖 Redis。所有时间用 `timeutil.now_str()`。

函数：

- `type_concurrency(task_type) -> int`：读取配置；`ALLOW_MULTI=0` 时固定 1。
- `cache_key(task_type, provider, subject) -> str`，`subject` 为 `word:{id}` 或 `text:{norm}`；批量父任务为 `batch|{type}|{version}|{provider}|{scope}|{sha1(filters)}`。
- `queue_position(db, task) -> int`：pending 时 = 同类型排序键在前的数量 + 1；running = 0；父任务用其最早 pending 子任务估算。
- `enqueue_single(db, *, task_type, word=None, word_id=None, provider, force, created_by, parent_id=None, priority=100) -> dict`
  - 校验 `word_id` 存在；规范化单词。
  - `cache_key/active_key` 规则见上。
  - 命中活跃任务直接返回 `{task, reused: True}`；`force=false` 且 `words` 已有有效内容返回 `{reused: True, status: "succeeded", result: ...}`；命中同 `cache_key` 的成功任务返回其 `result_json`。
  - 否则插入 pending 行并返回。
- `enqueue_batch(db, *, task_type, scope, ids, search, sources, letter, limit, provider, force, created_by) -> dict`
  - 每管理员未完成父任务数 ≥ 2 时抛 `ValueError("too_many_batches")`。
  - 解析词集合：`ids` 用 `crud.words_by_ids`；`missing` 用 `crud.words_missing_roots/examples`；`all` 用 `crud.words_by_filters`，`force=false` 时跳过已有数据的词并计入 `skipped_existing`。
  - `limit` 夹到 `1..GENERATION_BATCH_LIMIT`。
  - 无待处理词：父任务 `status=skipped`，`result={"no_work": True, ...}`。
  - 父任务先 flush 得到 id，再逐词调用 `enqueue_single(..., parent_id=parent.id, priority=50)`；已存在活跃子任务的直接复用，不重复插入。
  - 父任务 `progress_total = 实际子任务数`。
- `claim_one(db, task_type, worker_id) -> dict | None`
  - 检查熔断（`app_settings` 键 `generation.circuit.{type}`，值 JSON `{"failures": n, "until": "..."}`）。
  - 查运行中 slot 集合，取第一个空闲 `{type}#{n}`。
  - 候选：`status=pending AND task_type=:t AND next_run_at<=now`，MySQL 加 `with_for_update(skip_locked=True)`；排序 `priority DESC, next_run_at ASC, id ASC`；若最老批量子任务等待 >10 分钟则优先它；同优先级下优先 `parent_id != last_parent`（由执行器传入 `last_parent_id`）。
  - 条件 UPDATE：`WHERE id=:id AND status='pending'`，写 `status='running', execution_slot, worker_id, lease_until=started_at+timeout+grace, attempts+1`；`rowcount != 1` 或 `IntegrityError` 回滚后返回 None。
  - 返回任务快照 dict（含 id/task_type/subject/input/cache_key）。
- `heartbeat(db, task_id, worker_id, lease_until)`：`UPDATE ... WHERE id AND worker_id AND status='running'`，只刷新 `lease_until/updated_at`。
- `finish(db, task_id, worker_id, *, status, result=None, error_code="", error_message="", projection=None) -> bool`
  - 先按 `id+worker_id+status='running'` 更新任务行；`rowcount=0` → 回滚返回 False，不写投影。
  - 若任务 `cancel_requested=1` 且本应成功 → 改 `cancelled`，不写投影。
  - fencing 通过后写 `words` 投影（仅 `subject_id` 存在时）。
  - 同事务更新父任务 `progress_done`；子任务全部终态时汇总父任务。
- `fail_or_retry(db, task, error_code, error_message) -> str`
  - 可重试且 `attempts < max_attempts`：`pending`、释放 slot、`next_run_at=now+5s/30s`。
  - 否则 `failed`、释放 slot。
  - 每次可重试失败累加熔断计数，达到阈值写 `until=now+cooldown`；成功时清零。
- `reclaim(db) -> int`：按设计 4.4 两条 UPDATE；超过重试上限落 `failed(lease_expired)`，其余回 `pending` 并清 slot/worker/lease。
- `cancel(db, task_id) -> bool`：父任务取消时 pending 子任务直接 `cancelled`，running 子任务写 `cancel_requested=1`；释放 slot 只对已转终态的行。
- `serialize_task(db, task, *, include_result=True) -> dict`：对前端字段，含 `queue_position/type_busy/progress/result`。
- `type_status(db) -> dict`：每类型 running 任务、pending 数、熔断截止、并发位。

### 3.4 `backend/app/services/generation_handlers.py`（新增）

- `handle_roots(task, word) -> (status, result, projection, error_code, error_message)`
  - `provider=auto`：先 `parse_builtin`，命中即成功（`source=builtin`）。
  - `provider=builtin`：只用内置，无结果 → `empty_result`。
  - `provider=local`：`llm_settings.is_configured()` 为假 → `skipped/model_unconfigured`；否则 `fetch_roots_local_strict` 一次。
  - 结果校验：`parts` 非空且每项结构合法；投影 `roots_data/roots/kin`（`roots/kin` 仅在原值为空时填）。
- `handle_examples(task, word, is_batch) -> ...`
  - `provider=api`：`fetch_one(word, "api")`，空 → `empty_result`。
  - `provider=local`：未配置 → `skipped/model_unconfigured`；`fetch_example_local_once` 一次；失败时若 `not is_batch` 再尝试 `fetch_one(word, "api")`，成功则 `source=api, degraded=true`；批量直接失败。
  - 投影 `example_en/example_zh/example_hw`（`example_hw` 为空时用单词）。
- 失败信息脱敏：只保存中文文案，不存堆栈/URL。

### 3.5 执行器

- `backend/app/services/generation_worker.py`（新增）
  - `GenerationExecutor(worker_id, types=None)`：
    - 每类型 1 个执行线程（由 `type_concurrency` 决定，V1 恒为 1）。
    - 循环：`reclaim`（启动时 + 每 `RECLAIM_INTERVAL`）→ `claim_one` → 执行 handler → `finish/fail_or_retry`。
    - 空闲 sleep 0.5s；异常只记日志不退出线程。
    - 心跳线程每 20s 对活跃任务续租。
    - `stop()` 置位并 join，SIGTERM 由入口处理。
  - 模块级 `start_inline()/stop_inline()` 单例，供 `main.py` lifespan 调用；`GENERATION_EXECUTOR != inline` 时 no-op。
- `backend/app/worker.py`（新增，最小入口）
  - `python -m app.worker [--once] [--types roots,examples]`；仅复用执行器，不改部署脚本。

### 3.6 路由 `backend/app/routers/generation.py`（新增）

全部 `require_admin`，前缀 `/api/generation`：

- `POST /tasks`：`{type, targets:[{word_id}|{word}], provider, force}`；`targets` ≤ 50；返回 `{tasks:[...]}`。
- `POST /batches`：`{type, scope, ids, search, sources, letter, limit, provider, force}`；返回 `{task}`。
- `GET /tasks/{id}`：单任务状态。
- `GET /tasks?ids=...` / `?parent_id=...&status=...&page=&page_size=`：批量查询，`ids` ≤ 200。
- `GET /status`：类型状态。
- `POST /tasks/{id}/retry`：`failed/skipped/cancelled` → pending；`succeeded` 需 `force=true`。
- `POST /batches/{id}/cancel`：取消父任务。
- 入队/重试/取消写 `audit_logs`（`log_audit`，不含模型原文）。

错误处理：模型失败 HTTP 200；参数错误 400；权限 403；批量数超限 409。

### 3.7 `backend/app/routers/words.py` 旧接口兼容

- 为 `roots/parse`、`fill-roots`、`fill-examples`、`regenerate-example` 的装饰器加 `deprecated=True`，逻辑不改。
- `lookup`：
  - `provider=api` 保持原同步行为。
  - `provider=local`：只同步有道字段（ipa/pos/cn/kin），不再调用例句/词根模型；为 `examples`、`roots` 各入队一个文本任务，返回 `tasks:[{field, task_id, status, queue_position}]`。
- `backend/app/schemas.py`：`WordLookupOut` 增加 `tasks: list[dict] = []`。

### 3.8 `backend/app/main.py`

- `from .routers import generation` 并 `include_router`。
- `@app.on_event("startup")` 调用 `generation_worker.start_inline()`；`shutdown` 调用 `stop_inline()`；执行器异常捕获后仅打印，不影响 Web 启动。

---

## 4. 前端

### 4.1 API

`frontend/src/api/index.js` 新增：

```
createGenerationTasks(data)
createGenerationBatch(data)
getGenerationTask(id)
getGenerationTasks(params)
getGenerationStatus()
retryGenerationTask(id, force=false)
cancelGenerationBatch(id)
```

旧同步函数保留不动。

### 4.2 轮询 composable

`frontend/src/composables/generationTasks.js`（新增）：

- 模块级 `Map<id, watcher>`，同 id 只保留一个定时器，支持多订阅者。
- 间隔 1.5s×10 → 3s×10 → 5s；终态立即停止。
- `document.hidden` 时暂停，`visibilitychange` 恢复时立即查询一次。
- 单任务 5 分钟、批量 30 分钟上限；超时停止并回调 `onTimeout`。
- 导出 `watchGenerationTask(id, {onUpdate,onFinish,onTimeout,maxMs})`、`stopGenerationWatch(id)`。

### 4.3 状态组件

`frontend/src/components/GenerationStatus.vue`（新增）：

- props：`status, errorCode, errorMessage, queuePosition, progress, typeLabel, retryable, retryBusy`
- emit：`retry`
- 四态文案：
  - `pending` → `排队中`（`前方 N 个`）
  - `running` → `词根生成中…` / `例句生成中…`，批量显示 `已处理 X / N`
  - `succeeded` → `已完成`
  - `failed` / 可重试 → `生成失败` + 中文原因 + `重试`
  - `skipped` 且 `model_unconfigured` → `未配置本地模型` + `去设置`
- 不使用全屏遮罩，不阻塞页面。

### 4.4 页面接入

- `frontend/src/views/Admin.vue`
  - 词根预览「生成拆解」：`createGenerationTasks({type:'roots', targets:[{word_id?word}], provider:'auto', force:true})` → `GenerationStatus` 显示 → 成功后填入 `form.roots_data/roots/kin`。
  - 批量补例句对话框：提交前计算 `limit=min(fillCount,500)`；调用 `createGenerationBatch`；用父任务 `progress_done/progress_total` 更新进度；关闭弹窗不停止任务；「停止」调用 `cancelGenerationBatch`。
  - 批量补词根对话框：同上，`type='roots'`，`provider=auto`。
  - 自动填充：`provider=local` 时使用 `lookup` 返回的 `tasks`，逐个跟踪，结果按字段合并进表单；`lookingUp` 只覆盖同步阶段。
  - 移除 `fillExamples` / `fillRoots` / `parseRoots` 的调用（接口保留在 api/index.js）。
- `frontend/src/views/WordSearch.vue`
  - 「补例句 / 换一个」：`createGenerationTasks({type:'examples', targets:[{word_id:row.id}], provider:exampleProvider, force:true})`，跟踪任务；成功后刷新该行 `example_*`；失败在行内显示 `GenerationStatus` 的重试。
  - 页面不锁，其他行可继续操作。
- `frontend/src/components/WordRootsCard.vue`：增加可选 props `status/errorCode/errorMessage/queuePosition` 与 `retry` 事件；学生端不传时行为不变。
- `frontend/src/views/Settings.vue` 不改。

### 4.5 构建产物

- `npm run build`（frontend）后把 `frontend/dist` 同步到 `backend/dist`（与 `deploy.ps1` 第 299–303 行一致）。

---

## 5. 清理脚本

`backend/scripts/cleanup_generation_tasks.py`（新增）：

- 默认 dry-run 统计。
- `--delete --failed-days 90 --succeeded-days 180` 才删除终态任务；只删 `succeeded/failed/skipped/cancelled`。
- 分批删除，风格对齐 `cleanup_audit_logs.py`；不触碰 `words`。

---

## 6. 验证计划（隔离环境，不动本地 MySQL / 8000）

1. 临时 SQLite：`VOCAB_DB_URL=sqlite:///<TEMP>/vocab_gen_test.db`，运行 `python scripts/init_db.py` 两次，确认幂等。
2. 任务模型与接口：用 TestClient 或临时脚本提交单任务 / 批量 / 查询 / 重试；确认 `active_key` 去重、`execution_slot` 唯一、模型未配置 → `skipped`。**汇报 1**。
3. 前端：`npm run build` 通过；用浏览器指向临时构建或隔离后端，确认四态显示、轮询停止、页面不锁。**汇报 2**。
4. 批量与公平性：模拟 2 个 roots 批量 + 1 个 examples 批量，确认同类型同时只有一个 running、两类可并行、单任务优先、跨父任务轮转、熔断 3 次/120s、kill 后租约回收。**汇报 3**。
5. 迁移与重启：确认本地 MySQL 连接串与 8000 进程归属；向用户说明「执行 `python scripts/init_db.py` 只新增 `generation_tasks` 表/索引，不删改旧表；重启 8000 会中断当前请求数秒」；获准后执行。

---

## 7. 风险与边界

- 不改 `words` 表结构；学生端/教师端只读 `words`，零感知。
- SQLite 仅建议 inline；多 worker 只对 MySQL 承诺。
- 模型慢/关机：任务超时（roots 60s / examples 45s）+ 绝对租约 + 30s 回收 + 熔断，坏任务占位有界。
- 单飞队头阻塞：批量上限 500、进度可见、可取消；单任务优先 + 10 分钟老化。
- 不提交、不推送；验证全部使用隔离库或只读探活。

---

## 8. 需要用户批准的点

1. 按本 Spec 与 [tasks.md](./tasks.md) 开始编码。
2. 编码与隔离验证完成后，单独批准本地 MySQL 迁移与 8000 重启。
