# 词根词缀查看与解释设计

日期：2026-11-14

## 背景

词库中的 `words` 表已有 `roots`（词根词缀）和 `kin`（同族词）字段，词库管理页也支持手动填写和「自动填充」。但当前 932 个单词中 `roots` 有值的为 0 条、`kin` 有值的仅 1 条；单词学习、翻译练习、复习本三个页面均未展示这两个字段。用户希望除「文件下载」外的所有模块都能查看词根词缀、成分含义和相关解释。

## 目标

1. 为单词提供结构化的词根词缀拆解：前缀 / 词根 / 后缀，以及每个成分的中文含义。
2. 展示同族词，点击可查看其在本地词库中的释义。
3. 在单词学习、翻译练习、复习本、词库管理四个模块中接入，文件下载不涉及。
4. 数据缺失时页面显示「暂无词根数据」，不报错。

## 范围

- 新增 `words.roots_data` 结构化字段及轻量迁移。
- 新增内置词根词缀词典和拆解服务。
- 新增本地模型补全能力（复用现有 LM Studio 配置）。
- 新增统计、预览、批量补全接口。
- 扩展 `WordOut`、`MarkOut`、`QuizQuestion` 响应。
- 新增共享前端卡片组件，接入四个页面。

## 非目标

- 不新增独立的「词根词缀词典」导航页。
- 不实现词根/词缀反查所有单词。
- 不改造文件下载模块。
- 不引入 Alembic 等完整迁移框架。

## 数据模型

### 字段

在 `words` 表新增：

| 字段 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `roots_data` | TEXT | `'{}'` | 结构化拆解 JSON 对象 |

保留现有 `roots` 文本字段，用于兼容和手动输入。

### JSON 结构

```json
{
  "parts": [
    { "type": "prefix", "text": "inter-", "meaning": "在…之间" },
    { "type": "root", "text": "est-", "meaning": "存在" },
    { "type": "suffix", "text": "-ing", "meaning": "形容词后缀" }
  ],
  "explanation": "由前缀 inter-（在…之间）、词根 est-（存在）和后缀 -ing（形容词后缀）构成",
  "kin": ["interest", "interesting"],
  "source": "builtin"
}
```

- `parts[].type`：`prefix` / `root` / `suffix`，前端显示为「前缀 / 词根 / 后缀」。
- `parts[].text`：成分原文，保留连字符写法，按其在单词中的位置排序。
- `parts[].meaning`：成分中文含义。
- `explanation`：可选的整体说明。
- `kin`：同族词数组；与现有 `kin` 文本字段并存时，展示优先使用 `roots_data.kin`。
- `source`：`builtin`（内置词典）、`local`（本地模型）或空字符串。
- 注意：`roots_data.kin` 是数组，而现有 `WordOut.kin` / `MarkOut.kin` / `QuizQuestion.kin` 保持字符串类型，前端统一拆分后再传给卡片组件。

### 展示回退规则

- `roots_data.parts` 非空：展示结构化拆解。
- `roots_data.parts` 为空，但 `roots` 文本非空：展示 `roots` 原文，不显示「暂无词根数据」。
- 两者都为空：显示「暂无词根数据」。
- `kin` 优先取 `roots_data.kin`；为空时把现有 `kin` 文本按逗号拆分成数组。

### 迁移

沿用 `backend/app/database.py` 中 `_migrate()` 的方式：读取 `PRAGMA table_info(words)`，若不存在 `roots_data` 则执行：

```sql
ALTER TABLE words ADD COLUMN roots_data TEXT DEFAULT '{}'
```

已有行的 `roots_data` 为 `'{}'`；解析时同时兼容 `NULL`、空字符串和损坏 JSON，统一按空对象处理。

## 数据生成

### 内置词典

新增 `backend/app/services/root_dict.py`，维护三组数据：

- 常用前缀约 80 条
- 常用词根约 250 条
- 常用后缀约 80 条

每条包含 `form`、`meaning`、`examples`（示例单词，用于同族词和整体说明）。

### 拆解规则

