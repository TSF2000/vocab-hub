# 游客访问日志与管理后台信息架构方案

- 日期：2026-11-21
- 代码基线：`master`（`808f0be docs(ui): add design note for control consistency and admin split`）
- 范围：方案设计，不改代码
- 状态：**待用户拍板**；确认后先做数据库/后端，再改前端并重启 8000

---

## 1. 摘要与推荐

本轮要解决四件事：

1. **游客访问留痕**：目前只有 `login_logs`（登录成功/失败）和 `audit_logs`（关键操作），未登录访问没有记录。建议新增独立的 `access_logs` 表，只记录游客的公开页面/公开只读接口访问，按「访客 + 路由 + 状态码 + 日期」聚合，异步批量写入，默认保留 90 天，IP 在写入时即脱敏。
2. **改名**：顶部入口「管理后台」→「后台管理」，同时用户菜单同步改名，只改文案。
3. **日志独立**：把「审计」从教学管理里拿出来，做成独立的 `/logs` 页面，管理员和教师共用，按角色显示不同页签与数据范围。
4. **后台重新划分**：推荐 **方案 A（扁平分区）**：
   - **词库管理**回到业务侧顶级入口，管理词库内容；
   - **后台管理**只保留 **账号** 与 **系统设置**；
   - **日志**独立成顶级入口，管理员看操作/登录/访客三类，教师只看自己与名下学生的操作日志；
   - 顶部入口文案改为「后台管理」。
   - 旧 `/admin` 重定向到 `/vocab`，旧 `/teacher/audit` 重定向到 `/logs`，书签不失效。

**核心取舍**：不把游客日志塞进 `audit_logs`。两者体量、保留期、查询方式和权限模型都不同；合并会让审计表膨胀、教师查询变慢，也会让访客数据混进安全审计导出。宁可多一张小表，也不动现有两张审计表。

**需要用户拍板的选项**见第 10 节（D1–D7，默认按推荐执行）。

---

## 2. 现状核实

### 2.1 现有日志能力

| 位置 | 事实 |
|---|---|
| `backend/app/models.py:305-324` | `login_logs`：登录尝试、成功/失败、IP、UA、设备类型、request_id，只追加 |
| `backend/app/models.py:327-350` | `audit_logs`：关键操作、actor/actor_role、action、target、detail、IP、UA、request_id，只追加 |
| `backend/app/services/audit.py:18-24` | `client_ip()` 只取直连 `request.client.host`，不信任 `X-Forwarded-For`，避免伪造 |
| `backend/app/services/audit.py:46-72` | `log_login()` 同步写入，失败回滚但不阻断登录 |
| `backend/app/services/audit.py:75-108` | `log_audit()` 同步写入；敏感操作与业务同事务提交 |
| `backend/app/services/audit.py:111-122` | `mask_ip()`：IPv4 保留 /24，IPv6 保留 /48 |
| `backend/app/routers/audit.py:26-57` | 单次查询最多 200 行、默认 50 行、查询跨度最多 90 天 |
| `backend/app/routers/audit.py:88-91` | 管理员看 90 天内完整 IP，超过 90 天脱敏；教师始终脱敏 |
| `backend/app/routers/audit.py:146-184` | 操作日志查询：教师范围 = 自己作为 actor，或 target_user_id 属于名下学生 |
| `backend/app/routers/audit.py:187-225` | 登录日志仅管理员可查 |
| `backend/app/routers/audit.py:262-304` | 教师操作日志接口；管理员也可调用，范围不受教师限制 |
| `backend/scripts/cleanup_audit_logs.py:28-29` | 登录日志默认保留 180 天，操作日志默认保留 730 天；只删除到期行，不做就地脱敏 |
| `backend/app/main.py:46-67` | 已有 request_id 中间件与缓存头中间件，没有访问日志中间件 |
| `backend/app/main.py:102-118` | 静态资源 `/assets`、`/audio` 由 FastAPI 直接提供；SPA 路由回退到 `index.html` |

当前数据库基线（2026-11-21 查询）：`users=2`、`words=932`、`login_logs=14`、`audit_logs=3`。体量很小，但方案按未来 100–2000 日活访客做估算。

### 2.2 当前导航与角色

