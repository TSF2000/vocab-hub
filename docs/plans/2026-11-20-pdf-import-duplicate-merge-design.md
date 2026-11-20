# PDF 导入同词多条目合并方案

- 日期：2026-11-20
- 代码基线：当前 master（`backend/app/routers/import_pdf.py`、`backend/app/services/pdf_import.py`）
- 范围：只做方案设计，不改代码、不改数据
- 数据核实：只读查询现网 `vocab_hub`（words 932 条 / 7 个 List），只读阅读截图与源码

---

## 1. 结论摘要

1. **判重键用「规范化表面形式」，不引入词形还原**：NFKC → 全角转半角 → 弯引号统一 → 空白折叠 → 小写。大小写差异自动合并；空格/连字符写法差异只提示不自动合并；词形变化（`depict/depicts/depicted`）不自动合并（雅思词表里 `economic/economical`、`historic/historical` 都是独立考点，词形还原的误合并代价远高于收益）。
2. **合并发生在预览和提交两个阶段，共用同一个纯函数**。预览负责让用户看到并编辑最终结果；提交负责挡住绕过前端、手工添加、脚本导入等旁路，保证「同一 norm_key 只落一条」。
3. **`pdf 原释义 > 人工编辑 > 本地词典 ECDICT`**。词典只补空，不覆盖 PDF，也不默认追加义项；覆盖必须是用户显式选择。
4. **同一词性的多义项按「义项原子」去重后顺序拼接，不同词性分桶，绝不跨词性合并**。词性↔义项的对应关系需要结构化存储，否则入库就被拍平成一条字符串——这正是当前 `smash` 这种数据「打碎,粉碎,撞破,撞击；打碎,粉碎,撞破,撞击,巨大成功,爆款」读起来重复又不知所云的原因。
5. **推荐路径 B**：合并算法 + 预览 UI + `words.norm_key` 列 + `words.senses_data` JSON 列 + `word_sources` 来源表。改动集中、迁移幂等、不破坏 `cn` 的现有消费方（练习选项、TTS、导出都读 `cn`）。
6. **现网数据不需要一次性清理**：`lower(trim(word))` 分组实测 0 组重复。只提供只读审计脚本，未来若出现重复再跑带 `--apply` 的合并脚本。

---

## 2. 现状核实

### 2.1 当前导入链路

| 环节 | 位置 | 行为 |
|---|---|---|
| 解析 | `backend/app/services/pdf_import.py:179` `parse_pdf()` | 每条产出 `seq / word / pos[] / cn / ipa=""`，**不解析例句** |
| 词典补空 | `backend/app/routers/import_pdf.py:47` `_fill_from_dict()` | 仅在 `ipa/pos/cn` 为空时用 ECDICT 填，不覆盖 |
| 库内查重 | `backend/app/routers/import_pdf.py:110` + `crud.word_index()` | `lower(word)` 建索引，命中则 `status=duplicate` + `existing_id` |
| 同文件查重 | `backend/app/routers/import_pdf.py:118-130` | 命中直接追加 `level=error`「与本文件第 N 条单词重复」，**整条不可导入** |
| 提交 | `backend/app/routers/import_pdf.py:157` `commit_pdf()` | `skip / overwrite(existing_id) / insert`；insert 前再用 `get_word_by_word()` 全局查一次 |
| 覆盖 | `backend/app/crud.py:566` `overwrite_import_word()` | 只改 `seq/ipa/pos/cn/source`，**不改 `list_no`** |

截图对应的是「库内已存在」分支：#54 `depict` 标「重复 / 库内已存在(List 21)」，需要勾「覆盖」才计入导入，页脚「将导入 127 条 · 跳过 1 条」。也就是说**同词跨 PDF 时，当前是「丢掉新释义」或「整条顶掉旧释义」二选一，没有合并**。

### 2.2 字段模型能承载什么

`backend/app/models.py:11-36` `Word`：

- `cn` 是**单个 Text**，多个词的释义靠 `；` 拼在一起；
- `pos` 是 JSON 数组，与 `cn` 的义项**没有显式对应关系**；
- `source` 是**单个字符串**，一个词只能记一个来源 PDF；
- `example_en/zh/hw` 存在，但 PDF 解析器不产出，`ImportEntry`（`backend/app/schemas.py:250`）也没有这三个字段，所以导入链路目前拿不到例句；
- 没有英文释义列；
- `word` 上没有唯一约束，只有普通索引。