1. 输入统一转小写；含空格的多词短语不做内置拆解，直接交给本地模型。
2. 前缀只在词首匹配，后缀只在词尾匹配，词根可在词中匹配。
3. 用动态规划选择一组不重叠的成分，评分顺序为：覆盖字母数 > 最长词根长度 > 成分数量；允许跳过词典未覆盖的字母。
4. 匹配覆盖率 = 已匹配字母数 / 单词字母总数，避免把 `arrest` 硬拆成 `ar- + rest` 之类的误匹配。
5. 同时满足覆盖率要求，且满足以下任一条件时，视为内置拆解有效：
   - 匹配到至少 2 个成分，覆盖率不低于 85%，且最长词根长度不小于 4；
   - 匹配到至少 3 个成分，覆盖率不低于 90%，且最长词根长度不小于 3；
   - 匹配到 1 个长度不小于 4 的词根，且覆盖率不低于 85%。
6. 有效时：
   - `parts` 按在单词中的位置排序；
   - `kin` 优先从词根的 `examples` 中收集；没有词根例词时再用后缀 `examples`；不使用前缀 `examples`，避免混入非同族词。去重、排除单词本身，最多 3 个；
   - `explanation` 按「由前缀 X（含义）、词根 Y（含义）和后缀 Z（含义）构成」生成；
   - `source` 为 `builtin`。
7. 无效时进入本地模型补全。

### 本地模型补全

新增 `backend/app/services/roots.py`，复用 `services/dictionary.py` 中的 LM Studio 配置和请求方式：

- `config.LOCAL_LLM_BASE_URL`
- `config.LOCAL_LLM_MODEL`
- `config.LOCAL_LLM_TIMEOUT`（默认 180 秒）

要求模型只返回 JSON：

```json
{
  "parts": [
    { "type": "prefix", "text": "...", "meaning": "..." }
  ],
  "explanation": "...",
  "kin": ["...", "..."]
}
```

Prompt 中明确 `type` 只能取 `prefix / root / suffix`，`parts` 按单词中的出现顺序输出，`kin` 最多 3 个。

结果清洗：

- `parts` 只保留 `type` 在 `prefix / root / suffix` 内、`text` 和 `meaning` 非空的项，最多 5 项。
- `kin` 兼容字符串和数组：字符串按逗号拆分，去重、排除单词本身，最多 3 个。
- `explanation` 去掉首尾空白，超长截断。
- 清洗后没有任何有效 `parts` 时，视为失败。

失败处理：

- 批量补全时单次模型调用超时取 `min(LOCAL_LLM_TIMEOUT, 60)` 秒，确保单批 120 秒预算可控；管理页预览接口仍使用 `LOCAL_LLM_TIMEOUT`。
- 模型未启动、超时、返回非 JSON：返回空结果。
- 空结果不写入数据库，页面按回退规则展示。

### 写入策略

- 单次生成：返回结果供管理页预览，用户保存时写入。
- 批量补全：
  - `scope = missing`：处理 `roots_data.parts` 为空或 JSON 无效的词，不管 `roots` 文本是否有值。
  - `scope = all`：重新生成并覆盖 `roots_data`。
  - 只写入 `roots_data`；`roots` 文本为空时才写入一份可读文本，已有手动填写的 `roots` 文本不覆盖。
  - 逐条提交，单条失败不影响整批。
- 已有有效 `roots_data.parts` 的词默认跳过；`scope = all` 时除外。

## 接口设计

### 统计接口

`GET /api/words/roots-stats`

可选参数：

- `search`：按单词或中文释义过滤
- `sources`：按文件来源过滤（与现有接口一致，使用 `\u0001` 分隔）

响应：

```json
{
  "total": 932,
  "with_roots": 120,
  "missing": 812
}
```

`with_roots` 按 `roots_data.parts` 非空统计；`missing` 为其余单词。该口径与批量补全的 `scope = missing` 保持一致。

### 预览接口

`POST /api/words/roots/parse`

请求：

```json
{
  "word": "international",
  "provider": "auto"
}
```

- `provider`：`auto`（内置优先，未命中调本地模型）、`builtin`（仅内置）、`local`（直接本地模型）。

响应：

