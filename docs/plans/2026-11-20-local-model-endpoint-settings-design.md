# 本地模型服务地址配置方案

- 日期：2026-11-20
- 代码基线：当前 master（`backend/app/config.py`、`backend/app/services/{examples,dictionary,roots}.py`、`backend/app/routers/words.py`）
- 范围：方案设计 + 按推荐方案（路径 C）落地实施
- 实施状态：已完成（后端设置服务与接口、前端 `/admin/settings` 页面、端到端验证）

---

## 1. 结论摘要

1. **项目里已经有一套完整的「本地模型」调用链**，走 OpenAI 兼容协议（`GET /models` + `POST /chat/completions`），当前指向 LM Studio。配置只有一层：`backend/.env` 的环境变量 `VOCAB_LOCAL_LLM_BASE_URL`，缺省硬编码为 `http://127.0.0.1:1234/v1`。
2. **权限体系已经能直接复用**：`require_admin` 区分管理员；所有会触发本地模型的接口（自动填充例句、补例句、补词根、词根解析、重新生成例句）**全部是管理员接口**，学生与游客根本走不到模型调用。因此本轮不需要新角色、不需要新中间件。
3. **推荐「环境变量做默认值 + 数据库做覆盖层」**（路径 C）：新增一张单表 `app_settings` 存 `local_llm.base_url` / `local_llm.model`；读取优先级 `数据库 > 环境变量 > 内置默认`。
4. **不需要重启后端**：现在三个 service 都是在调用时读 `config.LOCAL_LLM_BASE_URL`，只要把读取点收敛到一个带缓存与失效机制的小模块，保存后立即热生效；多实例之间靠 15 秒 TTL 收敛。
5. **「恢复默认」的语义是删除数据库覆盖行，而不是把默认值复制进数据库**。这样 `.env` 以后再改，恢复默认后的行为仍然跟着 `.env` 走；同时接口会明确告诉前端「默认值来自环境变量还是内置常量」。
6. **管理员可以在「系统设置」页配置，普通用户与游客完全不可见**：新页面挂在 `requiresAdmin` 路由下，新接口用 `require_admin`，已有的 `GET /api/words/local-model` 继续仅管理员可读。
7. **既有数据零影响**：新表由 `init_db()` 的 `Base.metadata.create_all()` 自动创建，幂等、不改任何现有表；默认值不变，旧版本代码忽略新表也能正常运行。

---

## 2. 现状核实

### 2.1 已经在调用本地模型的地方

| 位置 | 行为 | 协议 |
|---|---|---|
| `backend/app/services/examples.py:155-190` | 列模型、挑模型、`local_model_status()` | `GET {base}/models` |
| `backend/app/services/examples.py:208-247` | 生成双语例句 | `POST {base}/chat/completions` |
| `backend/app/services/dictionary.py:135-162` | 列模型（独立一份 `_MODEL_CACHE`） | `GET {base}/models` |
| `backend/app/services/dictionary.py:180-229` | 生成词根词缀 + 同族词 | `POST {base}/chat/completions` |
| `backend/app/services/roots.py:265-276` | 结构化词根生成 | `POST {base}/chat/completions` |

三个 service 都是**在函数调用时**读取 `config.LOCAL_LLM_BASE_URL` / `config.LOCAL_LLM_MODEL` / `config.LOCAL_LLM_TIMEOUT`，没有在 import 时缓存地址。这是热生效成本很低的关键前提。

需要注意的两个隐藏状态：

- `examples.py:25` 与 `dictionary.py:150` 各有一个**模块级** `_MODEL_CACHE`，只记模型名、不记地址。地址变更后如果不清空，会继续用旧服务上探测到的模型名去请求新服务。
- `LOCAL_LLM_MAX_WORKERS = 2` 是并发上限，与地址无关，本轮不动。

### 2.2 配置现在放在哪

`backend/app/config.py:41-47`：

```python
LOCAL_LLM_BASE_URL = os.environ.get(
    "VOCAB_LOCAL_LLM_BASE_URL", "http://127.0.0.1:1234/v1"
).rstrip("/")
LOCAL_LLM_MODEL = os.environ.get("VOCAB_LOCAL_LLM_MODEL", "")
LOCAL_LLM_TIMEOUT = int(os.environ.get("VOCAB_LOCAL_LLM_TIMEOUT", "180"))
LOCAL_LLM_MAX_WORKERS = 2
```

