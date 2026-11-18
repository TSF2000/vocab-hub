# 架构方案 v1.1 严格审查记录

- 日期：2026-11-18
- 审查对象：[2026-11-18-tutoring-architecture-and-data-model.md](./2026-11-18-tutoring-architecture-and-data-model.md)（v1.1）
- 代码基线：`68a595b`
- 方法：逐条对照 `backend/app/models.py`、`schemas.py`、`crud.py`、`routers/*`、`deps.py`、`database.py`、`main.py`、`deploy.sh`，以及现有数据与接口行为。
- 结论：方案的主干（角色分层、师生关系、按学生隔离进度、作业快照、索引与阶段顺序）成立；但有 **12 项必须在对应功能上线前修正**，主要是权限/状态、删除语义、关联接口和部署竞态。另有 3 项可简化、14 项需要先确认前提。

## 0. 清单摘要

### 确定有问题（必须修正）

| ID | 问题 | 是否上线前必须解决 |
|---|---|---|
| D1 | 作业/课时会话缺少创建入口与归属校验，`assignment_id/lesson_id` 无法可靠写入 | 是（作业/排课前） |
| D2 | 学生删除历史会直接删除会话与题目，破坏作业完成度与教师统计 | 是（作业/教师统计前） |
| D3 | 删除单词会留下作业快照、词表项和历史统计的孤儿引用 | 是（作业/词表前） |
| D4 | `words.list_no` 为非空单值，与「一个词属于多个词表」的多对多设计冲突 | 是（词表迁移前） |
| D5 | 多 worker 启动仍会执行建表/管理员引导/预热；MySQL 失败还会静默回退 SQLite | 是（开启多 worker 前） |
| D6 | 停用/结课没有纳入登录与鉴权，且不会撤销已有 30 天令牌 | 是（账号生命周期前） |
| D7 | 日志「只追加」与「90 天后改 IP、保留期删除」自相矛盾 | 是（审计上线前） |
| D8 | 方案承诺审计跨学生「访问」，但日志动作清单只有写操作 | 是（对外承诺审计前） |
| D9 | 排课冲突只锁教师行，两个教师并发给同一学生排课仍可重叠 | 是（排课上线前） |
| D10 | 「今日/连续天数」按服务器本地日期，和排课的 Asia/Shanghai 假设未统一 | 是（教师统计前，最好现在修） |
| D11 | 教师私有词表与「单词/PDF 仅管理员」的权限冲突，教师无法导入新教材词 | 是（若首批需要教师自建词表） |
| D12 | 管理端建号仍只接受 admin/user，无法创建 teacher/student | 是（角色上线同批） |

### 过度设计（可简化）

| ID | 项 | 简化建议 |
|---|---|---|
| O1 | 阶段 0 同时引入 `curricula + word_lists + word_list_items` 三层 | 先做 `word_lists` 单表 + `curriculum_name` 字段，出现多教师共享教材再拆 `curricula` |
| O2 | 现在就用 `teacher_students` 多对多 + `is_primary` | 先用 `student_profiles.teacher_id` 单教师；有转班/多教师时再建关系表 |
| O3 | 阶段 1 就做审计 CSV 导出、教师审计视图、设备类型解析 | 先做管理员查询页 + 登录日志；导出/教师视图等有真实排查需求再加 |

### 需要澄清（前提不成立就不该做）

