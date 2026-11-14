# vocab-hub 开发方案

> 雅思词汇学习平台：单词查询（读音速查）+ 中英互译选择题练习。数据库驱动，后续可扩展登录、学习进度等。

## 1. 技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| 后端 | Python 3.10+ / FastAPI / SQLAlchemy 2.x / SQLite | 轻量、自动 API 文档、ORM 便于后续迁 MySQL/PG |
| 前端 | Vue 3 + Vite + Element Plus + Vue Router + Pinia | 组件库提速，路由清晰 |
| 音频 | edge-tts（导入时生成，存本地 mp3） | 断网可用、跨浏览器一致 |
| 部署 | 本地 `uvicorn`；后续服务器 `gunicorn -k uvicorn` | |

## 2. 目录结构

```
vocab-hub/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口 + 中间件(CORS/静态文件)
│   │   ├── config.py            # 配置：端口、DB路径、音频路径、音色
│   │   ├── database.py          # SQLAlchemy engine/session
│   │   ├── models.py            # Word 模型
│   │   ├── schemas.py           # Pydantic 请求/响应模型
│   │   ├── crud.py              # 数据库 CRUD
│   │   ├── routers/
│   │   │   ├── words.py         # 单词查询/详情/音频
│   │   │   ├── quiz.py          # 选择题生成
│   │   │   ├── lists.py         # List 列表
│   │   │   └── upload.py        # 词表导入（PDF/JSON 上传）
│   │   └── services/
│   │       ├── audio.py         # edge-tts 合成 + 文件服务
│   │       ├── distractor.py    # 干扰项生成（移植自 build_quiz.py）
│   │       └── importer.py      # PDF 提取 + 入库
│   ├── scripts/
│   │   └── import_db.py         # CLI 导入（备用）
│   ├── data/vocab.db            # SQLite 数据库
│   ├── audio/word/*.mp3         # 单词音频
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── views/
│   │   │   ├── WordSearch.vue   # 单词查询（读音速查）
│   │   │   └── Quiz.vue         # 中英互译练习
│   │   ├── components/
│   │   │   ├── WordRow.vue      # 单词行（点击发音）
│   │   │   └── QuizCard.vue     # 单题卡片
│   │   ├── router/index.js      # 路由
│   │   ├── api/index.js         # axios 封装
│   │   ├── stores/              # Pinia（错题本等）
│   │   └── App.vue
│   ├── package.json
│   └── vite.config.js           # 代理 /api 到后端
└── PLAN.md
```

## 3. 数据库设计

### 3.1 words 表

```sql
CREATE TABLE words (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  list_no     INTEGER NOT NULL,        -- 所属 List 编号
  word        TEXT NOT NULL,           -- 单词
  ipa         TEXT,                    -- 美式音标
  pos         TEXT,                    -- 词性 JSON 数组，如 ["n.","v."]
  cn          TEXT,                    -- 中文释义
  roots       TEXT,                    -- 词根词缀
  kin         TEXT,                    -- 同族词
  example_en  TEXT,                    -- 例句（英文）
  example_zh  TEXT,                    -- 例句（中文）
  example_hw  TEXT,                    -- 例句中目标词实际形式（不规则变形）
  created_at  TEXT DEFAULT (datetime('now'))
);
CREATE INDEX idx_words_word ON words(word);
CREATE INDEX idx_words_list ON words(list_no);
```

- 一个词一条记录，`list_no` 标记来源 List
- 跨 List 重复词允许存在（各 List 独立练习），搜索时可按 word 去重
- 后续扩展表（预留）：`users`、`word_progress`、`user_settings`，用 Alembic 管理迁移