```json
{
  "parts": [],
  "explanation": "",
  "kin": [],
  "source": "builtin"
}
```

该接口只生成预览，不写数据库。

### 批量补全接口

`POST /api/words/fill-roots`

请求：

```json
{
  "scope": "missing",
  "limit": 5,
  "after_id": 0,
  "provider": "auto",
  "search": "",
  "sources": []
}
```

- `limit` 范围 1-20；本地模型可用（`provider = auto` 或 `local`）时前端固定传 5，仅内置词典可用时传 20。
- 单次请求设置约 120 秒的处理时间预算；预算耗尽时停止并返回 `has_more = true`，前端继续下一批。
- 前端按 `roots-stats` 返回的 `missing` 或 `total` 作为目标数，累计 `processed` 到目标数后停止；同时用 `has_more` 兜底。

响应：

```json
{
  "processed": 5,
  "filled": 4,
  "failed": 1,
  "remaining": 807,
  "last_id": 1520,
  "has_more": true,
  "next_after_id": 1520
}
```

`remaining` 仅用于界面展示，不作为循环条件；前端以目标数和 `has_more` 判断是否继续。

### 现有响应扩展

- `WordOut`：新增 `roots_data`，默认空对象 `{"parts": [], "explanation": "", "kin": [], "source": ""}`。
- `MarkOut`：新增 `roots_data` 和 `kin`。
- `QuizQuestion`：新增 `roots_data` 和 `kin`。
- `WordUpsert`：新增可选 `roots_data`，默认 `None`。
  - 传入时序列化为 JSON 写入。
  - 为 `None` 时保留数据库原值，避免单词学习页只改词性/词义时清空已有词根数据。
  - 单词学习页 `saveEdit` 需要把当前行的 `roots_data` 一并带回。

`roots_data` 在 Pydantic 中按 JSON 字符串解析，解析失败按空对象处理，不抛出 500。

前端 API 封装：

- `parseRoots`：超时 200000ms，覆盖本地模型 180 秒超时。
- `fillRoots`：超时 300000ms，覆盖单批 120 秒预算。

### 路由顺序

`POST /api/words/roots/parse`、`POST /api/words/fill-roots`、`GET /api/words/roots-stats` 必须声明在 `GET /api/words/{word_id}` 等动态路由之前，避免被 `{word_id}` 捕获。

## 前端设计

### 共享组件

新增 `frontend/src/components/WordRootsCard.vue`：

- Props：
  - `parts: Array`
  - `explanation: String`
  - `kin: Array`
  - `rawRoots: String`（`roots` 文本回退）
- 展示内容：
  - 有 `parts`：成分标签（类型徽标 + 成分原文 + 中文含义）、整体解释、同族词。
  - 无 `parts` 但有 `rawRoots`：显示 `rawRoots` 原文，标题为「词根词缀」。
  - 两者都为空：显示「暂无词根数据」。
- 同族词：
  - 标签形式；点击后查询本地词库并弹出小卡片。
  - 调用现有 `GET /api/words?search=<词>&page_size=5`，找大小写不敏感的精确匹配。
  - 展示单词、音标、中文释义；未找到提示「词库未收录该词」。
  - 同一组件内缓存查询结果，避免重复请求。
  - 点击事件使用 `@click.stop`，避免触发外层行的朗读。
- 组件只负责卡片内容，不包含触发按钮；触发按钮由各页面复用现有 `.mini` 样式。
- 按钮增加 `aria-expanded`，卡片使用 `@click.stop`。

### 单词学习页

- 每行 `.acts` 区域新增「词根」按钮。
- 点击后在该行下方插入整行宽度的 `WordRootsCard`，使用 `grid-column: 1 / -1`。
- 同一时间只展开一行，切换行时收起上一行；翻页、筛选、隐藏熟词后重置展开状态。
- 无数据时按钮仍显示，展开后按回退规则展示原文或「暂无词根数据」。
- 手机端允许 `.acts` 换行，避免新增按钮挤出容器。

### 翻译练习页

