# 异步生成 V1 实施任务

- 对应 Spec：[spec.md](./spec.md)
- 状态：已实施（仅剩 MySQL 迁移与 8000 重启待批准）
- 原则：每完成一组即自测；不提交、不推送；MySQL 迁移与 8000 重启单独审批

## 阶段 A：数据与配置

- [x] A1 `backend/app/models.py` 新增 `GenerationTask`（字段/唯一约束/索引按 Spec 2.1）
- [x] A2 `backend/app/database.py` 新增 `_migrate_generation_tasks` 并接入 `init_db()`
- [x] A3 `backend/app/config.py` 新增 `GENERATION_*` 配置与非法值回落
- [x] A4 临时 SQLite 执行 `init_db.py` 两次，确认建表/索引幂等

## 阶段 B：生成服务改造

- [x] B1 新增 `backend/app/services/model_errors.py`
- [x] B2 `roots.py`：`PROMPT_VERSION`、`fetch_roots_local_strict`、`roots_has_content`；旧函数行为不变
- [x] B3 `examples.py`：`PROMPT_VERSION`、`_lmstudio_pair_once`、`fetch_example_local_once`；旧函数行为不变
- [x] B4 `llm_settings.py`：`is_configured()`；`local_model_status()` 增加 `configured`

## 阶段 C：队列与执行器

- [x] C1 新增 `backend/app/services/generation_queue.py`（入队/批量/领取/心跳/完成/失败重试/回收/取消/序列化/类型状态/熔断）
- [x] C2 新增 `backend/app/services/generation_handlers.py`（roots/examples、单次模型尝试、单句回退、投影）
- [x] C3 新增 `backend/app/services/generation_worker.py`（按类型单线程、心跳、周期回收、start/stop 单例）
- [x] C4 新增 `backend/app/worker.py` 最小入口（不改部署脚本）
- [x] C5 单元级验证：`active_key` 去重、`execution_slot` 单飞、条件领取、fencing、租约回收

## 阶段 D：接口与兼容

- [x] D1 新增 `backend/app/routers/generation.py`（提交/批量/查询/批量查询/状态/重试/取消 + 审计）
- [x] D2 `backend/app/main.py` 注册路由与 inline 执行器 lifespan
- [x] D3 `backend/app/schemas.py` `WordLookupOut.tasks`
- [x] D4 `words.py`：旧接口标 `deprecated=True`；`lookup(provider=local)` 改为同步字段 + 任务
- [x] D5 隔离环境接口冒烟：提交 200ms 内返回、未配置模型返回 skipped、重启后任务仍在 → **汇报 1**

## 阶段 E：前端

- [x] E1 `frontend/src/api/index.js` 新增 generation 接口
- [x] E2 新增 `frontend/src/composables/generationTasks.js`（共享轮询、退避、隐藏暂停、时长上限）
- [x] E3 新增 `frontend/src/components/GenerationStatus.vue`（四态、队列位置、进度、重试、去设置）
- [x] E4 `WordRootsCard.vue` 增加可选状态/重试入参，学生端不变
- [x] E5 `Admin.vue` 接入：词根预览、批量补词根、批量补例句、自动填充
- [x] E6 `WordSearch.vue` 接入：补例句/换一个
- [x] E7 `npm run build` 通过并同步 `frontend/dist` → `backend/dist`
- [x] E8 浏览器验证四态与页面不锁 → **汇报 2**

## 阶段 F：策略验证与收尾

- [x] F1 两个 roots 批量 + 一个 examples 批量：同类型仅一个 running，两类可并行
- [x] F2 单任务优先、跨父任务轮转、10 分钟老化、每管理员 2 个批量上限
- [x] F3 连续 3 次可重试失败熔断 120s，冷却后恢复
- [x] F4 执行中模拟进程退出：30–90s 内释放执行位并续跑，结果不重复
- [x] F5 新增 `backend/scripts/cleanup_generation_tasks.py`（默认 dry-run）
- [x] F6 汇总改动范围与验证结果 → **汇报 3**
- [ ] F7 说明 MySQL 迁移与 8000 重启影响，获准后执行（不提交、不推送）

## 验收标准

1. 模型延迟 60s 时提交接口 200ms 内返回，页面可继续搜索/翻页。
2. 刷新页面、重启 Web 后任务仍在；执行器重启后自动续跑。
3. 同词连点 5 次只产生 1 个活跃任务。
4. 未配置模型时任务 `skipped`，前端显示「未配置本地模型」，无 500。
5. 批量进度可见；单条失败可重试。
6. 两个执行器并行时同一任务不重复写结果。
7. 同类型全局单飞，`roots` 与 `examples` 可并行。
8. 执行中 kill 执行器，30–90s 内执行位释放并续跑。
9. 连续 3 次失败熔断 120s 后恢复。
10. 旧同步接口仍可用，现有页面和脚本不中断。
