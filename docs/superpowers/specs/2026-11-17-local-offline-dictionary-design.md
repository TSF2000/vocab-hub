# 本地离线词典方案（覆盖大多数英语单词）

> 调研日期：2026-11-17
> 范围：只读调研与方案设计，不改动既有代码与数据。
> 结论基于对当前代码的阅读，以及在本机对 ECDICT 真实数据的建库与查询实测（环境与复现方式见附录）。

## 1. 结论摘要

1. **主数据源选 ECDICT 全量（770,611 条）**。它是目前唯一同时满足「英汉释义 + 音标 + 词频 + 考试标签 + 词形变化 + 宽松许可」的离线词典，实测建库 **186.9 MB、耗时 8.3 秒**，精确查询 **0.005 ms**。
2. **不扩展 `words` 表，新建独立表 + 独立数据库文件** `backend/data/dict.db`。`words` 是「学习词表」模型（`list_no`/`seq`/`source`），词典是「只读参考层」；混在一起会污染来源筛选、练习抽词、熟词/错题关联，并让启动时的音频预热对 77 万词发起 TTS。
3. **词典是查询兜底与补全数据源，不替换现有 PDF 词表**。PDF 导入仍以 PDF 释义为准，词典只补空缺（音标、词性），不覆盖人工/资料内容。
4. **不做本地 mp3 批量预生成**。77 万词英文 + 中文释义约需 19 GB 磁盘和 2–4 天生成时间；改为「在线 edge-tts 按需生成 + 本地缓存」，前端在离线/失败时退回浏览器 `speechSynthesis`。
5. **中文检索用 FTS5 `unicode61` + 前缀查询，不用 trigram**。实测 trigram 对 2 个汉字的查询直接返回空（"苹果" 查不到 "苹果树"），在本项目的中文释义场景不可用；`unicode61` 配合 `苹果*` 可命中，短词/中缀再退回 `LIKE`（77 万行全表扫描实测仅 7 ms）。
6. **分三阶段**：3.7 万条考试+常用词 MVP（16 MB / 2.3 秒建库）→ 77 万全量（187 MB / 8.3 秒）→ 可选 Wiktionary/WordNet 增强。MVP 即可覆盖雅思/四六级与日常阅读，全量解决「任意输入都有结果」。

## 2. 现状核实

### 2.1 `words` 表与数据规模

`backend/app/models.py` 中的 `Word` 是典型的学习词表结构：

| 字段 | 用途 | 对词典场景的问题 |
|---|---|---|
| `list_no` / `seq` | 词表编号与词内序号，`list_no` 非空 | 词典条目无 List 概念，只能伪造 |
| `word` | 单词/词组 | 无规范化检索键，大小写与变体需额外处理 |
| `ipa` / `pos` / `cn` | 音标、词性 JSON、中文释义 | 单值字段，无法承载多义项、多词性结构 |
| `roots` / `roots_data` / `kin` | 词根词缀与同族词 | 词典数据没有这些内容 |
| `example_en` / `example_zh` / `example_hw` | 例句 | ECDICT 不提供例句 |
| `source` | 原始资料文件名 | 词典条目没有对应 PDF |
| `created_at` | 创建时间 | 与词频、考纲标签无关 |

实际规模（读取 `backend/data/vocab.db`）：**932 词、7 个 List（List 19–25）、932 条有例句、927 条有音标**，数据库文件 856 KB。当前是「小而精」的学习词库，不是通用词典。

### 2.2 单词查询与发音链路

- 列表与搜索：`GET /api/words` → `crud.list_words()`，搜索用 `Word.word LIKE '%kw%' OR Word.cn LIKE '%kw%'`（`backend/app/crud.py`）。932 行时无问题，77 万行时每次输入都会变成两次全表扫描。
- 音标：`backend/app/services/phonetic.py` 先请求有道 `jsonapi`，再退回 `dictionaryapi.dev`；启动时由 `main.py` 的后台线程 `backfill_missing_ipa()` 补全。
- 发音：`backend/app/services/audio.py` 用 edge-tts 生成 mp3，按 `slug(word)` 存到 `backend/audio/word/`；启动时 `_prewarm_audio()` 会遍历**全部** `words.word` 与 `words.cn` 预生成。
- 音频接口按 `word_id` 提供：`/api/words/{id}/audio`、`/cn-audio`、`/example-audio`。词典条目没有 `word_id`，需要按单词文本提供新接口。
- 前端 `frontend/src/views/WordSearch.vue` 展示：单词、音标、词性、中文释义、例句、词根词缀、来源与序号；点击行播放 `/api/words/{id}/audio`。