| ID | 待澄清 |
|---|---|
| C1 | 现有 `user`（如 `kuzme`）迁移为 `student` 后归哪个教师；`admin` 是否兼任默认教师 |
| C2 | 教师是否能新建单词/导入 PDF；如果不能，所谓「教师私有词表」只能整理现有 932 个词 |
| C3 | 作业完成度按「答对」「答过」还是「全部完成」；重练、放弃、删除的会话是否计入 |
| C4 | `assignments.lesson_id` 与 `practice_sessions.lesson_id` 冲突时以谁为准 |
| C5 | 一个学生是否允许多个 active 教师；`teacher_students` 是否要唯一约束 |
| C6 | 服务器时区如何固定；是否所有学生都在 Asia/Shanghai |
| C7 | 是否真的需要记录「教师/管理员查看了学生数据」这类读访问 |
| C8 | 登录日志 180 天、操作日志 24 个月是否符合实际合规要求 |
| C9 | 管理员是否可看全部学生学习数据（当前实现只能看自己的） |
| C10 | 学生是否允许删除与作业关联的练习历史 |
| C11 | 同一拼写多个 `words` 行、同一 `list_no` 多来源文件时，作业快照如何去重/分组 |
| C12 | 反代终止 TLS 时，uvicorn 是否信任 `X-Forwarded-Proto/For`；否则 Cookie Secure 与 IP 日志会错 |
| C13 | 教师是否能看学生「进行中」的会话（含当前题目与答案） |
| C14 | 作业截止日期按哪个时区计算 |

### 没问题（不必再改）

- 角色扩为 `admin/teacher/student` 的方向；`word_marks`、`practice_sessions` 已按 `user_id` 隔离，可直接复用。
- 作业用 `assignment_items` 做快照，而不是依赖可变词表；这是必要设计，不是过度设计。
- 教师工作台百人以内实时聚合 + 组合索引；不需要 Redis/物化表。
- 排课周/日视图先用原生 Vue Grid；现在不引入 FullCalendar 是合理的。
- 登录日志与操作日志分表、只追加的业务语义、游标分页方向正确（保留期/脱敏实现需按 D7 修正）。
- HTTPS、备份、迁移与启动分离的方向正确（具体多 worker 前置见 D5）。

---

## 1. 确定有问题

### D1. 作业/课时会话缺少创建入口与归属校验

**问题**：方案要求 `practice_sessions.assignment_id` / `lesson_id` 标记「这次练习属于哪次作业/哪节课」，但现有创建练习的接口没有这两个参数，也没有作业启动接口。

**证据**：
- `PracticeStartIn` 只有 mode/count/sources/list_nos/exclude_familiar/only_wrong/wrong_due/word_ids/force（`backend/app/schemas.py:360-369`）。
- `start_session` 固定 `user_id=user.id`，从全局词库取题，没有任何 assignment/lesson 读取（`backend/app/routers/practice.py:156-215`）。
- 查询历史只按 `PracticeSession.user_id`（`practice.py:475-509`），没有 assignment/lesson 关联。
- 方案 9.2 只写了字段，没有写学生如何带着 `assignment_id` 启动。

**影响**：
- 正常流程无法写入 `assignment_id`，作业完成度永远为空或需要事后手工补。
- 如果只是让前端传 `assignment_id`，服务端不校验 `assignment.student_id`，学生会读到别人的作业词表，属于越权。
- 教师课时详情无法可靠回看「这节课练了什么」。

**修正建议**：
- 新增 `POST /api/assignments/{id}/start` 或给 `PracticeStartIn` 增加 `assignment_id`/`lesson_id`；
- 服务端必须校验：作业属于当前学生、状态未取消、`assignment_items` 非空；
- 出题词表直接取 `assignment_items`，不要用客户端传 `word_ids` 覆盖；
- 会话写入 `assignment_id`；若作业绑定课时，可同时写 `lesson_id`，并校验一致性；
- 教师端只读查看，不允许代练。

**上线前**：是。作业/课时功能上线前必须完成。

---

### D2. 删除历史会破坏作业完成度与教师统计

**问题**：方案让教师统计、作业完成度从 `practice_sessions/practice_questions` 派生，但现有「删除历史」是硬删除。

**证据**：
- `delete_session` 删除该会话全部 `PracticeQuestion`，再 `db.delete(session)`（`backend/app/routers/practice.py:532-543`）。
- 作业完成度（方案 2.3）按带 `assignment_id` 的会话计算；教师「练习量/正确率/卡住的词」也从这些表派生。
- 学生端历史页有删除入口（现有 `History.vue` 调用删除接口）。

**影响**：
- 学生删除一次作业会话，教师看到的完成度会下降，统计无法复现。
- 教师「卡住的词」会因学生删历史而消失，数据可被无意或有意操纵。
- 审计日志只能记录「删过」，不能还原统计口径。