### 2.3 现网数据实测（只读）

```
words 932 条；有 ipa 931 / 有 cn 932 / 有例句 932 / 有 pos 929 / 有词根 932
lower(trim(word)) 分组后重复组数：0
去掉空格与连字符后分组（L2 弱键）重复组数：0
含空格 5 条（如 "Wire transfer"）；含连字符 18 条（如 "kick-start"、"X-rated"）；含大写 0 条
不含 ASCII 可打印字符以外的词：0 条（无全角/重音符词，NFKC 不会造成额外合并）
source 共 7 个值（List 19.pdf ~ List 25.pdf）
words 表排序规则：utf8mb4_unicode_ci（大小写、重音均不敏感）
```

结论：**当前库是干净的**，问题只存在于导入入口和未来的旁路写入（`crud.create_word` 手工添加没有任何查重，`backend/app/crud.py:263`）。

---

## 3. 关键设计决策

### 3.1 什么算「同一个词」

分四层，只有 L1 自动合并：

| 层 | 规则 | 处理 |
|---|---|---|
| L0 规范化 | NFKC；全角→半角（包括 `，；（）`）；弯引号 `’‘`→`'`；连字符族 `‐‑‒–—−`→`-`；连续空白→单空格；去首尾空白与尾部句点 | 所有比较的基础 |
| L1 强键（自动合并） | L0 + `lower()`；保留空格与连字符的差异 | 直接合并，合并后仍可展开查看明细 |
| L2 弱键（仅提示） | L1 去掉空格与连字符（`cost effective` = `cost-effective` = `costeffective`） | 标「疑似同一词的不同写法」，**只提示、不自动合并**；现网 L2 重复 0 组，先不引入额外勾选交互 |
| L3 词形（仅提示） | 经 ECDICT `exchange` / `dict_forms` 反查同一 lemma | 标「疑似同源词形」，**不自动合并** |

补充约定：

- **大小写**：判重用 L1 小写键，显示形式保留原样。现网有 `X-rated`、`Wire transfer`，统一小写会破坏术语外观。显示形式取「出现次数最多的写法，平票取最早出现」。
- **连字符**：`kick-start` 与 `kick start` 不自动合并（`re-create`/`recreate` 是不同词）。只提示。
- **短语**：整串规范化后比对，不做词序或介词归一（`in spite of` ≠ `despite`）。`WORD_RE`（`pdf_import.py:20`）已允许空格、撇号、连字符、句点，长度受 `word VARCHAR(255)` 限制。
- **不做的事**：不做编辑距离模糊匹配（PDF 错字会被误合，宁可留两条让人看见）；不做同义义项合并（`描述` 与 `描写` 是两个义项，保留）。

### 3.2 各字段的合并规则

| 字段 | 合并规则 | 冲突裁决 |
|---|---|---|
| `word`（显示） | 取出现次数最多的写法，平票取最早 | PDF 原样优先，改小写不算「修正」 |
| `norm_key`（新增） | L1 计算值，落库建普通索引 | — |
| `ipa` | 取第一个非空：PDF 有则用 PDF，否则词典补 | 与现有 `_fill_from_dict` 一致，**只补空、不覆盖**。当前解析器不产出音标（`ipa=""`），所以实际总是词典补；若将来解析出音标，以 PDF 为准，词典不反向覆盖 |
| `pos` | 各来源词性取并集、保持首次出现顺序；`adj.→a.`、`adv.→ad.` 仅用于判重，不改写入值 | PDF 优先，词典只补 PDF 完全缺失的词性 |
| `cn` | 按词性分桶，桶内义项原子去重后按来源顺序拼接 `；`，**不加词性前缀**（保持现有展示与 TTS 口径） | PDF 释义永不删除；词典只在「该词性下无任何义项」或用户显式勾选「补充词典释义」时追加 |
| `senses_data`（新增） | JSON：`[{"pos":"vt.","cn":["描述","描写"],"sources":["IELTS26.pdf#54"]}]` | 与 `cn` 双写，`cn` 仍是渲染权威 |
| 英文释义 | **本期不入库**：`Word` 无此列，PDF 也不产出；ECDICT 的 `definition` 继续只在词典页可查 | — |
| `example_en/zh` | 取首个非空，不覆盖已有例句（PDF 当前不带例句） | 已有库内例句优先 |
| `roots/roots_data/kin` | 不参与合并，保留主记录原值 | — |
| `source` | 保留主记录原来源，**不拼接多个文件名** | 避免污染 `crud.list_sources()` 与 `Word.source.in_(sources)` 筛选 |
| 来源清单（新增） | `word_sources(word_id, source, list_no, seq, created_at)`，唯一键 `(word_id, source, seq)` 保证重复导入幂等；一条词可挂多份 PDF | 预览里按来源展示，库内可追溯 |
| `list_no / seq` | 保留主记录；库内已有则沿用已有 `list_no`，批内新词取最早出现的 `seq` | 不改归属，避免已布置作业的 List 少词、教师统计跳变 |