### 2.3 PDF 词表导入

- `backend/app/routers/import_pdf.py`：`preview` 接收 PDF → `services/pdf_import.py` 按三栏布局解析 → 用 `crud.word_index(db)` 做库内重复检测 → 返回逐条状态；`commit` 写入 `words`，并后台生成音频、音标、中文释义音频。
- `validate_entry()` 会把「库内已存在」标为 `warn` 并带上 `existing_id`；`commit` 支持 `insert / overwrite / skip`。
- 关键点：解析结果**只产出 word / pos / cn**，音标为空，靠导入后的在线补全；这正是离线词典最适合接管的部分。

### 2.4 结论：现有架构不能直接承载词典

除了语义不匹配，还有三个硬性冲突：

1. `main.py` 启动预热会对 `words` 全表生成音频，混入 77 万条会直接触发海量 TTS 请求。
2. `crud.list_words()` 的 `LIKE '%kw%'`、`list_sources()` 的分组统计、`word_index()` 的全量加载都会随行数线性恶化；PDF 预览每次都要构建全量索引。
3. 练习、熟词、错题都以 `word_id` 关联 `words`，词典条目会污染抽词范围与统计口径。

## 3. 候选数据源评估

### 3.1 对比总表

| 数据源 | 收录量 | 体积（原始） | 中文释义 | 英文释义 | 音标 | 词性 | 词形变化 | 例句 | 词频 | 许可 |
|---|---|---|---|---|---|---|---|---|---|---|
| **ECDICT** | 770,611 条 | CSV 65.9 MB；官方 SQLite 191.0 MB | 有（99.8%） | 有（20.9%） | 有（28.3%，高频词 95%） | 字段为空，需从释义前缀解析 | 有（18.5 万条映射） | 无 | BNC + 当代语料库排名 | 仓库 MIT |
| **WordNet 3.1** | 155,287 词 / 117,659 同义词集 | 约 30–40 MB（估算） | 无 | 有（简短释义） | 无 | 有 | 部分（形态关系） | 无 | 无 | Princeton WordNet License（宽松） |
| **Kaikki / Wiktextract（英文版）** | 1,396,111 个不同词形 | 后处理 JSONL 3.2 GB；全语言原始 24.8 GB | 有（translations 字段，覆盖不均） | 有 | 有（大量条目） | 有 | 有 | 有 | 无 | CC BY-SA + GFDL（传染性） |
| **CMUdict** | 134,000 词 | 约 3–4 MB 文本（估算） | 无 | 无 | ARPAbet，需转 IPA | 无 | 无 | 无 | 无 | BSD 风格（可再分发） |
| **wordfreq** | 英语 large 词表（Zipf ≥ 1.0） | 数十 MB | 无 | 无 | 无 | 无 | 无 | 无 | 有（多语料融合） | 代码 Apache-2.0；数据 CC BY-SA 4.0 |
| **COW（中文 Open WordNet）** | 42,312 同义词集 / 61,533 词 | 小 | 有（同义词集级） | 有 | 无 | 有 | 无 | 无 | 无 | WordNet License |

### 3.2 逐个取舍

**ECDICT —— 应当作为唯一主库。**
优势不只是「有中文」，而是它把学习者真正会用到的元数据放在了一张表里：考纲标签（`zk/gk/cet4/cet6/ky/toefl/ielts/gre`）、柯林斯星级、牛津 3000 标记、BNC 与当代语料库两个词频排名、以及 `exchange` 词形变化。实测 IELTS 标签 5,040 条、CET4 3,849 条，足够直接生成考试词表。
它的短板也很明确，必须在上层处理：
- `pos` 字段在官方数据中**全部为空**（实测 0 条非空），词性只能从 `translation` 的 `n.` / `vt.` / `a.` 前缀解析；
- 音标总覆盖率只有 28.3%，但 **前 2 万高频词覆盖 95.4%**，说明它对学习场景够用、对生僻词不够；
- 中文释义偏「简明」，带 `[医]`、`[计]` 等领域标记，且换行是字面量 `\n`（反斜杠 + n），导入时要转换；
- 部分音标使用西里尔字母 `ә`（U+04D9）而非 `ə`（U+0259），需归一化；
- `detail`（例句扩展）与 `audio`（读音 URL）两列在官方库中基本为空（实测 1 条 / 0 条），不要指望 ECDICT 提供例句和音频。
许可方面，仓库 `LICENSE` 为 MIT，但内容是多年聚合（含 cdict、考试词表、WordNet 英文释义等）。自建自用没有问题；若要公开分发衍生数据库，保留 MIT 与来源说明，并自行复核上游条款。