**修正建议**：
- 练习会话改为软删除（`deleted_at`），学生列表/详情排除，教师统计可选择包含；
- 或明确禁止删除带 `assignment_id` 的会话，并在 UI 隐藏删除；
- 无论哪种，教师统计必须使用不受学生删除影响的快照/软删除数据；
- 若坚持硬删除，至少把作业结果汇总到 `assignment_progress` 后再允许删除（工作量更大，不推荐）。

**上线前**：是。作业和教师统计上线前必须定案。

---

### D3. 删除单词会留下作业快照、词表项和历史统计的孤儿引用

**问题**：方案新增 `word_list_items`、`assignment_items`、`practice_sessions.assignment_id`，但现有管理端可以物理删除单词，且删除时不清理练习题目。

**证据**：
- `crud.delete_word` 只删除该词的 `WordMark`，再删除 `Word`（`backend/app/crud.py:271-275`）。
- `crud.delete_words` 同样只删标记与单词（`crud.py:277-283`）。
- 管理端单词删除调用它（`backend/app/routers/words.py:469-478`）；删除资料文件并勾选「连同单词删除」时也调用（`backend/app/routers/files.py:90`）。
- 当前 `PracticeQuestion.word_id` 没有数据库外键，删除单词后历史题目仍保留 `word_id`（`models.py:97-118`）；新方案的 `word_list_items/assignment_items` 也只有 `word_id`。

**影响**：
- 作业快照中的词被删除后，`generate_questions` 无法再从 `words` 取到该词，作业永远无法完成。
- 词表项、作业项出现悬空引用；教师统计 join `words` 时丢行。
- 历史题目可能仍能靠 `payload` 显示，但统计/筛选按 `word_id` 关联会不一致。

**修正建议**：
- 把单词改为软删除（`words.deleted_at`），所有出题/词表查询排除已删除；或
- 在 `assignment_items` 中快照 `word`、`cn`、`ipa` 等展示字段，并禁止硬删除被作业引用的词；
- 删除资料文件时，若有作业引用，拒绝或只归档不物理删除；
- 明确 `word_list_items`/`assignment_items` 的清理策略。

**上线前**：是。词表和作业上线前必须解决；这是现有数据删除语义的直接冲突。

---

### D4. `words.list_no` 为非空单值，与多词表设计冲突

**问题**：方案让一个 `word` 通过 `word_list_items` 属于多个词表，但现有 `words.list_no` 是非空单值，且大量查询仍按它过滤。

**证据**：
- `Word.list_no = Column(Integer, nullable=False, index=True)`（`backend/app/models.py:18`）。
- 创建单词的 `WordBase.list_no: int` 是必填（`backend/app/schemas.py:74`）。
- 现有词库/quiz 过滤按 `Word.list_no`（`backend/app/crud.py:88-89`）。
- 方案 3.1 说保留 `words.list_no/source` 兼容，但没有定义：一个词加入第二个词表时 `list_no` 写什么；新建词时以哪个词表为准。

**影响**：
- 旧词库筛选与新作业词表可能给出不同结果；同一个词在两个词表里，旧 `list_no` 只能表示一个。
- 新词没有 `list_no` 无法创建；如果随便填，旧筛选会错。
- 迁移时无法判断多词表成员的「主列表」。

**修正建议**（二选一，必须明确）：
- A. 保持「一词一个主列表」：`word_list_items` 只允许引用单词的主列表，不支持跨词表复用；实现最简单，但无法共享词。
- B. 真正多对多：把 `words.list_no` 改为可空/弃用，所有筛选迁移到 `word_list_items`，双写一个过渡期；新建词先建词，再加入词表。
- 推荐 B，但要接受迁移与旧接口改造；不能一边保留非空 `list_no` 一边声称支持多词表。

**上线前**：是。词表迁移前必须定案。

---

### D5. 多 worker 启动仍会执行建表/管理员引导/预热，MySQL 失败还会静默回退 SQLite