| 位置 | 事实 |
|---|---|
| `frontend/src/App.vue:7-16` | 顶部导航：单词学习、词典、翻译练习、我的作业、我的课表、复习本、练习历史、文件下载、教学管理、管理后台 |
| `frontend/src/App.vue:28-31` | 用户菜单：修改密码、我的课表、教学管理、管理后台、退出登录 |
| `frontend/src/router/index.js:14-20` | `/teacher`、`/teacher/schedule`、`/teacher/audit` 为 staff；`/admin`、`/admin/accounts`、`/admin/settings` 为 admin |
| `frontend/src/components/StaffTabs.vue:3-5` | 教学管理页内页签：学生 / 排课 / 审计 |
| `frontend/src/views/Audit.vue:2-23` | 审计页当前挂在 `StaffTabs` 下；页内再分「操作日志 / 登录日志」，登录日志仅管理员可见 |
| `frontend/src/components/AdminTabs.vue` | 后台页内页签：词库 / 账号 / 系统设置 |
| `frontend/src/router/index.js:5-6,13` | `/`、`/dict`、`/files` 是公开页面，游客可访问 |
| `backend/app/routers/dict.py:2` | 词典接口公开，游客可查 |
| `backend/app/routers/words.py:44-56` | 词库列表使用 `get_optional_user`，游客可读 |
| `backend/app/routers/files.py:110-126` | 文件/目录列表公开可读；写操作要求管理员 |
| `backend/app/deps.py:13-39` | `get_optional_user()` 校验会话；`require_staff` / `require_admin` 是现有权限依赖 |

### 2.3 游客可访问的内容

- 页面：`/`（单词学习/搜索）、`/dict`（词典）、`/files`（文件下载）、`/login`。
- 接口：`GET /api/words`、`/api/words/sources`、`/api/dict/lookup|search|suggest|stats`、`GET /api/files`、`GET /api/files/dirs` 等公开只读接口。
- 静态资源：`/assets/*`（哈希文件名，长期缓存）、`/audio/*`（单词/例句音频，7 天缓存）。
- 注意：SPA 页面切换是前端路由，服务端只会看到首次加载的文档请求；后续页面切换不会产生新的文档请求。若只靠服务端中间件，游客在站内点来点去只会留下入口页和公开 API 访问，不会逐页记录。这是本方案明确接受的限制（见 §3.10）。

---

## 3. 游客访问日志设计

### 3.1 目标

- 能回答：**有多少游客、从哪里来、看了哪些公开区域、遇到哪些错误**。
- 不影响接口响应时间，不影响现有登录/审计逻辑。
- 不记录敏感内容（搜索词、请求体、完整 URL query）。
- 对游客 IP 做最小化留存。
- 与现有 `login_logs` / `audit_logs` 解耦，可独立开启/关闭和清理。

### 3.2 记录范围

**记录：**

| 类型 | 示例 | 说明 |
|---|---|---|
| 公开页面文档请求 | `GET /`、`GET /dict`、`GET /files`、`GET /login` | 记录入口页；未知路径回退 `index.html` 时按 `page:<path>` 记录 |
| 公开词库读取 | `GET /api/words`、`GET /api/words/sources` | 只记路由与次数，不记搜索词 |
| 公开词典读取 | `GET /api/dict/lookup`、`search`、`suggest`、`stats` | 不记 `word` / `q` 参数 |
| 公开文件浏览 | `GET /api/files`、`GET /api/files/dirs` | 不记文件名筛选参数 |
| 公开读接口的错误 | 上述接口的 4xx/5xx | 按状态码聚合，保留次数与首末时间 |

**不记录：**

- `/assets/*`、`/audio/*`、favicon、图片等静态资源。
- `OPTIONS`、`HEAD`、健康检查、预检请求。
- 已登录用户的请求（本轮只做游客；表结构预留 `user_id`，后续可扩展）。
- 任何 `POST/PUT/PATCH/DELETE` 请求。
- 请求体、原始 query string、完整 `Referer` URL（只保留 host）。
- 音频播放、TTS 生成、词典音频等大流量资源请求。

**实现方式**：中间件维护一个**公开只读路由白名单**（按 `request.scope["route"].path` 或路由名匹配），不在白名单内直接跳过。这样不会因为新增后台接口而误记。

### 3.3 游客判定

优先级从低到高：

1. 请求没有 `vocab_session` Cookie → 判定为游客。
2. 有 Cookie，但本次请求经过 `get_optional_user` 且解析结果为 `None` → 也是游客。
3. 有 Cookie 且解析出用户 → 跳过，不记访客日志。

为了不在中间件里为每个请求查一次 `auth_tokens`，第一版采用**保守判定**：

- 无 Cookie：记。
- 有 Cookie：默认视为已登录，跳过。
- 例外：公开接口如果已经通过 `get_optional_user` 解析出 `None`，可在 `request.state.is_guest = True`，中间件优先使用该标记。

**已知缺口**：带着过期/失效 Cookie 的游客不会被记录。实际影响很小（正常退出会清 Cookie），文档中明确写出；后续可在中间件加 60 秒 TTL 的 token 校验缓存来补齐。

### 3.4 访客身份与去重

不设置新的跟踪 Cookie，避免隐私与同意成本。使用**按天加盐哈希**：

```text
visitor_key = sha256(ip + "\n" + user_agent + "\n" + stat_date + "\n" + salt)[:32]
```