**WordNet —— 可选增强，不做主库。**
155,287 词、117,659 同义词集、206,941 个词义，英文释义质量稳定，同义/上下位关系是 ECDICT 没有的。但它没有中文、没有音标、没有例句，且 ECDICT 已有 16 万条英文释义，单独引入的边际收益有限。适合后续做「英文释义 + 同义词」区块。

**Kaikki / Wiktionary 抽取 —— 数据最全，但不建议首期引入。**
1,396,111 个词形、3.2 GB JSONL，字段覆盖释义、音标、词源、例句、翻译，是唯一能显著超过 ECDICT 的来源。代价是：全量导入后即使裁剪字段，SQLite 也要 0.5–1.5 GB；CC BY-SA 的传染性会约束衍生库的分发方式；数据清洗成本远高于 ECDICT（多语言、多词源、嵌套结构）。建议只在「ECDICT 查不到」或「需要例句/词源」时按需引入子集。

**CMUdict —— 只用来补音标。**
134,000 词、ARPAbet、BSD 风格许可、体积可忽略。它和 ECDICT 的高频部分高度重叠，但能补上一批 ECDICT 缺音标的常用词。需要一张约 40 个音素的 ARPAbet → IPA 映射表，并处理重音（`AH0`→`ə`、`AH1`→`ʌ`）。不要用它做释义或词性。

**wordfreq —— 只用来排序，不用来释义。**
多语料融合的词频（Zipf），比 ECDICT 的单一排名更稳健，适合给搜索建议排序、给「生词难度」打分。数据是 CC BY-SA 4.0，若只在构建期生成一个排名列、不随产品分发原始数据，义务较轻；若直接打包其词表，则需署名并同许可。

**COW —— 优先级最低。**
42,312 个同义词集带中文，但 ECDICT 的中文覆盖已经 99.8%，COW 只能补充「词义级」的中文对齐，对背单词页面的直接价值有限。

### 3.3 推荐组合

- 主库：**ECDICT 全量**（释义、音标、词频、标签、词形）
- 音标补全：**CMUdict**（可选，成本极低）
- 后续增强：**WordNet**（英文释义/同义词）→ **Kaikki**（例句/词源/生僻词，按需子集）
- 排序增强：**wordfreq**（构建期生成排名，不分发原始数据）
- 暂不引入：COW

## 4. 「覆盖大多数单词」需要多大规模

### 4.1 三档规模与实测代价

实测环境：AMD Ryzen 5 7500F（6C/12T）、31.7 GB 内存、NVMe SSD、Windows、SQLite 3.37.2。数据为 npm `ecdict@0.0.4` 内置的 `ecdict.csv`（65.9 MB、770,611 行，与 GitHub master 66.0 MB 基本一致）。

| 档位 | 筛选口径 | 词条数 | 词形映射 | `dict.db` 体积 | 首次建库耗时 |
|---|---|---|---|---|---|
| 高频 1.8 万 | `frq_rank ≤ 20000` | 17,813 | 33,462 | **4.9 MB** | **1.8 s** |
| 考试 + 常用 3.7 万（推荐 MVP） | 有考纲标签，或 `frq/bnc ≤ 30000` | 36,896 | 50,103 | **16.2 MB** | **2.3 s** |
| 全量 | 全部条目 | 770,611 | 184,799 | **186.9 MB** | **8.3 s** |

全量建库耗时拆解：CSV 解析 3.2 s + 批量插入 1.0 s + 索引与词形表 1.1 s + FTS5 构建 3.0 s。作为对照，ECDICT 官方 `stardict.db` 为 191.0 MB / 770,611 行，与自建库同一量级。

> 注意：ECDICT 的 `frq`（当代语料库排名）只有 42,231 条非零记录，`bnc` 只有 45,443 条，因此不存在「按 `frq` 取前 10 万」这种口径。4 万之后的扩展只能靠 `bnc`、考纲标签或全量导入。