**问题**：方案建议百人以内上 2 个 uvicorn worker，但现有启动逻辑在每个 worker 都执行 `init_db()` 和两个后台预热线程；数据库连接失败还会自动回退 SQLite。

**证据**：
- `startup()` 无条件 `init_db()`，随后启动 `_prewarm_audio` 与 `_prewarm_ipa` 线程（`backend/app/main.py:68-72`）。
- `init_db()` 包含建表、轻量迁移、管理员引导与旧标记认领（`backend/app/database.py`）。
- MySQL 连接失败时直接返回 SQLite engine，并提示「期间写入会落在 SQLite」（`backend/app/database.py:29-52`）。
- 部署脚本目前是单进程（`deploy.sh:222`；`deploy.ps1:53`），没有 `--workers`，也没有单独的迁移步骤。

**影响**：
- 两个 worker 同时建表/迁移/创建管理员/认领旧标记，可能出现 DDL 竞态、唯一键冲突或重复认领。
- 两个 worker 各自跑音频/音标预热，重复调用 TTS，可能触发限流。
- 如果 MySQL 故障，两个 worker 各自回退 SQLite，数据分叉，且 SQLite 并发写锁会放大错误。

**修正建议**：
- 部署步骤单独执行一次迁移/管理员引导，然后以 `VOCAB_SKIP_STARTUP_DB=1` 启动 worker；
- 预热改为独立一次性任务或 `VOCAB_DISABLE_PREWARM=1`；
- 生产环境禁用静默 SQLite 回退（`VOCAB_DB_REQUIRED=1` 或直接 fail-fast）；只有单进程开发环境允许回退；
- 完成以上再启用 `--workers 2`。

**上线前**：是（仅针对「开多 worker」）。单 worker 当前可继续运行。

---

### D6. 停用/结课没有纳入登录与鉴权，且不会撤销已有 30 天令牌

**问题**：方案新增 `users.status`（active/suspended/graduated），但现有登录和 Cookie 校验只看 `deleted_at`；如果按方案只改登录接口，旧 Cookie 仍可继续访问。

**证据**：
- 登录查询只过滤 `User.deleted_at == ""`（`backend/app/routers/auth.py:38-44`）。
- `get_optional_user` 只过滤 `deleted_at == ""`，不检查角色或业务状态（`backend/app/deps.py:30-34`）。
- 逻辑删除会吊销该用户全部令牌（`backend/app/routers/admin.py:83-87`），但方案没有说停用/结课也要这样做。
- 令牌有效期 30 天（`backend/app/services/auth.py` 的 `SESSION_DAYS`）。

**影响**：
- 学生被停用/结课后，只要浏览器还有 Cookie，最长 30 天内仍可练习、看历史，甚至写入数据。
- 教师关系 `ended` 后，若新接口只检查请求时的关系尚可；但现有按用户隔离的接口仍可能被旧令牌访问（学生本人）。
- 属于明确的访问控制缺口。

**修正建议**：
- `users.status` 加入登录与 `get_optional_user` 校验；
- 停用/结课时吊销该用户全部 `auth_tokens`；
- 教师-学生关系结束时，教师侧所有 scoped 接口按关系实时校验；
- 视需要缩短令牌有效期或加「敏感操作重新验证」。

**上线前**：是。账号生命周期功能上线前必须完成。

---

### D7. 日志「只追加」与「90 天后改 IP、保留期删除」自相矛盾

**问题**：方案 10.2 规定日志代码只提供 INSERT/SELECT、不提供 UPDATE/DELETE；10.4 又要求 90 天后将 IP 脱敏、每日任务批量更新/删除。这两条不能同时成立。

**证据**：
- 方案 10.2：「所有日志表只提供 INSERT 与 SELECT，代码中不提供 UPDATE/DELETE」。
- 方案 10.4：「90 天后 IP 脱敏」「每日定时任务执行（一次 SQL 批量更新/删除，分批提交）」。
- 方案 10.5 又要求「敏感操作审计与业务同事务」。