- 只有 `.env` 一层（`config.py:19` 用 `load_dotenv`）。实测当前 `backend/.env` 只写了 `VOCAB_DB_URL`，所以线上实际用的是内置默认 `http://127.0.0.1:1234/v1`。
- `.env` 已加入 `.gitignore`（第 9-10 行），不进仓库、每台机器各一份。
- 数据库里没有任何配置表：`models.py` 现有 15 张表全部是业务表（用户、词、作业、练习、审计、课程），没有 `settings` / `config` 一类表。
- 前端没有任何配置输入：`Admin.vue` 只在「补例句 / 补词根」弹窗里**只读展示**连接状态和 `base_url`（`Admin.vue:495-499`、`564-569`），`localStatus` 的初始值还硬编码了一份 `http://127.0.0.1:1234/v1`（`Admin.vue:1099`）。

### 2.3 当前权限体系

| 依赖 | 判定 | 用途 |
|---|---|---|
| `get_optional_user` | Cookie → `auth_tokens` → `users`，只认 `status=active` 且未软删 | 可选登录 |
| `require_user` | 必须登录，且 `must_change_password=0` | 普通业务 |
| `require_staff` | `role in ("admin","teacher")` | 教学管理 |
| `require_admin` | `role == "admin"` | 词库、账号、审计 |

三个角色：`admin / teacher / student`（`admin.py:60`）。游客 = 无 Cookie。

与本地模型相关的接口全部是 `require_admin`：

- `GET /api/words/local-model`（`words.py:111-114`）
- `POST /api/words/lookup`（`:217-220`）
- `POST /api/words/fill-examples`（`:359-363`）
- `POST /api/words/fill-roots`（`:141-145`）
- `POST /api/words/roots/parse`（`:128-131`）
- `POST /api/words/{id}/regenerate-example`（`:437-442`）

结论：**学生和游客的日常路径（查词、练习、复习、课表）完全不经过本地模型**，所以「模型服务地址」对他们既不可见、也不可用；同时本轮只需要保证新设置接口也是 `require_admin`。

---

## 3. 关键设计决策

### 3.1 配置放哪一层

| 方案 | 持久化 | 改完是否要重启 | 能否审计 | 多实例一致性 | 结论 |
|---|---|---|---|---|---|
| A. 只放 `.env` | 是 | 要重启进程 | 否（只能看文件 diff） | 每台机器各自改，容易漂移 | 不满足「管理员在界面上配」 |
| B. 只放数据库 | 是 | 不用 | 能 | 好 | 会让已有 `.env` 配置突然失效，升级不兼容 |
| **C. 环境变量做默认 + 数据库覆盖** | 是 | 不用 | 能 | 好 | **推荐** |
| D. 放 `backend/data/settings.json` | 是 | 不用 | 要另做 | 差（每实例一份文件） | 多实例天然不一致，且有原子写/权限问题 |

选 C 的理由：

- `.env` 继续承担「部署时的出厂默认」，现有部署零改动；
- 管理员在界面上改的是**覆盖层**，落库持久、可审计、多实例共享（只要连同一个 MySQL）；
- 「恢复默认」等价于删掉覆盖层，语义干净，不会把某次临时值固化成新的默认。

### 3.2 数据模型

新增一张通用键值表，而不是给 `words`/`users` 加列，也不做「单行多列」的专用表：

```sql
CREATE TABLE app_settings (
  setting_key   VARCHAR(64)  NOT NULL PRIMARY KEY,
  setting_value TEXT,
  updated_by    INTEGER      NOT NULL DEFAULT 0,
  updated_at    VARCHAR(32)  DEFAULT ''
);
```

- 键名用命名空间：`local_llm.base_url`、`local_llm.model`。
- `TEXT` 在 MySQL/SQLite 都可用，不加默认值，规避 MySQL 8.0.13 之前 TEXT 不能设默认值的限制（项目里 `database.py:99-105` 已有同样的处理先例）。
- 时间统一存 `VARCHAR(32)` 字符串，与项目现有 `created_at` 风格一致，避免 SQLite/MySQL 的时区与精度差异。
- 表由 `init_db()` 里的 `Base.metadata.create_all()` 自动建，**不需要写 ALTER 迁移**；对已有库是纯增量，幂等。
- 不存 API Key。LM Studio 本地服务不需要鉴权；将来若要接需要 Key 的服务，Key 只放环境变量，库里只存地址与模型名。