> 换到 2 核云服务器 + SATA SSD，按 3–5 倍保守估计，全量建库约 30–45 秒；机械盘可能 2–5 分钟。这是一次性成本，且可在部署脚本里完成，不阻塞服务启动。

### 4.2 查询性能（实测，暖缓存）

| 操作 | 全量 77 万 | 3.7 万 MVP |
|---|---|---|
| `headword` 精确查询 | 0.005 ms | 0.005 ms |
| 词形反查（`gave` → `give`） | 0.003 ms | 0.003 ms |
| 前缀建议 + 按词频排序 | 3–6 ms | 3–11 ms |
| 中文 FTS5 精确/前缀 | 0.01–0.05 ms | 0.01 ms |
| 中文 `LIKE '%词%'` 全表扫描 | 7.1 ms | 5.4 ms |
| 首字母 `count(*)`（如 `a%`） | 40 ms | — |

冷启动第一次查询会多 50–300 ms 的磁盘读，随后进入页缓存。建议为词典连接设置 `PRAGMA cache_size=-65536`（64 MB）与 `mmap_size=268435456`，187 MB 的库在常见服务器上可以大部分常驻内存。

### 4.3 「够用」的判断

- 前 1.8 万词覆盖日常与考试文本的绝大多数词次（词频经验值：前 3 千约覆盖口语 95%，前 1 万约覆盖书面语 98%，前 2 万接近 99%；具体比例随语料变化）。
- 3.7 万条把雅思（5,040 条标签）、四六级、托福、GRE 以及 BNC 前 3 万都包含进来，是**学习场景的性价比拐点**：16 MB、2 秒建库、释义与音标基本不缺。
- 77 万条的价值不在「学」，而在「查」：覆盖专名、短语、派生形式、技术词、拼写变体，解决「输入任何词都有结果」。它的体积（187 MB）相对于现有 `vocab.db`（0.86 MB）是数量级增长，但仍在单机应用可接受范围。
- 再往上的 Kaikki 140 万条，对学习者的边际收益很小，主要增加许可与清洗成本，不建议作为目标。

### 4.4 磁盘与音频的真实代价

| 项目 | 体积 | 说明 |
|---|---|---|
| `dict.db`（全量） | 187 MB | 一次性生成，可重建，不进 git |
| 词典音频 | **0（按需）** | 只缓存实际查过的词；1 万次查询约 100–150 MB |
| 若批量预生成英文单词 | 约 7.7 GB | 77 万 × 约 10 KB |
| 若再预生成中文释义 | 约 11.5 GB | 77 万 × 约 15 KB |
| 生成时间 | 2–4 天 | 受 edge-tts 限速与失败重试约束 |

结论：批量 mp3 在磁盘和时间上都不成立，必须按需生成。

## 5. 落库方案

### 5.1 为什么新建表、新建库

**新建表**而不是扩展 `words`：`words` 的每一行都隐含「属于某个 List、有来源文件、可被练习抽中、可被标记熟词/错题」。词典条目不具备也不应具备这些语义。强行合并会让 `list_sources()`、`word_index()`、`get_words_by_lists()`、启动预热全部失真。

**新建库文件** `backend/data/dict.db` 而不是塞进 `vocab.db`：

- 词典是只读、可重建、体积大的参考数据；用户数据是小而必须备份的。分开后备份/迁移逻辑完全不变。
- 更新词典 = 替换一个文件，不影响账号、熟词、错题、练习历史。
- 即使主库切到 MySQL（`VOCAB_DB_URL`），词典仍可用本地 SQLite，无需为 77 万行维护第二套 MySQL 全文索引。

### 5.2 表结构（SQLite）