**影响**：
- 实现者无法同时满足「不可篡改」和「可脱敏/可清理」；最终要么偷偷 UPDATE，要么不脱敏。
- 如果审计要求证据链完整，就地改写 IP 会破坏原始记录；如果隐私要求脱敏，只追加又不成立。

**修正建议**（推荐）：
- 原始日志表保持不可变，只允许**保留期到期后由独立维护账号执行 DELETE**，不允许 UPDATE；
- IP 脱敏不修改原表，改为查询层按时间动态脱敏（`created_at > now-90d ? ip : mask(ip)`），或在归档表中生成脱敏副本；
- 明确维护账号/任务的权限与审计，业务应用账号无 DELETE 权限；
- 若必须就地脱敏，则把它定义为「唯一允许的维护性 UPDATE」，并在文档中明确例外，不能继续声称只追加。

**上线前**：是。审计实现前必须定案，否则会返工。

---

### D8. 方案承诺审计跨学生「访问」，但日志动作清单只有写操作

**问题**：方案 7.4 说审计至少覆盖「跨学生数据访问」，但 10.1/10.2 的动作清单只有建号、重置密码、停用、删历史、布置作业、调课等写操作，没有读访问。

**证据**：
- 方案 7.4：「至少覆盖：建号、重置密码、停用、跨学生数据访问」。
- 方案 10.1 `action` 示例：`user.create`、`user.reset_password`、`user.suspend`、`assignment.create`、`lesson.reschedule`、`session.delete`、`marks.clear`，无 `student.view`/`data.view`。
- 方案 10.2 只描述登录与敏感操作写日志。

**影响**：
- 教师或管理员查看学生数据不会留痕，和「访问日志」的承诺不一致。
- 若发生数据泄露，无法回答「谁在什么时候看了哪个学生」。

**修正建议**：
- 要么增加读访问审计（`student.view`/`session.view`，记录 actor、target_user_id、资源类型、时间；高频列表可采样或只记录详情页）；
- 要么把 7.4 改成「只审计写操作与登录」，明确不记录读访问，避免虚假承诺；
- 推荐先记录「学生详情页/历史详情页」的读访问，列表页不逐条记录。

**上线前**：是（如果对外宣称有访问审计）。

---

### D9. 排课冲突只锁教师行，学生维度仍可并发穿透

**问题**：方案 9.4 建议用教师行锁串行化排课，但同时要求校验学生冲突。两个不同教师同时给同一个学生排重叠时段时，锁的是不同的教师行，两个事务都能通过学生冲突查询。

**证据**：
- 方案 9.4：「用教师行锁…把同一教师的排课操作串行化」，冲突查询同时查教师和学生。
- 方案中的 `teacher_students` 允许一个学生有多个关系（方案 2.1），即使推荐单一主教师，管理员/转班场景仍可能并发。- 仅锁 `users` 中教师行，不锁学生行；默认 MySQL 隔离级别下两个不同教师行的事务互不阻塞。

**影响**：
- 学生同一时段被排两节课，直到人工发现。
- 与「同一学生时段不能重叠」的规则直接冲突。

**修正建议**：
- 事务内按固定顺序锁教师与学生两行（例如按 user_id 升序 `SELECT ... FOR UPDATE`），再查双维度冲突；
- 或建立按学生维度的排课锁/专用锁表；
- 加数据库唯一约束不可行（时间区间），因此必须靠锁 + 校验。

**上线前**：是。排课上线前必须修正。

---

### D10. 「今日/连续天数」按服务器本地日期，与排课的 Asia/Shanghai 假设未统一

**问题**：现有统计用服务器本地 `date.today()` 和字符串时间；方案排课规定按 Asia/Shanghai 存储，但没有规定服务器时区，也没有让统计使用 `student_profiles.timezone`。

**证据**：
- `stats.py` 用 `date.today().isoformat()` 计算今日，并用 `answered_at` 前缀匹配（`backend/app/routers/stats.py:22,31-35,49`）。
- `answered_at`、`due_at`、`started_at` 等由 `now_str()` 写入，取服务器本地时间（`backend/app/services/auth.py`、`crud.py`）。
- 方案 9.1 规定排课按 `Asia/Shanghai`；`deploy.sh` 没有设置 `TZ`。
- 方案新增 `student_profiles.timezone`，但统计/排课没有使用它。