顺带修掉一个现存小 bug：`overwrite_import_word()` 会把 `source` 改成新 PDF 但不改 `list_no`，导致「List 20 的词，来源显示 IELTS26.pdf」。新语义下主记录两者都不动。

### 3.3 同一词性下的多个义项

1. **切分粒度**：`_parse_block()`（`pdf_import.py:153`）内部已经按词性前缀分段，但它当前只把结果压成 `pos[] + cn` 两个字段返回，配对被丢弃。实现时让解析器额外产出 `senses: [{"pos":"vt.","cn":"描述,描写,描绘"}]`（`cn` 文本本身不变），再由 `word_merge` 把每段按 `，,、;；/` 切成原子义项。**存量数据没有这个结构**，用 `split_by_pos(cn, pos)` 回推：按括号深度为 0 处的 `；` 切段，再按顺序与 `pos` 逐项配对；段数与 `pos` 数不一致时，多出的段归入「其他」桶，不猜测。
2. **去重键**：原子义项 trim、去首尾标点、全角半角统一后比较；完全相同即合并。
3. **包含关系不合并**：`描绘` 与 `描绘，描画` 同时存在时保留较长的，并记一条 `merge_notes`「已省略被覆盖的短义项：描绘」，避免把义项拆碎。
4. **排序**：PDF 来源按出现顺序在前，词典补充在后；同一词性上限 8 个原子义项、整词上限 20 个，超出截断并标 `…`。
5. **无词性的来源**：单独归入「其他」桶，排在最后，不猜测词性。
6. **跨词性绝不合并**：`smash` 的 `v. 打碎` 与 `n. 打碎（声）` 是两个义项，允许同一中文串出现在不同词性桶里。

### 3.4 冲突时以谁为准

优先级：**PDF 原文 > 人工编辑过的库内记录 > 本地词典 ECDICT > 在线补全**。

- 库内已有记录被命中时，默认动作从「覆盖」改为 **`merge`（追加去重新义项，保留人工润色）**；`replace` 才是全字段覆盖，前端需二次确认。现在的「勾选覆盖」直接调 `overwrite_import_word`，会把人工改过的释义冲掉，这是本次要修的冲突语义。
- 词典默认只补空（`_fill_from_dict` 现有约定不变）。默认不追加 ECDICT 义项，因为它的 `translation` 是多行全义项（含生僻义），会稀释考点词表的可背诵性。需要时可逐条勾「补充词典释义」，预览里以差异色展示将被追加的义项。

### 3.5 去重发生在预览阶段还是提交阶段

**两个阶段都要，且共用同一个纯函数 `merge_entries()`**：

- 只在提交阶段合并 → 预览显示 128 条、实际入库 118 条，用户在合并前无法发现「词性错位」「解析串行」等问题，违背本项目「先预览校验再写入」的既有原则。
- 只在预览阶段合并 → `POST /api/import/pdf/commit` 可被直接调用绕过；`crud.create_word` 手工添加、`scripts/import_data.py` JSON 导入都不经预览，重复照样进库。
- 预览负责「建议 + 可编辑」，提交负责「以编辑后的值为准，再做一次 merge-on-write 幂等」。预览返回的 `existing_id` 只作参考，提交时服务端按 `norm_key` 重新查，不信任客户端 id。
- **查重一律走 Python 侧的精确 `norm_key` 索引，不用 SQL 等值比较**：`words` 表排序规则是 `utf8mb4_unicode_ci`，大小写和重音都不敏感，`WHERE norm_key='resume'` 会命中 `résumé`，与 L1 规则不一致。索引由 `crud.word_merge_index()` 一次性加载（现网 932 行，与现有 `word_index()` 同量级）。
- **`senses` 是客户端可编辑的派生结构**：预览返回，前端原样回传；提交时优先用它，缺失或与 `cn/pos` 对不上时用 `split_by_pos(cn, pos)` 重建，保证直接调接口也能工作。