```sql
CREATE TABLE dict_entries (
  id          INTEGER PRIMARY KEY,
  headword    TEXT NOT NULL,          -- 小写规范化检索键
  word        TEXT NOT NULL,          -- 原始大小写展示形式
  sw          TEXT DEFAULT '',        -- 去非字母数字的模糊键（long-time -> longtime）
  phonetic    TEXT DEFAULT '',        -- 统一为 /.../ 的 IPA
  translation TEXT DEFAULT '',        -- 中文释义，字面量 \n 已转为换行
  definition  TEXT DEFAULT '',        -- 英文释义（仅约 21% 有值）
  pos         TEXT DEFAULT '',        -- 词性，导入时从释义前缀解析
  collins     INTEGER DEFAULT 0,
  oxford      INTEGER DEFAULT 0,
  tags        TEXT DEFAULT '',        -- zk gk cet4 cet6 ky toefl ielts gre
  bnc_rank    INTEGER DEFAULT 0,
  frq_rank    INTEGER DEFAULT 0,      -- 0 表示无排名，排序时置后
  exchange    TEXT DEFAULT '',        -- 原始词形变化串
  source      TEXT DEFAULT 'ecdict',
  license     TEXT DEFAULT 'MIT'
);

CREATE UNIQUE INDEX ux_dict_headword ON dict_entries(headword);
CREATE INDEX ix_dict_sw  ON dict_entries(sw);
CREATE INDEX ix_dict_frq ON dict_entries(frq_rank);

-- 词形反查：gave -> give，apples -> apple
CREATE TABLE dict_forms (
  form     TEXT NOT NULL,
  headword TEXT NOT NULL,
  kind     TEXT DEFAULT '',           -- p/d/i/3/r/t/s/0/1
  PRIMARY KEY (form, headword)
) WITHOUT ROWID;

-- 中文/英文全文检索（外部内容表，避免重复存储）
CREATE VIRTUAL TABLE dict_fts USING fts5(
  headword, translation,
  content='dict_entries',
  content_rowid='id',
  tokenize='unicode61'
);

CREATE TABLE dict_meta (
  key TEXT PRIMARY KEY,
  value TEXT
);  -- 数据版本、构建时间、条目数、ECDICT 提交号
```

设计要点：

- `headword` 与 `word` 分离。索引和查询都走小写 `headword`；前端展示保留 `word`。这样 `APPLE`、`Apple`、`apple` 只有一个检索键，且不需要 `COLLATE NOCASE`（在 SQLite 中对中文/Unicode 行为更可控）。
- `sw` 解决连字符/空格变体：`long-time`、`long time`、`longtime` 归一后一致，比单纯 `LIKE` 更可靠。
- `pos` 不从 ECDICT 的 `pos` 列取（实测全空），而是解析 `translation` 每行开头的 `n.` / `vt.` / `a.` / `ad.` 等前缀；可直接复用 `backend/app/services/dictionary.py` 中已有的 `_POS_PREFIX_RE` 思路。
- `translation` 中的字面量 `\n` 在导入时替换成换行；`[医]`、`[计]` 等领域标签可保留或剥离，建议保留但弱化展示。
- `dict_meta` 让前端/运维能确认「当前词典版本、构建时间、是否全量」，也便于部署脚本判断是否需要重建。

### 5.3 全文检索：选 `unicode61`，不选 `trigram`

在本机 SQLite 3.37.2 上实测：

| 场景 | `trigram` | `unicode61` |
|---|---|---|
| 查 `苹果`（2 字） | **无结果** | 精确命中 |
| 查 `苹果*`（前缀） | 无结果 | 命中 `苹果树` |
| 查 `果*` | 无结果 | 命中 `果实` |
| 查 `苹果树`（3 字） | 命中 | 命中 |
| 单字 `果` | 无结果 | 无结果 |

`trigram` 要求查询至少 3 个字符，而中文释义里大量是 2 字词（苹果、放弃、运行），直接不可用。`unicode61` 会把「苹果；果实；果树」按标点和空格切成词元，2 字词可精确命中，加 `*` 可做前缀命中。
因此查询策略为：

1. 英文：`headword LIKE 'q%'`（前缀匹配，可走 `headword` 唯一索引）或 `dict_fts MATCH 'q*'`；
2. 中文 2 字及以上：`dict_fts MATCH 'q*'`（前缀），兼顾「苹果」与「苹果树」；
3. 中缀/单字（如「果」）：退回 `translation LIKE '%q%' LIMIT 50`，实测 77 万行约 7 ms，可接受；
4. 结果排序：精确 > 前缀 > 全文，再按 `frq_rank`（0 置后）、`bnc_rank`、词长排序。

`dict_fts` 用外部内容表，索引本身不复制释义正文；实测全量库（含 FTS 与词形表）186.9 MB，与官方库 191.0 MB 同量级——FTS 的额外开销被精简掉的空列（`detail`、`audio`）与冗余索引抵消，净体积反而略小。词典只读，导入结束后一次性重建 FTS 即可，不需要维护同步触发器。

### 5.4 分库与查询层