**影响**：
- 部署在 UTC 云主机时，学生/教师看到的「今日已答」「连续学习」「待复习」会与北京时间错 8 小时。
- 排课时间与统计日期可能使用不同基准，教师工作台出现「今天没练但显示有」或反之。

**修正建议**：
- 明确部署时区（推荐 `TZ=Asia/Shanghai` 写入 systemd/环境），或全部改 UTC 存储 + 按 profile 时区展示；
- 统计按统一时区计算「今日」边界；
- 增加一个跨日边界的测试用例（23:30 北京时间）。

**上线前**：是（教师统计前）；建议现在就把时区写死，避免历史数据口径不一致。

---

### D11. 教师私有课程/词表与现有写权限冲突

**问题**：方案说教师可以创建私有课程/词表，但现有单词新增、编辑、PDF 导入全部仅管理员可用；教师没有合法路径向私有词表加入新词。

**证据**：
- 单词删除/写入接口依赖 `require_admin`（`backend/app/routers/words.py:469-478`；其他写接口同样）。
- PDF 预览与提交都依赖 `require_admin`（`backend/app/routers/import_pdf.py:80-85,157-161`）。
- 方案 4.1 矩阵把「全局词库增删改、PDF 导入」标为教师不可用，同时 2.2/5.1 又要求教师建私有课程/词表。

**影响**：
- 教师只能把现有 932 个词重新分组，无法导入自己教材的新词；「个性化词表」目标无法落地。
- 如果临时放开全局写权限，会破坏全局词库和权限边界。

**修正建议**：
- 明确产品选择：A. 教师只能在全局词库内组词表；B. 允许教师向自己拥有的课程导入/新增词，但词条标记 `owner_user_id` 或课程私有，且需审计。
- 推荐 B：新增「课程私有词条」或允许教师导入到私有课程，复用现有 PDF 解析但限制作用域；
- 无论哪种，先修正方案矩阵与功能描述的矛盾。

**上线前**：是（如果首批就要教师自建教材词表）。

---

### D12. 管理端建号仍只接受 admin/user，与三级角色不兼容

**问题**：方案要引入 `teacher` 和 `student`，但现有建号接口把角色白名单写死为 `admin/user`，前端也没有教师/学生选项。

**证据**：
- `create_user` 中 `role = payload.role if payload.role in ("admin", "user") else None`，否则 400（`backend/app/routers/admin.py:38-40`）。
- 现有 `AdminUserCreate`/前端账号管理只围绕 admin/user。
- 方案没有列出这一处必须同步修改。

**影响**：
- 角色迁移后无法通过现有管理端创建教师/学生；旧前端提交 `student` 会被拒绝。
- 若直接迁移 `user`→`student`，现有账号管理页面可能显示未知角色或无法编辑。

**修正建议**：
- 更新 schema 白名单、管理端 UI、角色文案；
- 兼容期接受 `user` 并映射为 `student`；
- 增加教师账号创建入口。

**上线前**：是（角色上线同批）。

---

## 2. 过度设计

### O1. 阶段 0 就引入「课程 → 词表 → 词表项」三层

**现状**：词库只有 932 个词，一名教师；现有 `list_no + source` 已能表达「哪个 List」。
**方案**：新增 `curricula`、`word_lists`、`word_list_items` 三张表并迁移。
**判断**：三层在「多教师共享教材、一个词跨课程复用」时才有明显收益；当前阶段主要是给作业提供稳定的词表 ID。
**简化建议**：
- 先做 `word_lists(id, title, stage, list_no, source, curriculum_name, owner_user_id)` 单表；
- 作业直接引用 `word_lists`；
- 等出现同一教材被多个教师复用、或需要课程级排序/版本时，再拆 `curricula` 与词表项。
**保留项**：`assignment_items` 快照仍建议保留，它是作业正确性的关键，不属于过度设计。

### O2. 现在就用多对多 `teacher_students` + `is_primary`

