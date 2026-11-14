# 词库管理 · 新增单词自动填充设计

日期：2026-11-14

## 背景

在词库管理页面手动新增单词时，用户需要逐个填写音标、词性、中文释义、词根词缀、同族词、例句等字段，效率较低。现有后端已有有道词典音标获取（`phonetic.fetch_ipa`）和双语例句获取（`examples.fetch_one`）能力，但未在新增弹窗中集成。

## 目标

在"新增单词 / 编辑单词"弹窗中，单词输入框右侧增加"自动填充"按钮，点击后根据已输入的单词，自动填充音标、词性、中文释义、词根词缀、同族词、英文例句、例句中文、例句高亮词等字段。

## 范围

- 新增后端聚合接口 `POST /api/words/lookup`
- 新增 `services/dictionary.py` 服务（有道词典提取 + 本地模型词根/同族词生成）
- 前端 `Admin.vue` 弹窗改造（按钮 + 数据源下拉 + 填充逻辑）
- 不修改现有音标回填、补例句等功能

## 非目标

- 不实现词根词缀的在线自动获取（有道无可靠字段，留空或由本地模型生成）
- 不修改现有批量补例句流程

## 后端设计

### 接口

`POST /api/words/lookup`

请求体：
```json
{
  "word": "intestine",
  "provider": "api"
}
```

- `word`：要查询的单词（必填，非空）
- `provider`：`api`（在线词典）或 `local`（本地模型），用于例句、词根词缀、同族词的数据源

响应体：
```json
{
  "ipa": "/ɪnˈtestɪn/",
  "pos": ["n.", "adj."],
  "cn": "肠；内部的",
  "roots": "",
  "kin": "",
  "example_en": "The small intestine absorbs most nutrients.",
  "example_zh": "小肠吸收食物中大部分营养。",
  "example_hw": "intestine"
}
```

### 内部编排

1. **音标 + 词性 + 中文释义**：调用有道 `jsonapi?q=word`，从 `ec.word[0]` 提取：
   - `ipa` ← `usphone`，复用 `phonetic._clean()` 清洗
   - `pos` ← `tr[].pos`（数组）
   - `cn` ← `tr[].tran` 用 `；` 拼接
2. **英文例句 + 例句中文**：调用现有 `examples.fetch_one(word, provider)`
3. **词根词缀 + 同族词**：
   - `provider=api`：尝试从有道 `ec.word[0].wfs` 提取同族词，词根词缀留空
   - `provider=local`：调用 LM Studio 生成 JSON `{"roots": "...", "kin": "..."}`
4. **例句高亮词**：默认填单词本身

### 新增服务 `services/dictionary.py`

- `fetch_dictionary(word) -> dict`：调用有道，返回 `{ ipa, pos, cn, kin }`
- `fetch_roots_kin_local(word) -> dict`：调用 LM Studio，返回 `{ roots, kin }`
- 复用 `examples.py` 中的 `_http_json`、`_lmstudio_model_name`、`_extract_json`

### 错误处理

- 有道请求失败 → ipa/pos/cn/kin 留空，不报错
- 例句获取失败 → example_en/example_zh 留空
- 本地模型不可用 → roots/kin 留空
- 整体接口始终返回 200，各字段为空表示未获取到

## 前端设计

### 弹窗改造

在 `Admin.vue` 的单词输入行，单词输入框右侧增加：

- **数据源下拉选择器**：在线词典 / 本地模型（默认在线词典）
- **"自动填充"按钮**

布局：
```
单词 *
[例如 intestine          ] [自动填充] [在线词典 ▼]
```

### 交互逻辑

1. 点击"自动填充"时校验 `form.word` 非空，否则提示"请先输入单词"
2. 按钮显示"填充中…"并禁用
3. 调用 `POST /api/words/lookup`，传 `{ word: form.word, provider: 选中值 }`
4. 成功后填充表单：仅填充返回值非空的字段，不覆盖用户已输入内容
5. 提示"已填充 N 个字段"
6. 失败提示"自动填充失败，请手动填写"

### 编辑模式

编辑模式下（`editingId` 有值）同样显示按钮，允许重新填充。

### API 封装

在 `frontend/src/api/index.js` 新增：
```js
export const lookupWord = (data) =>
  api.post('/words/lookup', data, { timeout: 30000 })
```

## 数据源映射

| 字段 | 在线词典 (api) | 本地模型 (local) |
|------|----------------|------------------|
| ipa | 有道 usphone | —（固定用有道）|
| pos | 有道 tr[].pos | —（固定用有道）|
| cn | 有道 tr[].tran | —（固定用有道）|
| roots | 留空 | LM Studio 生成 |
| kin | 有道 wfs（词形）| LM Studio 生成 |
| example_en | 有道/词典API | LM Studio |
| example_zh | 有道/MyMemory | LM Studio |
| example_hw | 默认单词 | 默认单词 |

## 验收标准

- [ ] 输入单词后点击"自动填充"，音标/词性/中文释义被有道数据填充
- [ ] 选择"在线词典"时，例句来自有道/词典API
- [ ] 选择"本地模型"且 LM Studio 可用时，例句和词根/同族词由本地模型生成
- [ ] 本地模型不可用时，相关字段留空，不报错
- [ ] 已手动输入的字段不会被空值覆盖
- [ ] 编辑模式下按钮可用