---

## 4. 整合前后对照示例

### 4.1 同一 PDF 内重复（截图里的 `depict` 形态）

**整合前**（预览两行，第 2 行现在会直接判 error 不可导入）：

| 序号 | 单词 | 词性 | 中文释义 | 来源 |
|---|---|---|---|---|
| 54 | depict | vt. | 描述,描写,描绘 | IELTS26.pdf |
| 88 | depict | vt. / n. | 描绘,描画；描绘,描摹 | List 20.pdf |

**整合后**（一条，`merged_count=2`，预览可展开明细）：

```
单词      depict                   音标  /dɪˈpɪkt/（词典补空）
词性      vt. / n.
中文释义  描述，描写，描绘，描画；描绘，描摹
senses    vt. → 描述 / 描写 / 描绘 / 描画
          n.  → 描绘 / 描摹
来源      IELTS26.pdf #54 · List 20.pdf #88
归属      List 20（已存在，本次不新增）
```

库内只有 1 条记录；`List 26` 实际新增 127 条而不是 128 条，页脚显示「将导入 127 条 · 1 条并入已有词条」。

### 4.2 跨词性义项（现网真实数据 `smash`）

**整合前**（`words.id=927`，读起来像重复）：

```
pos = ["v.","n."]
cn  = 打碎,粉碎,撞破,撞击；打碎,粉碎,撞破,撞击,巨大成功,爆款
```

**整合后**：

```
pos  = ["v.","n."]
senses = v. → 打碎 / 粉碎 / 撞破 / 撞击
         n. → 打碎（声） / 撞击（声） / 巨大成功 / 爆款
cn   = 打碎，粉碎，撞破，撞击；打碎（声），撞击（声），巨大成功，爆款
```

`cn` 保持可朗读、可作为练习选项；前端在有 `senses_data` 时按「vt. 描述，描写…；n. 描绘…」分桶渲染，学生一眼能看出哪个义项属于哪个词性。

### 4.3 冲突裁决示例

| 字段 | PDF 来源 A | PDF 来源 B | 词典 ECDICT | 合并结果 |
|---|---|---|---|---|
| `cn` | vt. 巨大的,广大的（immense） | — | adj. 巨大的；广大的；无限的；非常好的 | PDF 全保留，词典义项不追加 |
| `ipa` | `/ɪ'mens/`（排版噪声） | — | `/ɪˈmens/` | 当前解析器不产音标，直接取词典值；若解析器后续产出音标，只补空不覆盖 |
| `pos` | 空 | — | `["a."]` | 用词典补 `a.` |
| 库内已有 | — | — | — | 人工改过的 `cn` 不被 `merge` 覆盖，仅追加新义项 |

---

## 5. 实现路径

### 路径 A：只在导入链路做「词级合并」（不改表）

- 新增 `backend/app/services/word_merge.py`：`norm_key()`、`split_senses()`、`merge_entries(entries, existing_index)` 三个纯函数。
- `preview_pdf` 调一次，把同 key 条目折叠成一条并带 `merged_count / sources / merge_notes`；同文件重复不再报 error。
- `commit_pdf` 再调一次；`action` 增加 `merge`；库内命中时按义项追加去重，而不是丢弃或整条覆盖。
- 数据模型不变：`cn` 单串、`pos` 数组、`source` 单值（取主来源），多来源只在预览展示。
- 前端改 3 处：预览表格状态与展开行、统计条、提交映射。

能力边界：**只解决「条数」，不解决「词性↔义项对应」**——不同词性的义项仍被压成一条字符串，来源不可追溯，下次导入无法知道某条义项来自哪份 PDF。而这恰恰是用户说的「不丢关键区别」。

### 路径 B（推荐）：A + 结构化义项 + 来源清单

在 A 之上增加：

1. **迁移（幂等，走 `backend/app/database.py:232` 的 `_add_column` / `_ensure_index`）**
   - `words.norm_key VARCHAR(255) DEFAULT ''` + 索引 `ix_words_norm_key`
   - `words.senses_data TEXT`（MySQL 用可空无默认值，沿用 `roots_data` 的处理，见 `database.py:98-105`）
   - 新表 `word_sources(id, word_id, source, list_no, seq, created_at)`，唯一键 `(word_id, source, seq)` + 索引 `(source)`
   - 回填任务：为 932 行计算 `norm_key`，用 `cn + pos` 按 3.3 规则重建 `senses_data`，并按 `source/list_no/seq` 补一条 `word_sources`；全部可重复执行