- `salt` 来自环境变量 `VOCAB_ACCESS_LOG_SALT`；未配置时启动生成一次随机值并写日志提示（重启会换盐，历史聚合不跨天，影响可接受）。
- 同一天、同 IP、同 UA 视为同一访客；同一 NAT 后的多个用户会被合并，这是可接受的估算误差。
- 不保存原始访客标识，只保存 `visitor_key` 哈希。

**去重维度**：`(stat_date, visitor_key, route_key, status_code)`。
同一游客同一天同一路由同一状态码只保留一行，累加 `hit_count`，更新 `first_at` / `last_at` / `duration_sum`。这样 10 次刷新只产生 1 行，而不是 10 行。

### 3.5 表设计（新增 `access_logs`）

```text
access_logs
  id            BIGINT PK
  stat_date     CHAR(10)       -- Asia/Shanghai 日期，YYYY-MM-DD
  visitor_key   CHAR(32)       -- 按天加盐哈希，不存原始身份
  user_id       INT NULL       -- 预留；本轮游客恒为 NULL
  route_key     VARCHAR(64)    -- page:/dict、api:dict.search
  method        VARCHAR(8)
  path          VARCHAR(255)   -- 实际路径，不含 query
  referer_host  VARCHAR(128)   -- 只存 host
  status_code   SMALLINT
  hit_count     INT DEFAULT 1
  duration_sum  INT DEFAULT 0  -- 毫秒累加，查询时算平均
  first_at      VARCHAR(32)
  last_at       VARCHAR(32)
  ip            VARCHAR(45)    -- 写入时已脱敏
  user_agent    VARCHAR(255)
  device_type   VARCHAR(16)
  is_bot        TINYINT DEFAULT 0
  last_request_id VARCHAR(36)  -- 仅用于错误排查，覆盖为最后一次
  created_at    VARCHAR(32)

索引：
  UNIQUE (stat_date, visitor_key, route_key, status_code)
  INDEX (stat_date, route_key)
  INDEX (stat_date, status_code)
  INDEX (visitor_key, stat_date)
```

字段取舍：

- 不存 `query`、`body`、完整 `Referer`；词典搜索词不入库。
- `path` 仅用于展示，不参与唯一键；唯一键用归一化的 `route_key`，避免 `/history/123`、`/history/456` 产生大量行。
- `duration_sum` 而不是 `duration_ms`，便于聚合后算平均。
- `ip` 写入时直接 `mask_ip()`；访客日志不提供完整 IP，管理员也只看脱敏值。
- `user_id` 预留，但本轮不写；后续若要记录登录用户页面访问，不需要改表。

### 3.6 写入方式：异步、批量、不阻塞响应

**请求路径只做入队，不碰数据库。**

```text
请求 → 中间件判定（白名单/游客/排除静态）→ 组装事件 → 放入有界队列 → 继续响应
                                                   ↓
                                 后台单线程，每 2 秒或每 200 条批量落库
                                                   ↓
                             MySQL INSERT ... ON DUPLICATE KEY UPDATE 聚合
```

- 队列容量 5,000；满了直接丢弃并累加 `dropped` 计数（写标准错误日志），绝不阻塞请求。
- 后台线程使用独立 SQLAlchemy Session；落库失败只记录告警并丢弃本批，不重试到拖垮服务。
- FastAPI 关闭时 flush 一次，减少丢数。
- 单条事件入队开销远小于 1ms；数据库写入完全离开请求链路。
- 多 worker 部署时每个进程一个队列/线程；数据库 upsert 负责合并冲突。
- MySQL 用 `ON DUPLICATE KEY UPDATE`；若还需兼容 SQLite，再走「先查后更新」降级分支（本项目现网是 MySQL，不为此增加复杂度）。

**为什么不直接用 `BackgroundTasks`**：每个请求起一个后台任务会产生大量短连接和并发写，反而更慢；单线程批量写更适合这种低价值、高数量的日志。

### 3.7 体量估算

假设：

- 每个游客会话产生 4–8 个被记录的路由（入口页 + 词库/词典/文件读取）。
- 聚合后每个「访客 × 路由 × 状态码 × 天」1 行。
- 单行约 200–300 字节（含索引约 350 字节）。

| 每日游客会话 | 聚合行/天 | 90 天行数 | 约占用 |
|---|---|---|---|
| 100 | 400–800 | 3.6 万–7.2 万 | 13–25 MB |
| 500 | 2,000–4,000 | 18 万–36 万 | 65–125 MB |
| 2,000 | 8,000–16,000 | 72 万–144 万 | 250–500 MB |

对比：如果**不聚合**、每个请求一行，按每会话 15 个请求估算：

| 每日游客会话 | 原始行/天 | 90 天行数 | 约占用 |
|---|---|---|---|
| 100 | 1,500 | 13.5 万 | 45–70 MB |
| 500 | 7,500 | 67.5 万 | 230–350 MB |
| 2,000 | 30,000 | 270 万 | 900 MB–1.4 GB |