### 3.3 读取优先级与热生效

新增 `backend/app/services/llm_settings.py`，成为唯一读取入口：

```
base_url: 数据库 local_llm.base_url  >  VOCAB_LOCAL_LLM_BASE_URL  >  http://127.0.0.1:1234/v1
model:    数据库 local_llm.model     >  VOCAB_LOCAL_LLM_MODEL     >  GET /models 返回的第一个非 embed 模型
```

为此 `config.py` 需要把「环境变量值」和「内置默认」拆开，仅多 3 行：

```python
BUILTIN_LLM_BASE_URL = "http://127.0.0.1:1234/v1"
LOCAL_LLM_BASE_URL_ENV = os.environ.get("VOCAB_LOCAL_LLM_BASE_URL", "").rstrip("/")
LOCAL_LLM_BASE_URL = LOCAL_LLM_BASE_URL_ENV or BUILTIN_LLM_BASE_URL  # 兼容旧调用
```

模块行为：

- 模块级快照 `{"base_url", "model", "source", "updated_at", "updated_by"}`，进程内缓存，**TTL 15 秒**，`threading.Lock` 保护；读库用独立的短事务，异常时退回默认值并只在首次打印一条告警（模型功能不能因为读配置失败而 500）。
- `base_url()` / `model()` / `snapshot()` / `invalidate()` 四个函数。
- 写接口成功后调用 `invalidate()`，本进程下一次调用立刻读到新值；其他实例最多 15 秒后收敛。
- 模型名缓存改为按地址分桶：`dict[(base_url)] = model_id`，避免切换地址后串用旧模型名（同时修掉 `examples.py` 与 `dictionary.py` 两份重复缓存的问题，但不合并这两个文件）。
- 三个 service 共 5 处 `config.LOCAL_LLM_BASE_URL`（`examples.py:158,240`、`dictionary.py:137,211`、`roots.py:271`）改为 `llm_settings.base_url()`，2 处 `config.LOCAL_LLM_MODEL`（`examples.py:175`、`dictionary.py:155`）改为 `llm_settings.model()`；`LOCAL_LLM_TIMEOUT` 仍读 `config`（本轮不开放超时配置）。

**结论：不需要重启后端。** 只有「改 `.env`」才需要重启（`load_dotenv` 只在进程启动时执行），这也是 `.env` 继续只作为部署默认值的原因。

### 3.4 后端接口