2. **接口**
   - preview 每条返回 `norm_key / merged_count / sources[] / sense_groups[] / merge_notes[]`
   - commit 的 `ImportEntry` 增加 `norm_key / senses / action: insert|merge|replace`
   - `WordOut` 增加 `senses` 与 `sources`（默认空数组，老前端不受影响）
3. **前端渲染**：`WordSearch.vue:152-153` 在 `senses` 非空时按词性分桶展示，否则回落 `pos + cn`；`Quiz.vue` 选项仍用 `cn`，不改。

代价（按改动面衡量，不给工期）：

- 新增/修改文件约 10 个：`services/word_merge.py`、`services/pdf_import.py`、`routers/import_pdf.py`、`schemas.py`、`models.py`、`database.py`、`crud.py`、`Admin.vue`、`WordSearch.vue`、`scripts/audit_word_duplicates.py`
- 代码量约 900–1200 行（含单元测试），1 次迁移含 2 列 + 1 表 + 3 索引 + 1 个回填
- 回归面：词库列表/搜索、PDF 导入预览与提交、导出脚本 `export_data.py` / `import_data.py`（两者按列名读写，缺列自动忽略/取默认值，不改也不报错；只有需要导出 `senses_data` 时才要补列）、练习出题（只读 `cn`，应无感）
- 风险：中。主要是迁移与多页面渲染；数据规模 932 词、单管理员，回滚只需保留 `senses_data` 不用（`cn` 始终权威）

### 路径 C：B + 人工合并审校工作台

预览后进入独立审校页：手动拆分/合并、拖动排序、指定主来源、批量确认，再落库。

- 额外代码量约 500–800 行 + 1 个新页面 + 审校状态管理
- 价值场景是「多人协作编词库」或「按义项出题」；当前 932 词、单管理员，投入产出比低
- 建议作为 B 之后的可选增强，不作为本轮

### 对比与推荐

| 维度 | A | B（推荐） | C |
|---|---|---|---|
| 每词一条记录 | 是 | 是 | 是 |
| 词性↔义项可区分 | 否（仍是一条 cn） | 是 | 是 |
| 来源可追溯 | 否 | 是 | 是 |
| 数据库迁移 | 无 | 2 列 + 1 表 | 同 B |
| 改动面 | 小 | 中 | 大 |
| 回归风险 | 低 | 中 | 中高 |

**推荐 B**。A 可以作为「第一期先止血」，但不要长期停在 A：本次问题的根因是「词性↔义项在入库第一步就被拍平」，只改合并算法会把这个结构缺陷固化下来，后续要再拆一次 `cn` 反而更贵。

---

## 6. 已有数据是否需要一次性清理

**不需要强制清理**，但要做三件低风险的事：

1. **只读审计（必须先做）**：`scripts/audit_word_duplicates.py` 只读输出三类候选——
   - L1 强键重复（当前 0 组）
   - L2 弱键变体（空格/连字符差异，如未来出现 `cost effective` 与 `cost-effective`）
   - L3 同 lemma 词形（如 `depict` 与 `depicted`）
   
   审计结果决定要不要跑第 3 步。
2. **幂等迁移 + 回填**：加列、加表、为存量行算 `norm_key`、按现有 `cn + pos` 重建 `senses_data`。回填对已有 `cn` 只做「分桶 + 标注来源」，**不改写 `cn` 文本**，因此显示零变化。
3. **仅在审计发现重复时执行**：`scripts/merge_duplicate_words.py --dry-run|--apply`
   - 主记录 = 最小 `list_no`、同 list 取最小 `id`
   - 合并 `cn/pos/senses_data`，来源写入 `word_sources`，被合并行 `deleted_at` 置时间戳
   - 引用迁移（这是关键，不能只删行）：
     - `word_marks`：`(user_id, word_id, kind)` 有唯一约束，需先去重再改 `word_id`，保留 `wrong_count` 较大、`due_at` 较早者
     - `practice_questions.word_id`：直接改指主记录；题目 payload 已含选项快照，历史展示不受影响
     - `assignment_items`：`(assignment_id, word_id)` 唯一，同一作业内需删多余行并保留最早 `seq`
   - 事务 + 先备份 + 写审计日志，`--apply` 前必须 `--dry-run` 通过