结论：聚合后即使 2,000 日访客也控制在 500 MB 以内，且查询只需扫索引；不聚合虽然也能跑，但没有必要为游客页面浏览付出 3–5 倍存储。

### 3.8 保留期与脱敏

| 项目 | 规则 |
|---|---|
| 保留期 | 默认 **90 天**；`access_logs.stat_date` 早于 90 天由清理脚本删除 |
| 清理方式 | 扩展 `cleanup_audit_logs.py`，新增 `--access-days 90`，按批删除，支持 `--dry-run` |
| IP | **写入即脱敏**（IPv4 /24、IPv6 /48），不存完整游客 IP |
| 访客标识 | 按天加盐哈希，90 天后随行删除 |
| UA | 截断 255 字符；用于设备/爬虫分类 |
| 搜索词/请求体 | 不记录 |
| 爬虫 | 通过 UA 识别 `bot/crawler/spider/headless/python-requests` 等，标 `is_bot=1`，默认统计排除，可在页面勾选查看 |
| 开关 | `VOCAB_ACCESS_LOG_ENABLED=1` 默认开启；设为 `0` 后中间件直接跳过，不建队列 |

与现有策略的差异：`login_logs` / `audit_logs` 保留完整 IP（管理员 90 天内可见，之后动态脱敏），因为它们是安全追责日志；`access_logs` 是流量日志，直接存脱敏 IP，管理员也不看完整值。两套策略并存，互不影响。

### 3.9 分表还是合并

**结论：新增独立 `access_logs`，不并入 `audit_logs`。**

| 维度 | 独立表 | 并入 `audit_logs` |
|---|---|---|
| 语义 | 游客流量 | 关键操作/安全审计 |
| 体量 | 高（按访问量） | 低（按业务动作） |
| 保留期 | 90 天 | 730 天 |
| 查询 | 路由/状态码/设备 | actor/action/target |
| 教师可见性 | 不可见 | 可见自己+名下学生 |
| 导出 | 管理员，可选 | 管理员导出全部审计 |
| 迁移风险 | 只新增表，不改旧表 | 旧表膨胀、索引变重、审计查询变慢 |

合并的额外问题：`audit_logs.actor_id` 对游客为空，教师范围查询里会出现大量无主行；`action` 会变成 `guest.page_view` 这类伪动作，污染动作下拉和统计。独立表是更干净的选择。

### 3.10 查询接口与页面

- `GET /api/admin/access-logs`：管理员专用。
  - 参数：`from`、`to`（最多 90 天）、`route`、`status`、`device`、`include_bots`、`cursor`、`limit`（默认 50，最大 200）。
  - 返回：聚合行 + `next_cursor`。
- `GET /api/admin/access-logs/routes`：返回可筛选的路由列表（可选，供下拉）。
- 不做导出（本轮）；不做图表；不做实时刷新。
- 教师/学生/游客调用返回 403 或路由守卫拦截。

**已知限制（必须在文档和页面上说明）：**

1. SPA 站内路由切换不产生服务端请求，访客日志只能覆盖入口页 + 公开 API 访问；不能精确等于「页面浏览量」。
2. 同一 NAT/同一 UA 的多个游客会合并为一个 `visitor_key`。
3. 带失效 Cookie 的游客可能漏记。
4. 如果要精确到每次前端路由切换，需要后续加一个前端 beacon（`router.afterEach` → `POST /api/access/page-view`），本轮不做。

---

## 4. 顶部入口改名

| 位置 | 现在 | 改为 |
|---|---|---|
| `frontend/src/App.vue:16` | 管理后台 | 后台管理 |
| `frontend/src/App.vue:30` | 管理后台 | 后台管理 |
| 页内 kicker（可选） | `ADMIN · ...` | 保持或改 `BACKEND · ...`，不影响功能 |

改动量：2 行文案。路由 `/admin/*` 不变（若采用方案 A，另见 §6）。

---

## 5. 日志页独立

### 5.1 页面结构

新增/改造 `frontend/src/views/Logs.vue`（可由 `Audit.vue` 改造，保留现有表格与筛选逻辑）：

```text
AUDIT · LOGS
日志
操作留痕、登录记录与游客访问，只追加不修改

[ 操作日志 ] [ 登录日志 ] [ 访客日志 ]     ← 按角色显示
[日期范围] [动作] [学生] [结果] [设备] [包含爬虫]

表格 / 加载更多
```

- 路由：`/logs`，`meta: { requiresAuth: true, requiresStaff: true }`。
- 页签：
  - 操作日志：管理员全部；教师只看自己 + 名下学生。
  - 登录日志：仅管理员。
  - 访客日志：仅管理员。