**现状**：一对一/小规模，初期一名教师，转班不是高频事件。
**方案**：多对多关系表、active/ended、is_primary。
**判断**：结构本身不贵，但增加权限查询和唯一性维护成本；如果近期没有多教师/转班，先用单字段更直接。
**简化建议**：
- `student_profiles.teacher_id` 表示当前教师；
- 需要保留转班历史时再加 `teacher_student_history`；
- 等确实出现多教师协作再升级为多对多。
**注意**：如果用户确认一个学生可能同时属于多个教师，则保留现方案。

### O3. 阶段 1 就做审计 CSV 导出、教师审计视图、设备类型解析

**现状**：百人以内，审计主要用于安全排查，不是日常高频功能。
**方案**：管理员查询 + 教师按学生查询 + CSV 导出 + 设备类型。
**判断**：表结构和登录日志值得现在做；复杂的查询/导出/解析可以等有真实排查需求。
**简化建议**：
- 阶段 0：两张表 + 登录日志 + 敏感操作写入 + 管理员按时间/用户简单查询；
- 阶段 1：再补教师视图、筛选、CSV、设备类型归类；
- 保留 `user_agent` 原文即可，不必现在写 UA 解析库。

---

## 3. 需要澄清

### C1. 现有账号如何映射

现有 `users` 中除 `admin` 外还有 `user`（角色默认值见 `models.py:46`）。方案说 `user`→`student`、`admin` 兼默认教师，但没有确认：
- 现有非管理员账号是谁，是否应归到 `admin` 名下；
- `admin` 是否愿意作为业务教师出现在学生关系里；
- 旧全局标记归属是否仍保持现状。

**不确认的后果**：迁移后学生/教师归属错误。建议先列出所有现有账号并逐一确认。

### C2. 教师能否新建单词/导入教材

见 D11。需确认教师私有词表是「只整理全局词」还是「可以导入新词」。这决定是否要给 `words` 加 `owner_user_id`/私有作用域，或放开 PDF 导入的课程参数。

### C3. 作业完成度的口径

方案只说「已在带 assignment_id 的会话里答对过的词数 / 总词数」，但没有定义：
- 只算 `kind='original'`，还是重练也算；
- `abandoned`/`interrupted` 会话是否计入；
- 学生删除会话后是否保留完成记录；
- 「完成」是答对一次、答对两次，还是答完全部。

**不确认的后果**：教师工作台、学生作业页、家长沟通三处口径不一致。

### C4. 课时与练习的双外键一致性

`assignments.lesson_id` 和 `practice_sessions.lesson_id` 同时存在时：
- 学生会话属于作业 A（A 绑定 L1），但又直接绑定 L2，课时详情会重复/错位；
- 需要规定「以 assignment.lesson_id 为准」还是「以 session.lesson_id 为准」，并在写入时校验一致。

### C5. 学生是否可同时有多个 active 教师

方案推荐一个主教师，但表结构允许多个 active 关系。需要确认：
- 是否加唯一约束/业务校验；
- 转班后旧教师是否还能看历史；
- 多教师时教师 A 能否看到教师 B 的排课/作业操作日志。

### C6. 服务器时区

见 D10。需要确认部署机是否固定 `Asia/Shanghai`；若否，统计、due、排课必须统一改造。

### C7. 是否记录读访问

见 D8。需要确认「访问日志」是否包含教师/管理员查看学生详情；如果不包含，方案应删除 7.4 的承诺。

### C8. 日志保留期是否符合实际要求

180 天登录日志、24 个月操作日志是默认建议；需要确认是否有个性化辅导合同/隐私政策要求更长或更短。IP 脱敏阈值（90 天）也需确认。

### C9. 管理员的数据权限

方案建议管理员可看全部学生数据（带审计），但现有实现中管理员只能看自己的标记/历史。需要确认：
- 管理员是系统运营者，还是也承担教学；
- 是否允许管理员读所有学生明细；
- 若允许，管理员查看行为是否审计（与 C7 关联）。

### C10. 学生删除作业历史的权限