**不建议**给 `words.word` 加强制唯一索引：软删行会继续占用键，历史大小写变体会让迁移直接失败。用 `norm_key` 普通索引 + 提交事务内查重即可；单管理员场景下并发风险可接受，必要时对命中行 `with_for_update()`。

---

## 7. 边界与已知限制

| 场景 | 处理 |
|---|---|
| 一词多音（`record` n./v.） | `ipa` 单列只能存一个；多个来源音标不同时保留第一个，其余写进 `merge_notes`，列为已知限制 |
| 同一词想同时属于 List 20 和 List 26 | 本期不做多对多词表成员；主记录留在最早 List，预览明确提示「该词已存在于 List 20，本次不计入 List 26」 |
| PDF 错字（`enviroment`） | 不做模糊合并，按两个词导入，靠人工修正 |
| 同词但释义完全冲突（`bank` 河岸/银行） | 全部保留，按词性分桶；不判断「哪个是对的」 |
| 用户手工把合并后的 `cn` 改乱 | `senses_data` 与 `cn` 双写；提供 `rebuild_senses(word)` 以 `cn` 为准重建结构 |
| 前端直接调 commit（绕过预览） | 提交阶段 merge-on-write 兜底，同 token 重复提交结果幂等 |
| 手工添加 / 脚本导入 | 后续接入同一个 `merge_entries()`；本期至少给 `crud.create_word` 加 norm_key 命中返回 409 + `existing_id` |

---

## 8. 验收标准

1. 同一 PDF 内同词两条：预览折叠为一条、`merged_count=2`、不再出现 error；提交后库内 1 条。
2. 跨 PDF 同词：默认 `merge`，`cn` 追加去重且不覆盖人工编辑；选 `replace` 有二次确认。
3. `depict`、`smash` 两个样例的合并结果与第 4 节完全一致（作为单测固定用例）。
4. 大小写变体自动合并；空格/连字符变体只提示；`depict/depicted` 不自动合并。
5. 直接对 `/api/import/pdf/commit` 重复提交同一批，`words` 行数不变。
6. 932 词基线：`source` 分组统计不变、`list_sources` 无新增伪来源；练习出题与 TTS 朗读文本保持不变。
7. 审计脚本在现网返回 0 组强键重复。

---

## 9. 实施清单（路径 B）

| 阶段 | 内容 | 完成标志 |
|---|---|---|
| 1 | `services/word_merge.py` 三个纯函数 + 单测（含 `depict`/`smash`/括号内逗号/词性缺失用例） | 单测通过，不接任何路由 |
| 2 | 迁移 + 回填（`norm_key`、`senses_data`、`word_sources`） | 迁移可重复执行两次无报错 |
| 3 | preview 合并 + 返回结构扩展；同文件重复由 error 改为 merge | 接口返回样例与第 4 节一致 |
| 4 | commit merge-on-write + `action` 三态 + 幂等 | 重复提交行数不变 |
| 5 | 前端预览：合并标签、展开明细、统计口径、提交映射 | 截图场景可完整走通 |
| 6 | 前端展示：`WordSearch` 按 `senses` 分桶渲染，缺口回落 `cn` | 老数据展示无变化 |
| 7 | 只读审计脚本 `scripts/audit_word_duplicates.py`；合并脚本仅在审计发现重复时再补（本轮审计结果为 0 组，不预先编写高风险写库脚本） | 现网 dry-run 输出 0 组 |

---

## 附：本次只读核实命令

```sql
-- 现网重复检查（结果 0 行）
SELECT lower(trim(word)) k, count(*) c FROM vocab_hub.words
WHERE deleted_at='' GROUP BY k HAVING c>1;

-- L2 弱键（去掉空格/连字符）检查（结果 0 行）
SELECT replace(replace(lower(trim(word)),'-',''),' ','') k, count(*) c
FROM vocab_hub.words WHERE deleted_at='' GROUP BY k HAVING c>1;

-- 字段覆盖度（932 / 931 / 932 / 932 / 929 / 932）
SELECT count(*) total, sum(ipa<>'') with_ipa, sum(cn<>'') with_cn,
       sum(example_en<>'') with_ex, sum(pos<>'[]' AND pos<>'') with_pos,
       sum(roots<>'') with_roots FROM vocab_hub.words WHERE deleted_at='';
```