- 旧 `/teacher/audit` → `redirect: '/logs'`，保留书签。
- `StaffTabs.vue` 移除「审计」页签，教学管理只剩「学生 / 排课」。
- `Audit.vue` 移除 `StaffTabs`，不再依赖教学管理页签。
- 导出：本轮保持管理员导出操作日志；教师不提供导出（避免越权导出学生数据）。

### 5.2 角色范围

| 能力 | 管理员 | 教师 | 学生 | 游客 |
|---|---|---|---|---|
| 进入 `/logs` | ✓ | ✓ | ✗（守卫回 `/`） | ✗（跳登录） |
| 操作日志 | 全部 | 自己 + 名下学生 | ✗ | ✗ |
| 登录日志 | 全部 | ✗ | ✗ | ✗ |
| 访客日志 | 全部（脱敏 IP） | ✗ | ✗ | ✗ |
| 导出 CSV | 操作日志 | ✗ | ✗ | ✗ |
| IP 展示 | 登录/操作 90 天内完整，之后脱敏；访客始终脱敏 | 始终脱敏 | — | — |

教师范围沿用现有 `_query_audit` 逻辑（`backend/app/routers/audit.py:162-167`），不新增权限模型。

### 5.3 改动面

| 文件 | 改动 | 量 |
|---|---|---|
| `frontend/src/views/Logs.vue`（由 `Audit.vue` 改造） | 去掉 `StaffTabs`；增加访客页签与访客表格；按角色控制页签 | 中，约 100–150 行 |
| `frontend/src/router/index.js` | 新增 `/logs`；`/teacher/audit` 重定向 | +3 行 |
| `frontend/src/components/StaffTabs.vue` | 删除「审计」 | −1 行 |
| `frontend/src/App.vue` | 新增「日志」入口（staff） | +1 行 |
| `frontend/src/api/index.js` | 新增访客日志接口 | +10 行 |
| `backend/app/routers/audit.py` | 新增 `/api/admin/access-logs` | +60–80 行 |
| `backend/app/models.py` | 新增 `AccessLog` | +30 行 |
| `backend/app/services/access_log.py` | 新增中间件/队列/聚合/脱敏 | 新增 150–200 行 |
| `backend/app/main.py` | 注册中间件 | +2 行 |
| `backend/app/config.py` | 开关、保留期、盐 | +8 行 |
| `backend/scripts/cleanup_audit_logs.py` | 增加 access-days 清理 | +10 行 |

---

## 6. 后台信息架构：三个方案

### 6.0 当前结构的问题

- `AdminTabs` 把「词库」和「账号 / 系统设置」并列，词库是高频内容工具，账号/设置是低频管理工具，放在同一个「后台」里语义不一致。
- 「审计」被塞进教学管理，教师每次看日志都要先进入教学管理，再切页签；管理员看全量审计也要走教师端路径。
- 顶部「管理后台」既有词库，又有账号/设置，用户无法从名字判断里面有什么。

### 6.1 方案 A（推荐）：扁平分区

**结构：**

```text
顶部导航（管理员）
单词学习 · 词典 · 翻译练习 · 复习本 · 练习历史 · 文件下载
词库管理 · 教学管理 · 日志 · 后台管理

词库管理   /vocab            管理员  单词 CRUD、PDF 导入、补例句、补词根
教学管理   /teacher          员工    学生 / 排课（审计已移出）
日志       /logs             员工    操作 / 登录 / 访客（按角色）
后台管理   /admin/accounts   管理员  账号
           /admin/settings   管理员  系统设置
```

**路由与守卫：**

| 路由 | 组件 | 权限 | 说明 |
|---|---|---|---|
| `/vocab` | `Admin.vue` | admin | 词库管理新地址 |
| `/admin` | redirect `/vocab` | admin | 兼容旧书签 |
| `/admin/accounts` | `AdminAccounts.vue` | admin | 后台默认页 |
| `/admin/settings` | `Settings.vue` | admin | 不变 |
| `/logs` | `Logs.vue` | staff | 管理员/教师共用 |
| `/teacher/audit` | redirect `/logs` | staff | 兼容旧书签 |

- `AdminTabs.vue` 改为 `BackendTabs.vue`，只有「账号 / 系统设置」两个页签；`Admin.vue` 不再使用它。
- 顶部「后台管理」指向 `/admin/accounts`；「词库管理」指向 `/vocab`。
- 管理员也是 staff，所以同时看到「教学管理」和「日志」；教师只看「教学管理 / 日志」；学生/游客没有这三项。

**角色可见性：**

| 角色 | 词库管理 | 教学管理 | 日志 | 后台管理 |
|---|---|---|---|---|
| 管理员 | ✓ | ✓ | ✓ | ✓ |
| 教师 | ✗ | ✓ | ✓ | ✗ |
| 学生 | ✗ | ✗ | ✗ | ✗ |
| 游客 | ✗ | ✗ | ✗ | ✗ |