现有学生可以删除自己的历史（`practice.py:532-543`）。需要确认作业关联会话是否也允许删除；如果不允许，UI 与接口都要限制。

### C11. 重复词与多来源 List

现有 `words` 可能存在同拼写多行（查询支持 `dedup`），且多个来源文件可能有相同 `list_no`。需要确认：
- 作业快照按 `word_id` 还是按拼写去重；
- 迁移时 `word_lists` 如何分组（`source + list_no` 还是仅 `list_no`）；
- 同一词在不同教材中的进度是否应共享。

### C12. 反代下的 Cookie Secure 与客户端 IP

现有 Cookie 的 `secure` 取决于 `request.url.scheme == "https"`（`auth.py:60-68`），部署脚本没有显式 `--proxy-headers`（`deploy.sh:222`）。需要确认：
- Nginx/Caddy 是否与 uvicorn 同机、是否传递 `X-Forwarded-Proto/For`；
- uvicorn 是否信任反代 IP；
- 否则 Cookie 可能不带 Secure，登录/IP 日志记录到反代地址。

### C13. 教师是否可看进行中的会话

方案说教师可看学生历史与统计，但没有说是否能看学生当前未完成的会话（含当前题目、已选答案）。这涉及隐私与「陪练」体验，需要明确。

### C14. 作业截止时间的时区

`due_at` 按哪个时区解释（学生本地、教师本地、服务器时区）需要明确，否则会出现「晚上 23:59 截止」提前/延后 8 小时。

---

## 4. 对原方案的修订优先级

1. **先定 D1/D2/D3/D4**：这四项决定作业/词表的数据是否可信，属于结构性返工点。
2. **再做 D6/D12**：角色与账号状态是权限边界，必须与教师/学生功能同批。
3. **D5 在开多 worker 前完成**；单 worker 可暂不阻塞。
4. **D7/D8 在审计上线前定案**，否则实现会自相矛盾。
5. **D9 在排课上线前修正**；D10 建议现在固定时区。
6. **D11 先定产品口径**：教师是否能导入新词，决定权限矩阵和课程私有词条设计。
7. **O1/O2/O3 可按实际排期简化**，不影响主干正确性。
8. **C1–C14 在对应功能开工前确认**，尤其 C1/C3/C5/C10/C11。

---

## 5. 证据索引

| 证据 | 文件 |
|---|---|
| `words.list_no` 非空、`role` 默认 user | `backend/app/models.py:18,46` |
| 会话字段与来源/list_no | `backend/app/models.py:77-95` |
| 逐题明细与 word_id | `backend/app/models.py:97-118` |
| 标记按用户隔离 | `backend/app/models.py:121-138` |
| 练习创建无 assignment/lesson | `backend/app/schemas.py:360-369`、`backend/app/routers/practice.py:156-215` |
| 历史硬删除 | `backend/app/routers/practice.py:532-543` |
| 会话仅本人可查 | `backend/app/routers/practice.py:100-108` |
| 历史列表按来源/list_no | `backend/app/routers/practice.py:475-509` |
| 删除单词只删标记 | `backend/app/crud.py:271-283` |
| 单词删除接口 | `backend/app/routers/words.py:469-478`、`files.py:90` |
| 登录只检查 deleted_at | `backend/app/routers/auth.py:38-44` |
| 鉴权只检查 deleted_at | `backend/app/deps.py:30-34` |
| 逻辑删除会吊销令牌 | `backend/app/routers/admin.py:83-87` |
| 建号角色白名单 | `backend/app/routers/admin.py:38-40` |
| 启动建表与预热 | `backend/app/main.py:68-72` |
| SQLite 静默回退 | `backend/app/database.py:29-52` |
| 单进程部署 | `deploy.sh:222`、`deploy.ps1:53` |
| 统计用服务器本地日期 | `backend/app/routers/stats.py:22,31-35,49` |
| PDF 导入仅管理员 | `backend/app/routers/import_pdf.py:80-85,157-161` |
| Cookie Secure 依赖请求 scheme | `backend/app/routers/auth.py:60-68` |