## 4. 后端 API

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/lists` | 返回所有 List 编号及词数 |
| GET | `/api/words` | 搜索单词。参数：`list`(可选,可多选逗号分隔)、`search`(按 word/cn 模糊匹配)、`page`、`page_size`、`dedup`(是否按 word 去重) |
| GET | `/api/words/{id}` | 单词详情 |
| GET | `/api/words/{id}/audio` | 流式返回 `audio/word/<slug>.mp3`，不存在则 404 |
| GET | `/api/words/random` | 随机取词，参数：`list`、`count` |
| POST | `/api/quiz` | 生成一组选择题。body: `{list: "25" 或 "all" 或 "21,22", mode: "mix"\|"en2zh"\|"zh2en", count: 20}` |
| POST | `/api/upload` | 上传 PDF/JSON 导入词表。multipart 表单：`file` + `list_no`（可选，PDF 自动从文件名推断） |
| GET | `/api/upload/status/{task_id}` | 查询导入任务状态（异步：提取 + 音频合成耗时长） |

### 4.1 选择题干扰项生成（实时）

从 `build_quiz.py` 移植算法到 `services/distractor.py`：
1. **同词性优先**：`set(a.pos) & set(b.pos)` 非空
2. **相似度排序**：`difflib.SequenceMatcher` 拼写相似度 + 中文长度接近（en2zh 题）
3. **冲突剔除**：两词中文义项有交集或存在 ≥3 字子串包含，则不互做干扰项
4. 取最相似的 10 个，随机抽 3 个

**性能优化**：词表加载到内存缓存（启动时 / 导入后刷新），相似度矩阵缓存，避免每次请求全表扫描。

## 5. 前端模块

### 5.1 单词查询（WordSearch.vue）
- 顶部：搜索框（按单词/中文模糊匹配）+ List 多选下拉
- 列表：单词 · 音标 · 词性 · 中文，点击行播放音频
- 展开详情：词根、同族词、例句（目标词橙色高亮）
- 底部：连续播放按钮、字母索引 A–Z
- 音频：优先请求 `/api/words/{id}/audio`，失败退回 `speechSynthesis`

### 5.2 中英互译练习（Quiz.vue）
- 设置区：List 多选（支持混合）、模式（混合/英→中/中→英）、题量（10/20/40/全部）
- 答题区：题干 + 4 选项，点选即判分
- 🔊 发音：英→中题出题即播；中→英题作答后解锁
- 反馈卡：音标、释义、例句
- 错题本：Pinia + localStorage，支持"只练错题"
- 结果页：正确率、用时、错题列表

### 5.3 导入页（Upload.vue，后续扩展）
- 上传 PDF 或 JSON，选择 List 编号
- 显示导入进度（调用 `/api/upload/status`）
- 导入完成提示，可跳转到查询页验证

## 6. 音频方案

- **生成时机**：导入词表时，用 edge-tts 为每个词生成 mp3
- **音色**：`en-US-AriaNeural`（美音女声），可在 config 配置
- **存储**：`backend/audio/word/<slug>.mp3`
- **slug 规则**：`re.sub(r'[^a-z0-9-]+', '_', w.lower()).strip('_')`（与现有一致）
- **增量**：已存在的 mp3 跳过
- **并发**：`asyncio.Semaphore(4)` 控制并发，避免被限流
- **服务**：FastAPI `StaticFiles` 挂载 `/audio`，或通过 `/api/words/{id}/audio` 流式返回
- **复用 List 25 音频**：将 `D:\Documents\Trae-CN\temp_20261026_01\audio\word\` 下 144 个 mp3 复制到 `backend/audio/word\`

## 7. 数据导入流程

### 7.1 首次导入（List 25）
1. 从 `list25-words.html` 反提取词表（或重新跑 extract_pdf + AI 补全）
2. 写库 + 复制/生成音频
3. 验证查询和练习功能

### 7.2 后续导入（Web 上传，方案 B）
1. 用户在导入页上传 PDF（或 JSON）
2. 后端 `services/importer.py`：
   - 调 `extract_pdf.py` 逻辑提取词表
   - AI 补全音标/词根/例句（首次需人工确认，后续可接入词典 API）
   - 批量写库（幂等：按 `(list_no, word)` 更新）
   - 生成缺失音频
3. 返回导入结果（成功数、失败数、待核词）

> 注：AI 补全音标/例句这一步，第一版可先让用户提供已补全的 JSON；后续再考虑接入词典 API（如 dictionaryapi.dev）自动补全。

## 8. 配置说明

`backend/app/config.py`：
```python
class Settings:
    PORT = 8000
    DB_PATH = "./data/vocab.db"
    AUDIO_DIR = "./audio/word"
    TTS_VOICE = "en-US-AriaNeural"
    TTS_CONCURRENCY = 4
    CORS_ORIGINS = ["http://localhost:5173"]  # 部署时改实际域名
```

## 9. 部署

### 本地开发
```bash
# 后端
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 前端
cd frontend
npm install
npm run dev    # http://localhost:5173，代理 /api 到 8000
```

### 服务器部署
```bash
# 后端
pip install -r requirements.txt
gunicorn -k uvicorn.workers.UvicornWorker app.main:app -b 0.0.0.0:8000