- `backend/app/dict_db.py`（新文件，后续实现）：独立 `create_engine("sqlite:///.../dict.db")`，`check_same_thread=False`，只读使用；连接建立后执行 `PRAGMA query_only=ON`、`cache_size=-65536`、`mmap_size=268435456`。
- 不复用 `database.py` 的 `SessionLocal`，避免词典事务与用户数据事务纠缠。
- 若将来确实需要 MySQL：单独建 `dict_entries` / `dict_forms` 表，全文检索用 `FULLTEXT ... WITH PARSER ngram`，或直接保留 SQLite 词典文件（推荐后者）。
- **不做行级压缩**。187 MB 在单机应用里可接受；zlib 逐行压缩只能省 30–40%，却让每次查询多一次解压，且无法走 FTS。需要分发时用 zip/7z 压缩传输即可。

### 5.5 建议的 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/dict/lookup?word=...` | 精确查询；未命中时用 `dict_forms` 反查原形，返回 `matched_form` |
| GET | `/api/dict/search?q=...&page=1&page_size=20` | 英文前缀 + 中文全文，返回 `total` 与排序结果 |
| GET | `/api/dict/suggest?q=...&limit=10` | 输入联想，按词频排序 |
| GET | `/api/dict/audio?word=...` | 按需 edge-tts + 缓存；词典条目没有 `word_id` |
| GET | `/api/dict/stats` | 条目数、版本、构建时间、FTS 是否就绪 |

`lookup` 的返回结构建议对齐 `WordOut` 的子集（`word/ipa/pos/cn/...`），另加 `source`、`tags`、`ranks`、`forms`，前端可以复用现有卡片样式。

## 6. 音标与发音

### 6.1 音标：离线优先，在线兜底

实测 ECDICT 音标覆盖 218,065 / 770,611（28.3%），但前 2 万高频词覆盖 16,999 / 17,813（95.4%）。也就是说：

- MVP（3.7 万条）里绝大多数常用词自带音标，体验已经完整；
- 全量库的生僻词大量无音标，需要补全链路；
- 音标不是查询的前置条件，缺失时应返回空字符串并隐藏该字段，绝不阻塞查询。

导入时做归一化：

1. 去掉首尾 `/`、`[]`；
2. `'` → `ˈ`，`,` → `ˌ`，`:` → `ː`；
3. 西里尔 `ә`（U+04D9）→ `ə`（U+0259），`ɡ` 统一为 `g`；
4. 重新包成 `/.../`，与现有 `phonetic._clean()` 的输出格式一致。

补全优先级：

1. ECDICT `phonetic`；
2. CMUdict（ARPAbet → IPA，134,000 词，BSD 许可）；
3. Kaikki IPA（若引入）；
4. 在线有道 / dictionaryapi.dev（现有 `fetch_ipa()`），仅用于学习词表或用户主动点「补全」，不作为词典查询的同步依赖。

### 6.2 发音：按需生成 + 浏览器兜底

不建议预生成的理由已经在 4.4 量化：约 19 GB、2–4 天。推荐方案：

- **词典查询页**：点击发音 → `GET /api/dict/audio?word=...` → 后端 `generate_audio(word)` 按需生成并缓存到现有 `backend/audio/word/`（`slug` 按单词命名，与 `words` 的缓存天然复用）。
- **离线/生成失败**：前端捕获 404/503 后调用 `window.speechSynthesis.speak(new SpeechSynthesisUtterance(word))`，音色取决于操作系统，但保证「至少能读」。
- **学习词表**：保持现状，启动预热仍然只针对 `words` 的几百条，不受词典影响。
- **可选进阶**：若要求完全离线且音质稳定，可在服务端集成 Piper（本地神经 TTS），代价是增加 50–100 MB 模型与首次加载时间；当前 edge-tts + 浏览器兜底已能满足学习场景，不建议首期投入。

## 7. 与现有词表、PDF 导入的关系

### 7.1 定位：只读参考层，不替换词表

`words` 继续作为唯一「可学习、可练习、可标记」的数据源。词典只做三件事：查询兜底、字段补全、词表生成原料。

### 7.2 三个接入点

**A. 单词查询页兜底**
在 `WordSearch.vue` 现有列表下方增加「词典」区块：当搜索词在学习词表中没有精确匹配（或结果为空）时，展示最多 5 条词典结果。不要合并进主列表——主列表的每一行都绑定 `word_id`，涉及标熟、编辑、播放、词根，混入无 id 的词典条目会破坏现有交互。

