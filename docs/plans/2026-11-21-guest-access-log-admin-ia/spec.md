# Spec：游客访问日志与后台信息架构调整

- 日期：2026-11-21
- 状态：已获用户批准（D1–D7 取推荐值），进入实施
- 依据：`docs/plans/2026-11-21-guest-access-log-and-admin-ia-design.md`

## 1. 目标

1. 新增游客访问日志：仅记录未登录访客对公开页面与公开只读接口的访问，按「日期 × 访客 × 路由 × 状态码」聚合，异步批量入库，IP 写入即脱敏，默认保留 90 天、默认开启。
2. 顶部入口「管理后台」改名「后台管理」。
3. 日志从教学管理中独立，新增顶级 `/logs`，管理员与教师共用、按角色显示页签与数据范围。
4. 后台分区：词库独立为 `/vocab`；后台管理只保留账号与系统设置；旧地址重定向。

## 2. 已确认决策

| # | 决策 | 取值 |
|---|---|---|
| D1 | 信息架构 | A 扁平分区 |
| D2 | 词库地址 | 新 `/vocab`，`/admin` → `/vocab` |
| D3 | 日志入口 | 顶级 `/logs`，管理员 + 教师 |
| D4 | 游客日志粒度 | 按天聚合 |
| D5 | 游客身份 | 按天加盐哈希，无 Cookie |
| D6 | 保留与 IP | 90 天，写入即脱敏 |
| D7 | 教师日志范围 | 仅自己 + 名下学生的操作日志 |

补充：访客日志默认开启；本轮不做 CSV 导出；接受入口页 + 公开 API 的近似统计口径。

## 3. 后端改动

### 3.1 `backend/app/models.py`
新增 `AccessLog`（表 `access_logs`），字段：`id`、`stat_date CHAR(10)`、`visitor_key CHAR(32)`、`user_id`（可空，预留）、`route_key VARCHAR(64)`、`method VARCHAR(8)`、`path VARCHAR(255)`、`referer_host VARCHAR(128)`、`status_code SMALLINT`、`hit_count INT`、`duration_sum INT`、`first_at VARCHAR(32)`、`last_at VARCHAR(32)`、`ip VARCHAR(45)`、`user_agent VARCHAR(255)`、`device_type VARCHAR(16)`、`is_bot TINYINT`、`last_request_id VARCHAR(36)`、`created_at VARCHAR(32)`。
唯一键 `(stat_date, visitor_key, route_key, status_code)`；索引 `(stat_date, route_key)`、`(stat_date, status_code)`、`(visitor_key, stat_date)`。不改动现有日志表。

### 3.2 `backend/app/config.py`
新增：`ACCESS_LOG_ENABLED`（`VOCAB_ACCESS_LOG_ENABLED`，默认 1）、`ACCESS_LOG_SALT`、`ACCESS_LOG_RETENTION_DAYS`（90）、`ACCESS_LOG_QUEUE_SIZE`（5000）、`ACCESS_LOG_BATCH_SIZE`（200）、`ACCESS_LOG_FLUSH_SECONDS`（2）。

### 3.3 `backend/app/services/access_log.py`（新增）
- 公开页面白名单：`/`、`/index.html`、`/dict`、`/files`、`/login`；未知非静态路径按 `page:<path>` 记录。
- 公开只读接口白名单：`/api/words`、`/api/words/sources`、`/api/dict/lookup|search|suggest|stats`、`/api/files`、`/api/files/dirs`，映射为 `api:*` route_key。
- 跳过：非 GET、`/assets/*`、`/audio/*`、带扩展名的静态文件、非白名单接口、带有效会话 Cookie 的请求。
- 访客判定：无 Cookie 记为游客；`deps.get_optional_user` 解析失败时置 `request.state.is_guest = True`，中间件优先采用。
- `visitor_key = sha256(ip + UA + stat_date + salt)[:32]`；IP 用 `services.audit.mask_ip` 后入库；UA 截断 255；不记录 query/body/完整 Referer。
- 有界队列 5000，后台单线程每 2 秒或每 200 条批量落库；库内按唯一键 upsert 累加 `hit_count`、`duration_sum`，更新 `last_at`、`first_at`（取最早）、`last_request_id`。队列满丢弃并计数，不阻塞请求。
- 爬虫识别（UA 含 bot/crawler/spider/headless/python-requests 等）标 `is_bot=1`。

### 3.4 `backend/app/deps.py`
`get_optional_user` 增加 `Request` 参数，Cookie 无效/过期/用户不可用时置 `request.state.is_guest = True`。

### 3.5 `backend/app/main.py`
注册访问日志中间件（最外层，记录响应状态与耗时），注册 shutdown 事件 flush 队列。

### 3.6 `backend/app/routers/audit.py`
新增 `GET /api/admin/access-logs`（`from`/`to` ≤ 90 天，`route`、`status`、`device`、`include_bots`、`cursor`、`limit` 默认 50 最大 200）与 `GET /api/admin/access-logs/routes`（近 90 天去重路由）。仅管理员，返回脱敏 IP、聚合次数与平均耗时。

### 3.7 `backend/scripts/cleanup_audit_logs.py`
新增 `--access-days`（默认 90），按 `stat_date` 分批删除，支持 `--dry-run`。

### 3.8 `README.md`
补充访问日志开关、保留期与清理命令。

## 4. 前端改动

| 文件 | 改动 |
|---|---|
| `frontend/src/views/Logs.vue`（由 `Audit.vue` 改造） | 去掉 `StaffTabs`；页签为操作/登录/访客（后两者仅管理员）；访客表格与筛选；页面注明统计口径与脱敏 |
| `frontend/src/router/index.js` | 新增 `/logs`（staff）；`/teacher/audit` → `/logs`；新增 `/vocab`（admin）；`/admin` → `/vocab` |
| `frontend/src/App.vue` | 「管理后台」→「后台管理」；新增「词库管理」「日志」；后台入口指向 `/admin/accounts`；用户菜单同步 |
| `frontend/src/components/AdminTabs.vue` | 移除「词库」页签，仅账号/系统设置 |
| `frontend/src/components/StaffTabs.vue` | 移除「审计」页签 |
| `frontend/src/views/Admin.vue` | 移除 `AdminTabs` |
| `frontend/src/api/index.js` | 新增 `getAccessLogs`、`getAccessLogRoutes` |

## 5. 实施与验证

1. 先执行 `python scripts/init_db.py` 创建 `access_logs`（幂等）。
2. 构建前端 `npm run build`，同步产物到 `backend/dist`。
3. 重启 8000 前单独告知用户并等待确认。
4. 浏览器验证：三角色导航差异；`/admin` → `/vocab`、`/teacher/audit` → `/logs`；日志三页签与范围；游客访问后访客日志出现脱敏记录。
5. 验证通过后按主题提交推送；提交前核对暂存内容，只提交本轮改动。

## 6. 明确不做

- 不记录静态资源、音频、请求体、搜索词、完整 query。
- 不记录已登录用户页面访问。
- 不合并进 `login_logs` / `audit_logs`。
- 不引入 Redis / Celery / 新日志框架。
- 不做访客日志导出、图表、实时刷新。
- 不改现有登录/审计保留期和教师范围逻辑。
- 不做前端路由 beacon。