新增 `backend/app/routers/settings.py`，在 `main.py` 注册；全部 `require_admin`：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/admin/settings/local-llm` | 当前生效值 + 默认值 + 来源 + 是否可编辑 |
| PUT | `/api/admin/settings/local-llm` | 保存覆盖值（格式校验 → 落库 → 审计 → 失效缓存） |
| POST | `/api/admin/settings/local-llm/test` | 测试任意候选地址/模型，或测试当前已保存值 |
| POST | `/api/admin/settings/local-llm/reset` | 删除覆盖行，恢复默认 |

GET 返回：

```json
{
  "base_url": "http://192.168.1.20:1234/v1",
  "model": "qwen2.5-7b-instruct",
  "source": "db",
  "default_base_url": "http://127.0.0.1:1234/v1",
  "default_source": "builtin",
  "editable": true,
  "updated_at": "2026-11-20 10:12:33",
  "updated_by": 1,
  "updated_by_name": "admin",
  "timeout": 180
}
```

- `source`：`db` / `env` / `builtin`；`default_source`：`env` / `builtin`。
- `model` 为空表示「自动取服务端第一个可用模型」，前端显示「自动」。
- `editable` 预留给环境变量锁定（见 3.8）：`VOCAB_LOCAL_LLM_LOCK=1` 时返回 `false`，并在 GET 里多一个 `lock_reason`。

PUT 请求体 `{"base_url": "...", "model": ""}`，返回与 GET 同构。写入采用「同一个事务 upsert 两行」，随后 `log_audit(..., "settings.local_llm.update", "setting", None, None, detail)`，最后 `invalidate()`。

兼容：`GET /api/words/local-model` 保持现有字段（`available/model/base_url`），额外追加 `source`、`updated_at`，前端旧代码不受影响。

### 3.5 地址格式校验

服务端与前端用同一套规则（前端做即时提示，服务端做最终裁决）：

| 规则 | 处理 |
|---|---|
| 去首尾空白；长度 ≤ 200（列宽 255，留余量） | 超长 400 |
| 协议只允许 `http` / `https` | 其他协议 400 |
| 必须有主机；不允许 URL 内嵌账号密码（`user:pass@`） | 400 |
| 不允许 query、fragment | 400 |
| 端口 1–65535 | 400 |
| 末尾 `/` 去掉；协议与主机名统一小写 | 规范化后保存 |
| 误把完整端点粘进来：以 `/chat/completions`、`/models`、`/completions` 结尾时自动截掉，并提示「已修正为服务根地址」 | 自动修正 |
| 拒绝 `0.0.0.0`、广播地址、组播地址、`169.254.169.254`（云元数据） | 400 |
| 允许 `127.0.0.1` 与 RFC1918 内网段 | 这是本地模型的主要场景，必须允许 |
| 不要求保存时能解析 DNS | 解析放到「测试连接」 |
| 不强制要求以 `/v1` 结尾 | Ollama 等也是 `/v1`，但有的网关路径不同；测试通过即可 |

字段长度与现有 `String(255)` 风格对齐，避免 MySQL 严格模式下截断。

### 3.6 连通性测试

`POST /api/admin/settings/local-llm/test`，请求体 `{"base_url": "...", "model": "", "deep": false}`；不传 `base_url` 则测试当前已保存值。**测试从后端进程发起**，所以「测试成功」= 应用服务器能访问该地址，与浏览器所在网络无关——这正是「模型和服务不在同一台机器」时必须具备的检测方式。

**快速测试（默认）**

1. `GET {base}/models`，超时 5 秒（连接 3 秒）。
2. 判定成功：HTTP 200 且 JSON 含 `data` 数组；即使数组为空也算「服务可达」，但会给出 `warning: "服务可达，但当前没有已加载的模型"`（LM Studio 的 `/models` 只列已加载模型）。
3. 顺带过滤掉 `embed` 模型，返回至多 20 个模型名。
4. 若请求里带了 `model` 且不在列表中，返回 `warning: "该模型当前未加载"`，但 `ok` 仍可为 `true`（模型可能按需加载）。

**深度测试（`deep=true`，可选按钮）**

1. 在快速测试通过的基础上，发一次最小对话：`max_tokens=4`、`temperature=0`、超时 30 秒。
2. 判定成功：HTTP 200 且 `choices[0].message.content` 存在。
3. 明确提示「首次调用可能触发模型加载，最长约 30 秒」。

返回统一为 HTTP 200 + 结构化结果，避免前端 axios 把 5xx 当异常处理：

```json
{
  "ok": true,
  "latency_ms": 42,
  "models": ["qwen2.5-7b-instruct"],
  "model": "qwen2.5-7b-instruct",
  "warning": "",
  "error": "",
  "checked_at": "2026-11-20 10:12:33"
}
```

失败时 `ok=false`，`error` 用中文可读文案（`连接被拒绝` / `域名解析失败` / `连接超时` / `HTTP 404：地址可能是完整端点而非服务根地址` / `返回内容不是 OpenAI 兼容格式`）。**不回显上游响应正文**，只回显状态码与归类后的原因。

安全约束（管理员可配任意地址，本质是一个受控 SSRF 面）：

- 只允许 http/https，禁止 URL 内嵌凭据；
- 禁止跟随重定向（自定义 `HTTPRedirectHandler` 直接抛错），避免被重定向到其他主机；
- 读取响应上限 1 MB；
- 只回显模型 id 列表，不回显原始报文；
- 阻断云元数据地址 `169.254.169.254`；
- 测试与保存都写审计/日志（见 3.7）。

### 3.7 审计

复用现有 `services/audit.py:log_audit` 与 `audit_logs` 表（已有 `action`、`detail`、IP、UA、`request_id`），不新增日志表：

| action | 触发 | detail 内容 |
|---|---|---|
| `settings.local_llm.update` | 保存 | `{"old": {"base_url","model"}, "new": {...}, "source": "db"}` |
| `settings.local_llm.reset` | 恢复默认 | `{"old": {...}, "default": {...}, "default_source": "env"}` |

- `target_type="setting"`，`target_id=None`，`target_user_id=None`；`actor` 即管理员，IP/UA/`X-Request-ID` 自动带上。
- 地址里不允许出现凭据（3.5 已拦），因此 `detail` 可以原样记录地址，便于事后追溯「谁把地址改到了哪台机器」。
- 测试动作**不写审计**（可能频繁点击），只在后端日志打一行 `INFO`：操作人、目标地址、结果、耗时。若后续安全要求提高，再单独加 action。
- `frontend/src/views/Audit.vue:216` 的 `labels` 增加两条中文名；`actions` 下拉是从接口动态取的（`Audit.vue:318`），无需改后端。
- 审计日志仍然只读、只允许到期删除（`scripts/cleanup_audit_logs.py`），符合项目既有约定。

### 3.8 恢复默认的语义

**恢复默认 = 删除 `app_settings` 里 `local_llm.*` 两行**，不是把当前默认值拷进数据库。

- 删除后优先级自然回落到 `.env`，`.env` 没配再用内置常量；
- 接口返回 `source` 与 `default_source`，前端明确显示「已恢复默认（来自环境变量）」或「已恢复默认（内置地址）」；
- 恢复动作同样写审计，记录恢复前的值和恢复后的来源；
- 恢复后**不自动重启**，缓存失效即生效；
- 如果 `.env` 里的值本身不可达，恢复后功能会失败——所以恢复接口执行完会顺带跑一次快速测试，把结果返回给前端（`test.ok=false` 时前端提示「已恢复默认，但默认地址当前不可达」）。

对比「把默认值写回数据库」：后者会让默认值被固化，`.env` 之后再改就不生效，且无法区分「管理员显式设成了默认值」和「从未配置」，故不采用。

### 3.9 多实例部署一致性

当前部署形态是单机单进程：`deploy.ps1:330-344` 注册一个计划任务跑一份 `uvicorn app.main:app`。多实例只可能出现在「多台应用机连同一个 MySQL」的场景，因此：

1. **配置以数据库为唯一事实源**，所有实例读同一行，15 秒内收敛；管理端保存后，处理该请求的实例立即生效。
2. **前提是模型服务对每个应用实例都可达**。如果 LM Studio 只装在其中一台应用机上，把地址配成 `127.0.0.1` 会让其他实例全部失败。方案文档要求：跨机部署时地址必须写「模型机在局域网中的地址」，并在 LM Studio 打开 *Serve on Local Network*、放行对应端口、在后端所在机器的防火墙出站规则里放行。
3. **环境变量锁定（可选，3 行代码）**：`VOCAB_LOCAL_LLM_LOCK=1` 时优先级变为「环境变量 > 数据库」，GET 返回 `editable=false`、`lock_reason="已由环境变量锁定"`。适用于「每台应用机连的模型机不同」的部署，牺牲统一管理换取按机器区分。
4. **不做「按节点 ID 存多份配置」**：配置项会从一个变成 N 个，审计与 UI 复杂度上升，而当前没有这种部署需求；真有需要时用第 3 条的锁定机制即可。
5. **配置漂移可被发现**：GET 返回 `source`/`updated_at`/`updated_by`，配合审计日志能判断某台实例是否读到旧值（TTL 上限 15 秒，正常不会漂移）。

### 3.10 普通用户与游客的可见性

| 群体 | 页面 | 接口 | 模型调用 |
|---|---|---|---|
| 游客 | 无「系统设置」入口；直接访问 `/admin/settings` 被路由守卫重定向到 `/` | 401 | 无 |
| 学生 | 同上（`requiresAdmin` 守卫 + 导航不渲染） | 403 | 日常查词/练习/复习不调用模型 |
| 教师 | 同上（教师不是 admin） | 403 | 同上 |
| 管理员 | `/admin` → 「系统设置」 | 200 | 自动填充、补例句、补词根 |

另外两条约束：

- 学生页面不得出现 `base_url`。当前只有 `Admin.vue` 的补例句/补词根弹窗展示地址，且整个页面是 admin 路由，符合要求；新页面同样只在 admin 路由内。
- 不要把配置塞进前端全局状态或 `/api/auth/me` 之类的公共响应，避免地址泄漏给非管理员。

---

## 4. 前端方案

### 4.1 页面位置

新增独立页面 `frontend/src/views/Settings.vue`，路由 `/admin/settings`，`meta: { requiresAuth: true, requiresAdmin: true }`；在 `Admin.vue` 顶部标题区加一个「系统设置 →」按钮作为入口。

不把表单塞进 `Admin.vue` 的原因：该文件已 2663 行，且设置表单有独立的测试/恢复默认交互与状态，独立页面更易维护；代价只多一个文件、一条路由、一个按钮。

### 4.2 页面结构

```
系统设置
└─ 本地模型服务
   ├─ 当前状态徽标：已连接 / 不可达 / 未检测 · 来源：管理员配置 / 环境变量 / 内置默认
   ├─ 服务地址  [http://192.168.1.20:1234/v1]        （必填）
   ├─ 模型名称  [留空表示自动选择]                     （选填）
   ├─ 最近修改：2026-11-20 10:12 · admin
   ├─ [测试连接] [保存] [恢复默认]（危险操作，二次确认）
   └─ 测试结果区：耗时 / 可用模型列表 / 错误原因
```

- 打开页面即调用 GET 回填；同时调用一次 `GET /api/words/local-model` 展示连通性徽标。
- 「测试连接」用**表单当前值**发起，不要求先保存；测试结果与「已保存值」分开显示，避免误解。
- 「保存」前自动跑一次快速测试：
  - 通过 → 直接保存并提示；
  - 失败 → 弹确认「当前地址不可达，仍要保存吗？」，允许强制保存（便于先配置、后启动服务）。
- 服务地址失焦时做一次与后端同规则的本地校验，错误就地提示，不发请求。
- 「恢复默认」二次确认文案要写明「将删除管理员配置，回到环境变量/内置默认值」，并展示默认地址。
- 非管理员即便猜到 URL 也进不来：路由守卫 + 接口 403 双保险。

---

## 5. 可选实现路径与推荐

### 路径 A：只改 `.env`，不做界面

- 改动面：0 行代码，写一份运维说明。
- 优点：最省事。
- 缺点：不满足「管理员可配置」；必须登录服务器改文件并重启；无审计；多实例要逐台改。
- 适用：明确只想运维手工改的场景（作为兜底保留）。

### 路径 B：只加数据库配置，删除环境变量入口

- 改动面：路径 C 的 80%。
- 缺点：现有 `.env` 配置失效，升级后行为突变；数据库不可用时没有任何默认值。
- 结论：不推荐。

### 路径 C：环境变量默认 + 数据库覆盖（推荐）

- 改动面见 6.1。
- 优点：向后兼容、可热更新、可审计、多实例共享、恢复默认语义清晰。
- 风险：管理员可配任意地址（受控 SSRF），用 3.6 的约束收敛。

### 路径 D：`backend/data/settings.json` 文件配置

- 优点：无建表、写入简单。
- 缺点：每台机器一份文件，多实例必然不一致；需要自己做原子写与并发控制；审计仍要落库；备份/迁移脚本要额外处理。
- 结论：不推荐。

**推荐路径 C。**

---

## 6. 改动面

### 6.1 文件级清单（预估行数）

| 层 | 文件 | 改动 |
|---|---|---|
| 数据 | `backend/app/models.py` | 新增 `AppSetting` 模型（约 12 行） |
| 配置 | `backend/app/config.py` | 拆出 `BUILTIN_LLM_BASE_URL` / `LOCAL_LLM_BASE_URL_ENV`（约 4 行） |
| 服务 | `backend/app/services/llm_settings.py` | **新增**：快照、TTL 缓存、优先级、失效（约 90 行） |
| 服务 | `backend/app/services/examples.py` | 2 处地址 + 模型读取改为 `llm_settings`；模型缓存按地址分桶（约 8 行） |
| 服务 | `backend/app/services/dictionary.py` | 同上（约 8 行） |
| 服务 | `backend/app/services/roots.py` | 1 处地址 + 超时（约 3 行） |
| 接口 | `backend/app/routers/settings.py` | **新增**：GET/PUT/TEST/RESET + 地址校验 + 测试 + 审计（约 160 行） |
| 接口 | `backend/app/routers/words.py` | `/local-model` 改读 `llm_settings`，补 `source`（约 6 行） |
| 接口 | `backend/app/schemas.py` | 3 个请求/响应模型（约 25 行） |
| 装配 | `backend/app/main.py` | 注册新路由（2 行） |
| 前端 | `frontend/src/views/Settings.vue` | **新增**页面（约 300 行） |
| 前端 | `frontend/src/api/index.js` | 4 个 API 方法（约 10 行） |
| 前端 | `frontend/src/router/index.js` | 1 条路由（1 行） |
| 前端 | `frontend/src/views/Admin.vue` | 入口按钮（约 10 行） |
| 前端 | `frontend/src/views/Audit.vue` | `labels` 加 2 条（2 行） |
| 部署 | `deploy.ps1` / `scripts/init_db.py` | **无需改动**：`init_db()` 已含 `create_all()` |
| 数据迁移 | — | **无需 ALTER**，新表自动创建；不触碰现有数据 |

总计约 640 行（含样式），其中后端约 320 行、前端约 320 行。没有跨表迁移、没有脚本改造、没有依赖新增。

### 6.2 落地顺序建议

1. 数据层：`AppSetting` + `config.py` 拆分默认值来源；
2. `llm_settings` 服务 + 三个 service 改读取点（此时功能等价，可先验证「不改配置时行为不变」）；
3. 设置路由与校验/测试/审计；
4. 前端页面、路由、入口、审计标签；
5. 手工验收（见第 7 节）。

每步都可独立回滚；第 1-2 步不改变任何现有行为，风险最低。

---

## 7. 验收清单

- [ ] 未配置覆盖值时，`GET /api/admin/settings/local-llm` 返回 `source=builtin`（或 `env`），`base_url` 与现有 `config.LOCAL_LLM_BASE_URL` 一致。
- [ ] 保存 `http://<内网IP>:1234/v1` 后，不重启进程，立即在「补例句」弹窗显示新地址且能生成例句。
- [ ] 保存 `ftp://x`、`http://user:pass@host:1234/v1`、`http://host:70000/v1`、`http://169.254.169.254/v1` 均返回 400。
- [ ] 粘贴 `http://host:1234/v1/chat/completions` 时被自动修正为 `http://host:1234/v1` 并提示。
- [ ] 「测试连接」在服务未启动时返回 `ok=false` + 中文原因，且不把上游报文透传给前端。
- [ ] 服务已启动但未加载模型时，测试返回 `ok=true` + 「当前没有已加载的模型」告警。
- [ ] 恢复默认后，数据库两行被删除，`source` 回落为 `env`/`builtin`，`.env` 后续修改能生效。
- [ ] 审计页出现「修改本地模型配置」「恢复默认模型配置」，detail 里有新旧地址，IP/UA/Request-ID 齐全。
- [ ] 学生、教师、游客访问 `/admin/settings` 被重定向；直接调接口返回 401/403。
- [ ] 保存后另一个应用实例在 15 秒内读到新值（多实例场景）。
- [ ] 全流程不重启后端、不重启前端构建产物之外的任何服务；现有词库、练习、账号数据无变化。

---

## 8. 风险与注意事项

1. **受控 SSRF**：管理员可以让后端请求任意 http/https 内网地址。已通过禁重定向、禁凭据、禁云元数据地址、限响应大小、全量审计收敛；这是「允许配置内网模型服务」的固有代价。
2. **保存了不可达地址**：功能会失败但不影响其他模块（三个 service 都有异常兜底，返回空结果）。前端「保存前自动测试 + 失败二次确认」用于降低概率。
3. **模型名与服务不匹配**：LM Studio 的 `/models` 只列已加载模型；保存的模型名若未加载，调用会失败。测试结果里明确提示，并在状态区显示实际可用模型。
4. **多实例缓存窗口**：最长 15 秒的不一致，期间不同实例可能打到不同地址；对「生成例句」这类管理员操作可接受。
5. **系统代理**：后端进程若配置了 `HTTP_PROXY`，访问内网地址可能被代理拦截。测试失败时应把「连接错误」原文归类展示，运维侧通过 `NO_PROXY` 放行内网网段。
6. **IPv6 字面量**必须写成 `http://[fe80::1]:1234/v1`；校验规则需接受方括号形式，不要误判为非法字符。
7. **不要**把 `base_url` 写进 `/api/auth/me`、全局配置接口或任何学生可见页面；`local_model_status()` 继续只由管理员接口调用。
8. **不要**把 API Key 存进数据库或写进审计 detail；将来接入需要鉴权的服务时，Key 只走环境变量。

---

## 9. 不在本次范围

- 不开放超时、并发数、温度、`max_tokens` 等推理参数的可视化配置（仍由环境变量/代码决定）。
- 不做多套模型/多供应商切换（例如同时配置在线 API 与本地模型），当前只有一套 OpenAI 兼容地址。
- 不做 API Key / 鉴权管理，不做模型下载与加载控制（属于 LM Studio/Ollama 自身职责）。
- 不做按用户或按角色的模型配额、限流与计费。