**B. PDF 导入预填**
在 `import_pdf.py` 的 `preview` 阶段，对缺音标/词性的条目查 `dict.db`，把建议值放进响应（标记来源为「词典建议」），由管理员在预览表里决定是否采用。`commit` 时只补空字段：

- `ipa` 为空 → 用词典音标；
- `pos` 缺失 → 用词典解析出的词性；
- `cn` **永不覆盖**，PDF 释义才是词表的事实源。

这能把导入后的在线音标补全从「每条一次网络请求」降为「本地毫秒级」，并减少有道被限流时的空音标。

**C. 从词典生成词表**
新增管理员操作：按 `tags`（如 `ielts`）+ 词频区间筛选词典条目，批量写入 `words`（`source` 记为 `ECDICT · IELTS`），自动带上音标、词性、中文释义。这样没有 PDF 也能建 List，且与现有 `list_no/seq` 体系兼容。

### 7.3 冲突与优先级

| 场景 | 采用值 |
|---|---|
| 词表已有释义 | 词表（人工/PDF）优先，词典不覆盖 |
| 词表音标为空 | 词典音标 |
| 词表词性为空 | 词典解析词性 |
| 词表中不存在该词 | 词典结果只读展示，可手动「加入词库」 |
| 词典与词表释义不同 | 两者都展示，词表为主、词典为参考 |

## 8. 分阶段落地路径

### 阶段一：MVP（3.7 万条）

- 新增 `backend/scripts/build_dict.py`：读取 `ecdict.csv`，筛选「有考纲标签 或 `frq/bnc ≤ 30000`」，生成 `backend/data/dict.db`（表结构见 5.2，含 FTS 与词形表）。
- 新增 `backend/app/dict_db.py` 与 `routers/dict.py`：`lookup`、`search`、`suggest`、`audio`。
- 前端查询页增加词典兜底区块；点击发音走新接口，失败退回 `speechSynthesis`。
- `phonetic.backfill_missing_ipa()` 增加「先查词典」分支（可选，改动很小）。
- 验收：任意常见词可查；`gave` 能反查到 `give`；中文「苹果」可搜到；断网时释义仍可用；`words`、练习、熟词、错题行为不变。

### 阶段二：全量（77 万条）

- 同一脚本去掉筛选条件，生成 187 MB 全量库；记录 `dict_meta` 版本与构建时间。
- 补全中文检索的中缀回退、首字母计数缓存（避免 40 ms 的 `count(*)` 每次翻页都跑）。
- PDF 导入预览接入词典预填；提交时同步补音标/词性。
- 管理页增加「从词典生成词表」。
- 验收：精确查询 < 1 ms；前缀建议 < 10 ms；全量建库 < 1 分钟（本机 8.3 s）；服务启动时间不变；首次部署后 `dict.db` 可被删除并由脚本重建。

### 阶段三：增强（按需）

- 引入 WordNet：新增 `dict_synsets` / `dict_synonyms`，展示英文释义与同义词。
- 引入 CMUdict：生成 `dict_ipa` 补全表，把全量音标覆盖率从 28% 提升到可接受水平。
- 按需引入 Kaikki 子集：只保留 ECDICT 缺失的词 + 例句/词源字段，单独成表，避免许可污染主库。
- 可选 wordfreq：构建期写入 `freq_score`，优化搜索排序。

## 9. 风险与注意事项

1. **许可**：ECDICT 仓库为 MIT，但内容是聚合数据；公开分发衍生库时保留版权与来源说明。Kaikki/Wiktionary 为 CC BY-SA + GFDL，若打包其数据，衍生库需同许可；wordfreq 数据为 CC BY-SA 4.0，需署名。自建自用风险最低。
2. **数据质量**：ECDICT 的 `pos` 全空、`definition` 仅 21%、音标 28%，必须在导入层解析与补全，不能假设字段齐全；中文释义带领域标签与字面量 `\n`，需清洗。
3. **体积与备份**：`dict.db` 会进入 187 MB 量级，必须加入 `.gitignore`，备份策略中标注「可重建、无需备份」；部署脚本要决定「构建」还是「下载预构建文件」，并校验版本。
4. **SQLite 连接**：只读连接也要注意 WAL 的 `-shm/-wal` 文件；若把 `dict.db` 放在只读目录，需用 `immutable=1` URI 或确保目录可写。建议保持目录可写、连接设 `query_only=ON`。
5. **搜索语义**：`unicode61` 对「单字中缀」无能为力，需保留 `LIKE` 回退；`LIKE` 在 77 万行是 7 ms，但并发高时会放大，建议对回退查询加 `LIMIT` 与结果缓存。
6. **更新策略**：ECDICT 更新频率低，建议按版本号整体替换 `dict.db`，不做增量合并；替换时先写临时文件、校验行数与 `dict_meta`，再原子替换并重建 FTS。
7. **不做的事**：不把词典条目写入 `words`；不把词典加入练习抽词池；不为词典批量生成 mp3；不把 `LIKE '%kw%'` 直接套到 77 万行上做主搜索。