**改动面：**

- 前端 9–10 个文件：`App.vue`、`router/index.js`、`Admin.vue`、`AdminAccounts.vue`、`Settings.vue`、`AdminTabs.vue`（改名/删页签）、`Audit.vue`（改 `Logs.vue`）、`StaffTabs.vue`、`api/index.js`。
- 后端 5–7 个文件：`models.py`、`services/audit.py` 或新增 `services/access_log.py`、`main.py`、`routers/audit.py`、`config.py`、`scripts/cleanup_audit_logs.py`。
- 需要改路由与守卫；权限依赖复用现有 `require_staff` / `require_admin`，不新增角色。

**优点：**

- 语义最清楚：词库是内容工具，后台是账号/设置，日志是跨角色审计。
- 日志只有一个入口、一个页面，不存在管理员/教师两套重复页面。
- 教师看不到「后台管理」，不会误入账号/设置。
- 旧 URL 可重定向，迁移成本可控。

**缺点：**

- 管理员顶部有 10 项，窄屏可能换行；需要检查 `App.vue` 的 nav 换行/横向滚动。
- `/admin` 从「词库」变为「后台前缀」，需要一条重定向说明。
- `AdminTabs` 改名/删页签会让相关文件都有小改动。

**迁移成本：中。** 主要是路由重定向 + 组件拆分 + 日志页增强，无数据迁移；需要后端重启。

### 6.2 方案 B：后台聚合（账号 / 设置 / 日志）+ 词库独立

**结构：**

```text
顶部导航（管理员）
... 文件下载 · 词库管理 · 教学管理 · 后台管理

后台管理
├── 账号      /admin/accounts
├── 系统设置  /admin/settings
└── 日志      /logs（或 /admin/logs）
```

- 词库管理独立顶级入口。
- 日志作为后台第三个页签。
- 教师需要日志时，有两种做法：
  - **B1**：教师也能看到「后台管理」，但只显示「日志」页签；账号/设置隐藏。
  - **B2**：教师单独一个顶级「日志」入口；管理员既可从后台页签进入，也可从顶级入口进入 → 同一页面两个入口。

**角色可见性：**

| 角色 | 词库管理 | 教学管理 | 后台管理 | 日志 |
|---|---|---|---|---|
| 管理员 | ✓ | ✓ | ✓（账号/设置/日志） | 后台页签 |
| 教师 | ✗ | ✓ | ✓（仅日志，B1） | 或顶级入口（B2） |
| 学生/游客 | ✗ | ✗ | ✗ | ✗ |

**优点：**

- 管理员顶级入口少（3 个管理项）。
- 日志和管理工具放在一起，符合「后台」的常规认知。

**缺点：**

- B1 让教师进入一个叫「后台管理」的页面，语义别扭；且页签需要按角色过滤，权限逻辑比 A 复杂。
- B2 同一日志页有两个入口，导航重复，用户会问「到底从哪进」。
- 若未来后台再加功能，教师可见的「后台」范围会越来越难解释。

**迁移成本：中高。** 路由/守卫改动与 A 接近，但多出角色过滤页签或重复入口的处理，测试面更大。

**结论：不推荐。**

### 6.3 方案 C：分组下拉导航

**结构（两种分组方式，任选其一）：**

```text
方式 C1：一个「管理」下拉（staff）
单词学习 · 词典 · 翻译练习 · 复习本 · 练习历史 · 文件下载 · 管理 ▾
管理 ▾
├── 词库管理   （管理员）
├── 账号管理   （管理员）
├── 系统设置   （管理员）
├── 教学管理   （员工）
└── 日志       （员工）

方式 C2：两个下拉 + 词库顶级
单词学习 · 词典 · 翻译练习 · 复习本 · 练习历史 · 文件下载 · 词库管理 · 教学 ▾ · 后台 ▾
教学 ▾：教学管理、日志
后台 ▾：账号管理、系统设置
```

- 路由与方案 A 相同（`/vocab`、`/admin/*`、`/logs`）。
- 新增一个导航下拉组件（可复用 Element Plus `el-dropdown`，App.vue 已在用户菜单使用）。
- 按角色生成菜单项，当前路由高亮父级。

**角色可见性：**

| 角色 | 管理菜单 | 菜单项 |
|---|---|---|
| 管理员 | ✓ | 词库、账号、设置、教学、日志 |
| 教师 | ✓（教学菜单） | 教学管理、日志 |
| 学生/游客 | ✗ | — |

**优点：**

- 顶部始终紧凑，不会因为后台功能增加而膨胀。
- 按角色分组，长期扩展性最好。
- 移动端更好处理，不需要横向塞 10 项。

**缺点：**

