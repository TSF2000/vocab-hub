# Tasks：游客访问日志与后台信息架构调整

- [ ] T1 后端模型：`models.py` 新增 `AccessLog` 与索引/唯一键
- [ ] T2 后端配置：`config.py` 新增开关、盐、队列与保留期
- [ ] T3 访客日志服务：新增 `services/access_log.py`（白名单/游客判定/哈希/队列/批量 upsert/爬虫）
- [ ] T4 接入应用：`deps.py` 标记游客、`main.py` 注册中间件与 shutdown flush
- [ ] T5 查询接口：`routers/audit.py` 新增 `/api/admin/access-logs` 与 `/routes`
- [ ] T6 清理脚本：`scripts/cleanup_audit_logs.py` 增加 `--access-days`
- [ ] T7 初始化数据库：执行 `python scripts/init_db.py`
- [ ] T8 前端日志页：`Audit.vue` → `Logs.vue`，三页签与访客表格
- [ ] T9 前端路由：`/logs`、`/vocab`、`/teacher/audit` → `/logs`、`/admin` → `/vocab`
- [ ] T10 前端导航：`App.vue` 改名与入口、`AdminTabs` 去词库、`StaffTabs` 去审计、`Admin.vue` 去页签、`api/index.js` 新接口
- [ ] T11 文档：`README.md` 补充访问日志说明
- [ ] T12 构建前端并同步 `backend/dist`
- [ ] T13 告知用户并等待确认后重启 8000
- [ ] T14 浏览器验证：角色导航、重定向、日志三页签与范围、游客脱敏记录
- [ ] T15 核对暂存内容，按主题提交推送

## 验收标准

1. 游客访问 `/`、`/dict`、`/files` 后，管理员访客日志出现聚合行，IP 为脱敏值；同一路由重复刷新只累加次数。
2. 静态资源、音频、登录后访问不产生访客日志；日志中无搜索词与 query。
3. 管理员看到操作/登录/访客三页签；教师仅操作日志且只含自己与名下学生；学生访问 `/logs` 回首页，游客跳登录。
4. `/admin` → `/vocab`，`/teacher/audit` → `/logs`，`/admin/settings` 不变。
5. 导航：管理员见词库管理/教学管理/日志/后台管理；教师见教学管理/日志；学生与游客无管理入口。
6. `init_db.py` 可重复执行；现有 `login_logs` / `audit_logs` 数据不变。