- 答题前不显示任何词根入口。
- 提交答案后，在反馈区增加「词根」按钮，点击展开 `WordRootsCard`。
- 错题重练与普通题一致，答完后可见。
- 切换下一题时自动收起。
- 点击按钮和卡片使用 `@click.stop`，避免影响现有答题交互。

### 复习本页

- 熟词本、错题本每行新增「词根」按钮。
- 点击后在当前条目下方展开 `WordRootsCard`。
- 同一时间只展开一条；切换标签页、翻页后重置展开状态。
- 手机端操作区允许换行。

### 词库管理页

- 列表行增加「词根」状态提示：`有拆解`（`roots_data.parts` 非空）/ `暂无拆解`；仅有 `roots` 原文的仍算「暂无拆解」，但卡片会展示原文。
- 新增/编辑弹窗：
  - 保留「词根词缀」「同族词」输入框；现有「自动填充」保持原行为，只填文本，不生成结构化数据。
  - 表单增加 `roots_data` 字段；新增时为空对象，编辑时从行数据带入。
  - 增加「生成拆解」按钮，调用 `POST /api/words/roots/parse`（`provider = auto`）。
  - 生成后用 `WordRootsCard` 预览，并把拆解文本按 `成分（含义）+ 成分（含义）` 的格式回填到 `roots` 输入框，同族词用 `, ` 连接回填到 `kin` 输入框。
  - 用户手动修改 `roots` 文本后，清空当前预览的 `roots_data`，避免保存与预览不一致；重新生成后恢复。
  - 保存时一并提交 `roots_data`。
- 工具栏增加「批量补全词根」按钮：
  - 弹窗选择范围：仅缺失 / 全部。
  - 选择每批数量：5 / 10 / 20；本地模型可用（`provider = auto` 或 `local`）时固定 5，仅内置时可用 20。
  - 显示本地模型可用状态；不可用时提示只会使用内置词典。
  - 显示已处理、成功、失败、剩余数量，支持中途停止。
  - 停止后已写入的数据保留；再次开始从 `after_id` 继续或按缺失重新统计。

### 文件下载页

不改动。

## 异常与边界

- 内置词典无匹配且本地模型不可用：`roots_data` 为空，页面按回退规则显示。
- `roots_data` 为 `NULL`、空字符串或损坏 JSON：按空对象处理。
- `roots_data` 为空但 `roots` 文本有值：展示原文，不显示「暂无词根数据」。
- 批量补全单条失败：计入 `failed`，继续处理下一条，不中断整批。
- 批量补全遇到时间预算上限：返回 `has_more = true`，前端继续下一批。
- 批量补全按钮在运行期间禁用，避免重复触发。
- 同族词不在本地词库：显示「词库未收录该词」。
- 本地模型返回的 `kin` 是字符串：按逗号拆分后再展示。
- 手机端：卡片宽度自适应，不新增横向滚动。
- 翻译练习：词根入口在答题前不渲染，避免提示答案。
- 单词学习页编辑词性/词义：必须保留已有 `roots_data`，不能因未提交该字段而被清空。

## 验证

后端：

- 用 `international`、`intestine`、`unbelievable` 等词验证内置拆解结果。
- 关闭 LM Studio 验证补全失败分支。
- 验证 `roots_data` 为 `NULL`、空字符串、损坏 JSON 三种情况。
- 验证 `roots-stats` 的过滤条件与统计结果。
- 验证批量补全的 `has_more`、时间预算和中断后续跑。

前端：

- 执行 `npm run build`。
- 将 `frontend/dist` 同步到 `backend/dist`，访问 `http://localhost:8000` 实测。
- 检查四个模块的展开/收起、无数据提示、原文回退、同族词弹层、练习答完前不可见。
- 回归：在单词学习页只修改词性和词义并保存，确认已有 `roots_data` 未被清空。
- 检查手机宽度下卡片布局和操作区换行。

## 实施顺序

1. 数据库字段与迁移。
2. 内置词典数据与拆解服务。
3. 本地模型补全与统计、预览、批量接口。
4. Pydantic schema 与现有响应扩展；同步修改 `WordSearch.saveEdit`。
5. 共享卡片组件。
6. 四个页面接入。
7. 构建、同步 `backend/dist`、浏览器实测。