- 新增导航交互，改动比 A 多；下拉在移动端/键盘操作/高亮状态上需要额外测试。
- 管理入口被折叠，发现性略低。
- 与现有「扁平顶部导航」的习惯不同，需要用户适应。

**迁移成本：中。** 路由/守卫与 A 相同；前端多一个导航组件和 App.vue 结构调整，后端相同。

### 6.4 方案对比

| 维度 | A 扁平分区 | B 后台聚合 | C 分组下拉 |
|---|---|---|---|
| 管理员顶级管理项 | 4（词库/教学/日志/后台） | 3（词库/教学/后台） | 1–2 个下拉 |
| 教师日志入口 | 顶级「日志」 | 后台内（B1）或重复（B2） | 教学菜单内 |
| 日志入口唯一性 | ✓ | B1 唯一但语义差；B2 重复 | ✓ |
| 权限复杂度 | 低 | 中高 | 中 |
| 前端改动文件 | 9–10 | 9–11 | 10–12 |
| 路由/守卫 | 需改 | 需改 | 需改 |
| 旧链接兼容 | 可重定向 | 可重定向 | 可重定向 |
| 窄屏风险 | 中（10 项） | 低 | 低 |
| 长期扩展 | 中 | 低 | 高 |
| 推荐度 | **高** | 低 | 中高（后台功能会增长时） |

**推荐：方案 A。** 如果确认未来还会有更多后台模块（如公告、导出中心、监控），再选 C；B 不建议。

---

## 7. 三种角色的导航差异（按方案 A）

| 导航项 | 管理员 | 教师 | 学生 | 游客 |
|---|---|---|---|---|
| 单词学习 `/` | ✓ | ✓ | ✓ | ✓ |
| 词典 `/dict` | ✓ | ✓ | ✓ | ✓ |
| 文件下载 `/files` | ✓ | ✓ | ✓ | ✓ |
| 翻译练习 `/quiz` | ✓ | ✓ | ✓ | ✗ |
| 我的作业 `/assignments` | ✗ | ✗ | ✓ | ✗ |
| 我的课表 `/schedule` | ✗ | ✗ | ✓ | ✗ |
| 复习本 `/marks` | ✓ | ✓ | ✓ | ✗ |
| 练习历史 `/history` | ✓ | ✓ | ✓ | ✗ |
| 词库管理 `/vocab` | ✓ | ✗ | ✗ | ✗ |
| 教学管理 `/teacher` | ✓ | ✓ | ✗ | ✗ |
| 日志 `/logs` | ✓ | ✓ | ✗ | ✗ |
| 后台管理 `/admin/accounts` | ✓ | ✗ | ✗ | ✗ |

- 管理员是 staff，因此同时看到「教学管理」；这是现状，保持不变。
- 教师看不到「词库管理 / 后台管理」；学生、游客看不到三个管理入口。
- 直接访问无权限路由：已登录回 `/`，未登录跳 `/login?redirect=...`（现有守卫逻辑不变）。

---

## 8. 综合改动清单与工作量

| 模块 | 文件 | 改动 | 预计量 |
|---|---|---|---|
| 访问日志表 | `backend/app/models.py` | 新增 `AccessLog` 模型与索引 | +30 行 |
| 访问日志服务 | `backend/app/services/access_log.py` | 新增：白名单、游客判定、访客哈希、队列、批量 upsert、爬虫识别 | 新增 150–200 行 |
| 应用注册 | `backend/app/main.py` | 注册中间件、启动/停止 flush | +5 行 |
| 配置 | `backend/app/config.py` | 开关、保留天数、盐、批量大小 | +8 行 |
| 查询接口 | `backend/app/routers/audit.py` | `/api/admin/access-logs`、路由列表 | +70 行 |
| 清理脚本 | `backend/scripts/cleanup_audit_logs.py` | `--access-days`，按批删除 | +10 行 |
| 日志页 | `frontend/src/views/Logs.vue` | 由 `Audit.vue` 改造，增加访客页签 | +100–150 行 |
| 路由 | `frontend/src/router/index.js` | `/vocab`、`/logs`、两条 redirect | +6 行 |
| 导航 | `frontend/src/App.vue` | 改名、增加词库/日志入口、调整激活判断 | +5/−2 行 |
| 后台页签 | `frontend/src/components/AdminTabs.vue` | 改为账号/设置两页签（可改名 `BackendTabs`） | ±10 行 |
| 词库页 | `frontend/src/views/Admin.vue` | 移除 `AdminTabs` | −2 行 |
| 账号/设置 | `AdminAccounts.vue` / `Settings.vue` | 使用新页签 | 各 ±2 行 |
| 教学页签 | `frontend/src/components/StaffTabs.vue` | 移除「审计」 | −1 行 |
| API | `frontend/src/api/index.js` | 新增访客日志查询 | +10 行 |
| 文档 | `README.md` | 访问日志开关、保留期、清理命令 | +15 行 |