## 10. 不在本次范围

- 不实现代码、不建表、不导入数据、不修改部署脚本。
- 不设计词典的编辑后台（词典为只读参考数据）。
- 不评估第三方商业词典 API（有道、Oxford 等）的采购与合规。
- 不评估本地神经 TTS（Piper/Coqui）的具体集成细节。

## 附录 A：实测方法与复现

**数据版本**：npm `ecdict@0.0.4` 内置 `assets/ecdict.csv`（65,936,699 字节、770,611 行）；官方 `stardict.db`（191,021,056 字节）用于交叉核对。GitHub master 的 `ecdict.csv` 为 66,009,548 字节，统计值可能有极小差异。

**环境**：AMD Ryzen 5 7500F（6 核 12 线程）、31.7 GB 内存、NVMe SSD、Windows、Python 3（项目 `.venv`）、SQLite 3.37.2。

**建库流程**（与 5.2 表结构一致）：

1. 逐行读取 CSV，`word` 生成小写 `headword` 与 `sw`；
2. 音标归一化为 `/.../`；
3. 单事务批量 `executemany` 插入；
4. 建唯一索引与 `sw`、`frq` 索引；
5. 由 `exchange` 拆分生成 `dict_forms`；
6. 建立 FTS5 外部内容表并 `optimize`；
7. `ANALYZE` + `wal_checkpoint(TRUNCATE)`。

**实测结果**：

| 指标 | 全量 | 3.7 万 MVP |
|---|---|---|
| 行数 | 770,611 | 36,896 |
| 词形映射 | 184,799 | 50,103 |
| 文件体积 | 186.9 MB | 16.2 MB |
| 解析 / 插入 / 索引 / FTS | 3.2 / 1.0 / 1.1 / 3.0 s | 合计 2.3 s |
| 精确查询 | 0.005 ms | 0.005 ms |
| 中文 FTS 前缀 | 0.05 ms | 0.01 ms |
| 中文 `LIKE '%词%'` | 7.1 ms | 5.4 ms |
| 前缀建议 | 3–6 ms | 3–11 ms |

**字段覆盖率**（全量）：

| 字段 | 有值条数 | 占比 |
|---|---|---|
| `translation` | 768,739 | 99.8% |
| `phonetic` | 218,065 | 28.3% |
| `definition` | 160,884 | 20.9% |
| `pos` | 0 | 0% |
| `collins > 0` | 13,633 | 1.8% |
| `oxford > 0` | 3,461 | 0.4% |
| `tag` 含 ielts | 5,040 | 0.7% |
| `tag` 含 cet4 | 3,849 | 0.5% |
| `frq` 非零 | 42,231 | 5.5% |
| `bnc` 非零 | 45,443 | 5.9% |

## 附录 B：参考来源

- ECDICT 仓库与字段说明：https://github.com/skywind3000/ECDICT
- Kaikki 英文词典（条目与下载体积）：https://kaikki.org/dictionary/English/index.html
- Kaikki 原始数据与许可：https://kaikki.org/dictionary/rawdata.html
- WordNet 规模统计：https://wordnet.princeton.edu/documentation/wnstats7wn
- WordNet 许可与商用说明：https://wordnet.princeton.edu/license-and-commercial-use
- CMU Pronouncing Dictionary：http://www.speech.cs.cmu.edu/cgi-bin/cmudict
- CMUdict 许可：https://raw.githubusercontent.com/cmusphinx/cmudict/master/LICENSE
- wordfreq 许可说明：https://raw.githubusercontent.com/rspeer/wordfreq/master/NOTICE.md
- 中文 Open WordNet（COW）统计：https://omwn.org/omw1.html