# 前端
npm run build
# 将 dist/ 交由 Nginx 托管，反向代理 /api 到后端
```

- SQLite 注意文件权限（`data/` 目录可写）
- CORS 白名单收紧到实际域名
- 音频量大时考虑对象存储或 CDN

## 9b. 零环境部署（单 exe / app，Windows & macOS）

将前后端打包成单个可执行文件，目标机器无需安装 Python / Node，双击即开。

### 打包原理

1. 前端 `npm run build` → `dist/` 静态文件
2. 后端 FastAPI 托管 `dist/`（静态文件 + SPA fallback 到 index.html），API 走同端口
3. PyInstaller 把 Python 后端 + 前端 dist + SQLite + 音频一起打成单文件

```
开发态（分离）              交付态（合一）
前端 :5173 ──proxy──┐
                    ├──→ vocab-hub.exe / vocab-hub.app
后端 :8000 ─────────┘         ├─ 内置 Python 运行时
                              ├─ 内置 dist/（前端）
                              ├─ vocab.db（首次启动自动创建）
                              └─ audio/word/*.mp3
```

### 打包命令

| 平台 | 命令 | 产物 |
|------|------|------|
| Windows | `pyinstaller --onefile --add-data "dist;dist" --add-data "audio;audio" app/main.py` | `vocab-hub.exe` |
| macOS | `pyinstaller --onefile --add-data "dist:dist" --add-data "audio:audio" app/main.py` | `vocab-hub.app` |

> `--add-data` 分隔符：Windows 用 `;`，macOS/Linux 用 `:`。
> 跨平台打包不支持，需在对应系统上打包。

### 代码层注意事项

**1. 动态路径（关键）**
打包后运行目录与开发时不同，不能写死相对路径：
```python
import sys, os
BASE = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(__file__)
DB_PATH = os.path.join(BASE, 'data', 'vocab.db')
AUDIO_DIR = os.path.join(BASE, 'audio', 'word')
```

**2. 音频读写分离**
- 已有音频（List 25 等）用 `--add-data` 打包进 exe
- 后续导入新词生成的音频，写入 `BASE/audio/word/`（exe 同目录），不写进打包内部的只读临时目录

**3. 前端 API 地址**
- 开发：Vite proxy（`/api` → `localhost:8000`）
- 生产：前后端同源，axios baseURL 保持 `/api`
- 通过 `import.meta.env` 区分，不要硬改 baseURL

**4. macOS Gatekeeper**
首次打开可能被拦截，需右键→打开，或执行：
```bash
xattr -d com.apple.quarantine vocab-hub.app
```

### 两种交付模式对比

| 模式 | 优点 | 缺点 |
|------|------|------|
| **单 exe/app**（推荐） | 双击即开，无需任何环境 | 包体约 50-80MB（含运行时）；每次更新需重新打包 |
| 绿色目录（含 Python 运行时） | 升级方便（替换文件） | 需解压后运行 bat/sh |

### 开发不受影响

开发时仍按前后端分离跑（热更新方便），发布时再打包。只需在代码里：
- 路径用 `sys.frozen` 判断动态计算
- 后端托管前端静态文件（加 SPA fallback 路由）
- 音频读写目录可配置

## 10. 安全

- SQLAlchemy ORM 自动参数化，杜绝 SQL 注入
- 文件上传限制类型（.pdf / .json）和大小
- 后续登录：密码 bcrypt 哈希 + JWT
- 部署时 HTTPS

## 11. 开发里程碑

| 阶段 | 内容 | 交付 |
|------|------|------|
| M1 | 项目骨架 + 数据库 + 单词查询 API + 前端查询页 | 可搜索、点词发音 |
| M2 | 选择题 API + 前端练习页 | 可做题、判分、错题本 |
| M3 | 导入功能（JSON 上传 + 音频生成） | 可自行导入新词表 |
| M4 | 打磨 + 部署文档 | 可部署到服务器 |

## 12. 已确认决策

| 项 | 决策 |
|---|---|
| 技术栈 | FastAPI + SQLAlchemy + SQLite + Vue3 + Element Plus |
| 音频 | edge-tts 导入时生成，存本地 mp3，复用 List 25 已有音频 |
| 干扰项 | 后端实时生成 |
| 功能范围 | 单词查询 + 中英互译练习 |
| List 选择 | 支持跨 List 混合抽题 |
| 首次导入 | List 25 |
| 后续导入 | Web 上传（方案 B） |
| 旧静态文件 | 保留作参考 |
| 项目位置 | E:\Projects\vocab-hub |