**总计：后端 6 个文件（含 1 个新服务），前端 8–9 个文件；新增 1 张表；不改现有日志表；无新依赖。**

改动量评级：**M–L**（游客日志服务是主要工作量；IA 拆分本身是 S/M）。

---

## 9. 实施顺序与验证

### 9.1 实施顺序

1. **后端表与服务**：`AccessLog` 模型 + 访问日志服务 + 中间件 + 配置 + 清理脚本。
2. **后端接口**：`/api/admin/access-logs`，补权限测试。
3. **前端日志页**：`Audit.vue` → `Logs.vue`，增加访客页签；保留操作/登录日志原逻辑。
4. **路由与导航**：新增 `/vocab`、`/logs`、重定向；`App.vue` 改名与入口；`StaffTabs` 去审计；`AdminTabs` 去词库。
5. **数据库初始化**：执行 `python scripts/init_db.py` 创建 `access_logs`（幂等，不改旧表）。
6. **构建前端**并同步 `backend/dist`。
7. **重启 8000**（后端代码变化必须重启；重启前需用户确认）。
8. **验证**（见下），确认后按主题提交推送。

### 9.2 验证要点

| # | 场景 | 期望 |
|---|---|---|
| 1 | 游客访问 `/`、`/dict`、`/files` | `access_logs` 出现聚合行；同一路由刷新多次只增 `hit_count` |
| 2 | 静态资源与音频 | 不产生 `access_logs` 行 |
| 3 | 词典查询词 | 日志中不出现搜索词/query |
| 4 | 已登录用户访问公开页 | 不写入游客日志 |
| 5 | 管理员日志页 | 操作/登录/访客三个页签；访客 IP 为脱敏值 |
| 6 | 教师日志页 | 只有操作日志；只看到自己+名下学生；访客/登录接口 403 |
| 7 | 学生/游客访问 `/logs` | 学生回 `/`；游客跳登录 |
| 8 | 旧链接 | `/teacher/audit` → `/logs`；`/admin` → `/vocab`；`/admin/settings` 不变 |
| 9 | 导航 | 管理员看到词库/教学/日志/后台；教师看到教学/日志；学生/游客无管理项 |
| 10 | 性能 | 对比开启/关闭访问日志的接口耗时，无明显差异；队列满时丢弃不影响响应 |
| 11 | 清理 | `cleanup_audit_logs.py --access-days 90 --dry-run` 统计正确 |
| 12 | 迁移 | 重复执行 `init_db.py` 不报错；现有 `login_logs` / `audit_logs` 数据不变 |

**部署提醒**：本轮包含后端代码与新建表，不能只同步静态文件；需要先 `init_db.py`，再重启 8000。重启前我会单独说明并等待确认。

---

## 10. 待用户拍板

| # | 决策 | 选项 | 推荐 |
|---|---|---|---|
| D1 | 后台信息架构 | A 扁平分区 / B 后台聚合 / C 分组下拉 | **A** |
| D2 | 词库地址与旧 `/admin` | 新 `/vocab`，`/admin` → `/vocab` / 保持 `/admin` 为词库 | **新 `/vocab` + 重定向** |
| D3 | 日志页入口 | 顶级 `/logs`，管理员+教师共用 / 后台内页签 + 教师另设入口 | **顶级 `/logs`** |
| D4 | 游客日志记录粒度 | 按天聚合（访客×路由×状态） / 每请求一行 | **按天聚合** |
| D5 | 游客身份 | 按天加盐哈希（无 Cookie） / 匿名 Cookie | **按天哈希** |
| D6 | 游客日志保留与 IP | 90 天、写入即脱敏 / 30 天原始 IP、查询脱敏 | **90 天、写入即脱敏** |
| D7 | 教师日志范围 | 仅自己+名下学生的操作日志 / 再加上名下学生登录日志 | **仅操作日志** |

补充确认项：

- 访客日志是否默认开启？（推荐：`VOCAB_ACCESS_LOG_ENABLED=1` 默认开启，可随时关闭）
- 是否需要访客日志导出 CSV？（推荐：本轮不做，先看实际使用）
- 是否接受「SPA 站内切换不逐页记录」这一限制？（推荐：接受；后续需要再加前端 beacon）

---

## 11. 明确不做

- 不记录静态资源、音频、请求体、搜索词、完整 query。
- 不记录已登录用户的页面访问（表结构预留，后续再议）。
- 不把访客日志并入 `login_logs` / `audit_logs`。
- 不引入 Redis、Celery、消息队列或新的日志框架。
- 不为游客日志做实时大屏、图表、导出（本轮只做查询表格）。
- 不改现有登录/审计的保留期、IP 脱敏规则和教师范围逻辑。
- 不做前端路由 beacon（本轮接受入口页 + 公开 API 的近似统计）。
