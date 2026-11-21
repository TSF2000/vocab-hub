# vocab-hub 项目架构与启动说明

vocab-hub 是一个本地词汇学习应用，提供单词学习、翻译练习、熟词/错题复习、PDF 词表导入、词库管理和源文件下载。前端使用 Vue 3，后端使用 FastAPI，数据默认保存在本地 SQLite 数据库中，也可以通过环境变量切换到 MySQL。

> 本文按当前代码整理。根目录的 `PLAN.md` 是早期设计方案，其中部分目录、接口和功能描述已过时；日常启动与部署以本文为准。

## 1. 技术栈

| 层级 | 技术 | 用途 |
|---|---|---|
| 前端 | Vue 3、Vite 5、Vue Router | 单页应用、路由和开发构建 |
| UI / 请求 | Element Plus、Axios | 界面组件和 API 请求 |
| 前端状态 | Vue `ref` / composables、`localStorage` | 页面状态、来源筛选、主题和练习会话持久化 |
| 后端 | Python 3.10+、FastAPI、Uvicorn | REST API、静态站点和音频文件服务 |
| 数据 | SQLAlchemy 2、SQLite（默认）/ MySQL（可选，PyMySQL 驱动） | 单词、学习标记和导入数据持久化 |
| 文件处理 | PyMuPDF | PDF 词表解析 |
| 语音 | edge-tts | 英文单词、中文释义和例句音频生成 |
| 可选 AI | LM Studio OpenAI 兼容接口 | 本地生成例句、词根词缀和同族词 |
| 在线词典 | 有道、dictionaryapi.dev、MyMemory | 音标、释义、例句和翻译补全 |

项目当前未使用 Pinia，也没有独立的前端状态管理库。

## 2. 整体架构

```text
浏览器
  │
  ├─ 开发模式：Vite Dev Server :5173
  │     └─ /api、/audio 代理到 FastAPI :8000
  │
  └─ 生产模式：直接访问 FastAPI :8000
        └─ FastAPI 托管 backend/dist 中的前端静态文件

FastAPI
  ├─ routers/       HTTP 接口：单词、练习、标记、文件、PDF 导入
  ├─ crud.py        查询、分页、筛选和数据库写入
  ├─ models.py      SQLAlchemy 数据模型
  ├─ schemas.py     Pydantic 请求/响应模型
  ├─ services/      音频、音标、例句、词根、干扰项、PDF 和词典服务
  └─ database.py    数据库连接（SQLite / MySQL）、建表和轻量字段升级
        │
        ├─ backend/data/vocab.db       SQLite 数据库（默认）
        ├─ MySQL vocab_hub 库          设置 VOCAB_DB_URL 后使用
        ├─ backend/data/files/         已导入的原始资料
        └─ backend/audio/word/         已生成的 MP3 缓存

外部服务（按需）
  ├─ edge-tts                  生成音频，需要网络
  ├─ 有道 / dictionaryapi.dev  补全词典数据，需要网络
  ├─ MyMemory                  在线例句翻译兜底，需要网络
  └─ LM Studio :1234           可选，本地模型功能
```

### 两种运行方式

| 方式 | 前端地址 | 后端地址 | 适用场景 |
|---|---|---|---|
| 前后端分离开发 | `http://localhost:5173` | `http://localhost:8000` | 修改代码、前端热更新 |
| 后端托管前端 | `http://localhost:8000` | 同源 | 日常使用或交付静态构建版本 |

前端 Axios 的 `baseURL` 固定为 `/api`。开发时由 Vite 代理，生产时由 FastAPI 同源处理，因此不需要修改前端 API 地址。

## 3. 目录结构与模块职责

```text
vocab-hub/
├── backend/
│   ├── app/
│   │   ├── main.py                 FastAPI 入口、路由注册、中间件、SPA 托管
│   │   ├── config.py               数据路径、端口、TTS、LM Studio 配置
│   │   ├── database.py             数据库 engine/session（SQLite / MySQL）、建表和轻量升级
│   │   ├── models.py               Word、WordMark 数据模型
│   │   ├── schemas.py              API 请求/响应模型
│   │   ├── crud.py                 数据库 CRUD、筛选和统计
│   │   ├── routers/
│   │   │   ├── words.py            单词查询、编辑、自动填充、音频等
│   │   │   ├── quiz.py             练习题生成
│   │   │   ├── marks.py            熟词和错题标记
│   │   │   ├── lists.py            List 列表
│   │   │   ├── files.py            原始资料预览、下载和删除
│   │   │   └── import_pdf.py       PDF 预览、校验和正式导入
│   │   └── services/
│   │       ├── audio.py            edge-tts 音频生成与缓存
│   │       ├── phonetic.py         缺失音标补全
│   │       ├── dictionary.py       自动填充和本地词根/同族词生成
│   │       ├── examples.py         在线或本地模型例句生成
│   │       ├── roots.py            词根词缀解析
│   │       ├── root_dict.py        词根词典数据
│   │       ├── distractor.py       练习干扰项生成
│   │       └── pdf_import.py       PDF 提取与条目校验
│   ├── scripts/import_list25.py    List 25 数据导入脚本
│   ├── scripts/migrate_sqlite_to_mysql.py  SQLite 存量数据迁移到 MySQL
│   ├── data/vocab.db               SQLite 数据库（默认，运行时数据）
│   ├── data/files/                 已导入的 PDF/HTML 等原始资料
│   ├── data/tmp_import/            PDF 预览临时文件
│   ├── audio/word/                 单词、中文和例句 MP3 缓存
│   ├── dist/                       后端实际托管的前端构建产物
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── main.js                 Vue 应用入口
│   │   ├── App.vue                 全局布局、导航和主题
│   │   ├── router/index.js         页面路由
│   │   ├── api/index.js            Axios API 封装
│   │   ├── views/
│   │   │   ├── WordSearch.vue      单词学习、标熟、隐藏熟词、连续播放
│   │   │   ├── Quiz.vue            翻译练习、错题重练和成绩
│   │   │   ├── Marks.vue           熟词本和错题本
│   │   │   ├── Admin.vue           词库管理、PDF 导入和批量处理
│   │   │   └── Files.vue           原始资料下载
│   │   ├── components/
│   │   │   └── WordRootsCard.vue   词根词缀展示
│   │   └── composables/
│   │       ├── sourceFilter.js     跨页面共享的来源文件筛选
│   │       └── quizSession.js      练习进度和动态重练队列恢复
│   ├── dist/                       Vite 构建输出
│   ├── index.html
│   ├── package.json
│   ├── package-lock.json
│   └── vite.config.mjs             开发端口、API 代理和构建配置
├── docs/superpowers/specs/         已完成功能的设计文档
├── PLAN.md                         早期开发方案（历史参考）
└── README.md                       当前架构与启动说明
```

### 前端页面路由

| 路径 | 页面 | 主要职责 |
|---|---|---|
| `/` | 单词学习 | 搜索、字母/来源筛选、发音、标熟、隐藏熟词、连续播放 |
| `/quiz` | 翻译练习 | 英译中/中译英、错题重练、进度恢复 |
| `/marks` | 复习本 | 熟词和错题管理、错题复习 |
| `/files` | 文件下载 | 原始资料按目录分组、预览、下载；目录管理与文件移动/改名仅管理员 |
| `/admin` | 词库管理 | 单词增删改、自动填充、PDF 导入、批量补全 |

### 后端 API 分组

| 前缀 | 模块 | 说明 |
|---|---|---|
| `/api/words` | `words.py` | 单词 CRUD、分页筛选、随机取词、自动填充、音频、例句和词根处理 |
| `/api/auth` | `auth.py` | 登录、登出、当前账号、修改密码 |
| `/api/admin/users` | `admin.py` | 管理员创建账号、账号列表、逻辑删除 |
| `/api/practice/*` | `practice.py` | 服务端练习会话、逐题作答、恢复、历史与删除 |
| `/api/quiz` | `quiz.py` | 旧出题接口，保留一个版本周期；新前端不再调用 |
| `/api/marks` | `marks.py` | 熟词/错题标记、计数、移出和清空（按账号隔离） |
| `/api/lists` | `lists.py` | List 编号及词数 |
| `/api/files` | `files.py` | 资料列表、预览、下载（公开）；目录增删改、文件移动/改名/批量移动、删除（仅管理员） |
| `/api/import/pdf` | `import_pdf.py` | PDF 上传预览与确认入库，可选择目标目录并在导入时改名（仅管理员） |

权限分三层：

- 游客：浏览词库、查看单词详情、播放发音、浏览和下载资料文件、查看资料目录。
- 普通用户：游客能力 + 翻译练习、熟词/错题、练习历史、修改自己的密码。
- 管理员：普通用户能力 + 账号管理、词库增删改、例句/词根生成、PDF 导入、目录管理与文件移动/改名/删除。

**资料目录说明**：目录是逻辑目录（只存在数据库，`file_dirs` 表），文件字节仍平铺在 `backend/data/files/`，移动文件只改 `source_files.dir_id`，不影响磁盘与 Git；只有文件改名会同步一次磁盘文件名，并同步 `words` / `word_sources` / `word_lists` 的 `source`，保证来源筛选和作业不断链。文件名在全部目录内保持唯一；目录必须为空才能删除；直接放入 `backend/data/files/` 的文件会出现在「未分类」。文件下载页支持管理员多选文件（可全选当前分组）后批量移动到指定目录或「未分类」，批量接口逐条返回结果，单个文件失败不影响其余文件。

管理员仍只能查看自己的熟词、错题和练习历史。

FastAPI 自动接口文档：`http://localhost:8000/docs`。

## 4. 数据与初始化

### 数据表

- `words`：保存 List、顺序、单词、音标、词性、释义、词根、同族词、例句和来源文件。
- `word_marks`：保存熟词（`familiar`）和错题（`wrong`）标记，按 `user_id` 隔离；错题同时记录错误次数和时间。
- `users`：登录账号、角色（`admin` / `user`）、密码哈希与逻辑删除时间。
- `auth_tokens`：服务端登录令牌，只保存令牌的 SHA-256，登出或改密时吊销。
- `practice_sessions`：每次练习的会话级结果，包含完成/放弃/中断状态、题量、正确数、用时和词表范围。
- `practice_questions`：会话内每道题（含错题重练）的选项、作答与对错明细，是跨设备续练的唯一事实源。
- `login_logs` / `audit_logs`：登录尝试与关键操作日志，只追加；记录并展示完整 IP（仅管理员可查）。
- `access_logs`：游客访问日志，按「日期 × 访客 × 路由 × 状态码」聚合，记录完整 IP。

### 账号与初始管理员

首次启动且 `users` 表为空时，后端会自动创建管理员：

- 用户名：`admin`（可用环境变量 `VOCAB_ADMIN_USERNAME` 覆盖）
- 密码：`123456`

登录后请立即通过右上角账号菜单修改密码。账号只能由管理员在“后台管理 → 账号”中创建，初始密码统一为 `123456`；本期没有自助注册。

旧版本的全局熟词/错题会在首次升级时自动归到第一个管理员账号，其他账号从空熟词本/错题本开始。逻辑删除账号只禁止登录并保留数据，不提供恢复。

### 日志与留存

管理员在「日志」页可查看操作日志、登录日志和访客日志；教师只能查看自己与名下学生的操作日志。访客日志只记录未登录访客对公开页面（`/`、`/dict`、`/files`、`/login`）和公开只读接口的访问，不记录搜索词、请求体和静态资源。

- 三类日志都记录并展示完整 IP，导出同样包含完整 IP；日志接口仅管理员可查，不对外公开。
- 访客标识为按天加盐哈希，不保存原始访客身份；本功能上线前的访客行写入时已脱敏，仅保留网段值，无法恢复原始 IP。
- 日志不设自动清理，也不会按天数自动删除；设置 `VOCAB_ACCESS_LOG_ENABLED=0` 可关闭采集，`VOCAB_ACCESS_LOG_SALT` 可固定哈希盐。
- 手工清理：`python scripts/cleanup_audit_logs.py` 只统计不删除；确认后加 `--delete` 才会按阈值删除，可用 `--login-days` / `--audit-days` / `--access-days` 调整阈值。
- SPA 站内页面切换不产生服务端请求，访客日志只覆盖入口页与公开接口访问，属于近似统计。

### 部署时自动执行

应用启动时不再建表或迁移，以下步骤由一键部署脚本在启动服务前完成（也可手动按顺序执行）：

1. `scripts/prepare_db.py`：检查数据库配置。未配置 `VOCAB_DB_URL` 时使用 SQLite；配置 MySQL 时自动创建 `utf8mb4` 数据库并校验连接，错误会明确指出是服务未启动、账号密码错误还是缺少权限。
2. `scripts/build_dict.py --if-missing`：构建本地离线词典 `backend/data/dict.db`。首次会从 npmmirror 下载 ECDICT 与 CMUdict（约 70 MB），并缓存 `ecdict.csv`、`cmudict.txt`；已有有效 `dict.db` 时自动跳过。
3. `scripts/migrate_sqlite_to_mysql.py`：存在 `backend/data/vocab.db` 且配置了 MySQL 时，幂等同步历史数据；全新环境没有 SQLite 源文件时自动跳过。
4. `scripts/init_db.py`：建表、执行轻量字段升级、创建初始管理员并引导词表。
5. `scripts/prewarm.py` 与 `scripts/check_audio.py`：预热并校验音频/音标缓存。

全新环境首次启动是空词库，可在“词库管理”中手动新增单词或导入 PDF。`dict.db` 只影响词典查询与自动补全，缺失时应用仍可启动，但接口会返回空结果。

音频和音标后台任务依赖网络，失败不会替代数据库中的已有内容；已生成的 MP3 会保存在本地并复用。数据量较大或网络较慢时，首次补全可能持续一段时间。

### 可选：切换到 MySQL

默认不需要 MySQL。需要多用户或集中部署时，通过环境变量 `VOCAB_DB_URL` 切换，代码和接口无需改动。

1. 确认 MySQL 已启动，并准备好账号密码。
2. 把连接串写入 `backend/.env`（推荐，该文件已被 `.gitignore` 排除）：

```ini
VOCAB_DB_URL=mysql+pymysql://root:你的密码@127.0.0.1:3306/vocab_hub?charset=utf8mb4
```

后端启动时会自动读取 `backend/.env`。也可以在启动后端的终端里临时设置同名环境变量，环境变量优先级高于 `.env`：

```powershell
$env:VOCAB_DB_URL = "mysql+pymysql://root:你的密码@127.0.0.1:3306/vocab_hub?charset=utf8mb4"
```

3. 执行部署脚本或手动运行 `python scripts/prepare_db.py`。脚本会连接 MySQL 服务并自动创建 `vocab_hub` 库（字符集 `utf8mb4`）；随后 `scripts/init_db.py` 建表并创建初始管理员 `admin / 123456`。
4. MySQL 账号需要目标库的建库/建表权限。推荐使用专用账号：

```sql
CREATE USER 'vocab'@'127.0.0.1' IDENTIFIED BY '你的密码';
GRANT ALL PRIVILEGES ON vocab_hub.* TO 'vocab'@'127.0.0.1';
FLUSH PRIVILEGES;
```

如果启动时提示 `cryptography package is required`，说明 MySQL 8 使用了 `caching_sha2_password`，请执行 `python -m pip install cryptography`（`requirements.txt` 已包含）。

存量 SQLite 数据通过迁移脚本导入 MySQL。脚本会自动创建目标库，按主键或唯一键更新已有记录，可重复执行：

```powershell
cd E:\Projects\vocab-hub\backend
.\.venv\Scripts\python.exe scripts\migrate_sqlite_to_mysql.py
```

也可以不复用环境变量，直接指定源文件和目标地址：

```powershell
python scripts\migrate_sqlite_to_mysql.py --sqlite data\vocab.db --mysql-url "mysql+pymysql://root:密码@127.0.0.1:3306/vocab_hub?charset=utf8mb4"
```

迁移完成后，`backend/data/vocab.db` 不再被读写，但音频缓存 `backend/audio/word/` 和原始资料 `backend/data/files/` 仍然保存在本地磁盘，迁移脚本不会复制它们。

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `VOCAB_DB_URL` | 空（使用 `backend/data/vocab.db`） | SQLAlchemy 连接串，可写在 `backend/.env`；MySQL 需带 `?charset=utf8mb4`，驱动为 `pymysql` |

### 运行时文件与备份

| 路径 | 内容 | 是否建议备份 |
|---|---|---|
| `backend/data/vocab.db` | 单词、账号、熟词/错题、练习历史（使用 SQLite 时） | 必须 |
| `vocab_hub` MySQL 库 | 单词、账号、熟词/错题、练习历史（使用 MySQL 时，用 `mysqldump` 备份） | 必须 |
| `backend/data/files/` | 导入的原始资料 | 建议 |
| `backend/audio/word/` | 已生成音频 | 需要离线发音时建议 |
| `backend/data/dict.db` | 离线词典（ECDICT + CMUdict） | 不需要，部署脚本可重建 |
| `backend/data/ecdict.csv`、`cmudict.txt` | 词典源文件缓存 | 不需要，可重新下载 |
| `backend/data/tmp_import/` | 未确认的 PDF 预览 | 不需要 |

`backend/data/`、`backend/audio/`、前后端 `dist/` 和 `frontend/node_modules/` 均已被 `.gitignore` 排除。克隆代码或迁移机器时，需要另外复制要保留的数据文件。

## 5. 开发环境启动

### 环境要求

- Python 3.10 或更高版本
- Node.js 18 或更高版本，以及 npm
- 可选：LM Studio（仅本地模型功能需要）

以下命令以 Windows PowerShell 为例。

### 终端一：启动后端

```powershell
cd E:\Projects\vocab-hub\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

之后依赖已安装时，只需激活虚拟环境并执行最后一条 Uvicorn 命令。

如果 PowerShell 禁止激活脚本，也可以不激活，直接运行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

后端地址：

- API：`http://localhost:8000/api`
- 接口文档：`http://localhost:8000/docs`
- 未放置前端构建产物时，根路径返回应用信息 JSON。

### 终端二：启动前端

```powershell
cd E:\Projects\vocab-hub\frontend
npm ci
npm run dev
```

访问 `http://localhost:5173`。后续依赖未变化时只需执行 `npm run dev`。

Vite 会将以下请求代理到 `http://localhost:8000`：

- `/api/*`：后端 REST API
- `/audio/*`：本地音频文件

如需局域网访问前端，可执行：

```powershell
npm run dev -- --host 0.0.0.0
```

仅本机使用时，后端 `--host` 也可以改为 `127.0.0.1`。

## 6. 构建并由后端统一托管

此模式只需要启动一个服务，浏览器通过 `http://localhost:8000` 使用完整应用。

### 构建并同步前端产物

在项目根目录执行：

```powershell
cd E:\Projects\vocab-hub\frontend
npm ci
npm run build
cd ..
if (Test-Path backend\dist) { Remove-Item -Recurse -Force backend\dist }
Copy-Item -Recurse frontend\dist backend\dist
```

`npm run build` 只会更新 `frontend/dist`，**不会自动更新 `backend/dist`**。FastAPI 实际读取的是后者，因此每次修改前端后，只要需要通过 `8000` 查看，就必须重新构建并同步。

### 启动生产服务

```powershell
cd E:\Projects\vocab-hub\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

生产启动不需要 `--reload`。也可以在没有虚拟环境时使用：

```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

首次启动后打开 `http://<服务器地址>:8000`，使用 `admin / 123456` 登录并立即修改密码。登录态使用 HttpOnly Cookie（`vocab_session`，30 天），不需要在浏览器保存令牌。

FastAPI 会：

- 将 `/assets` 映射到 `backend/dist/assets`。
- 对前端路由返回 `backend/dist/index.html`，支持 Vue Router 的 history 模式。
- 继续提供 `/api` 和 `/audio`。
- 为带哈希的静态资源设置长期缓存，为 HTML 设置 `no-cache`。

更新后如果浏览器仍显示旧界面，先确认两个 `dist` 已同步，再使用 `Ctrl + F5` 强制刷新。

## 7. 服务器一键部署

### 7.1 一键入口（推荐，新机器也只跑一次）

仓库根目录提供与平台对应的入口脚本 `bootstrap.ps1`（Windows）和 `bootstrap.sh`（Linux）。入口只做三件事：识别当前环境、拉取最新代码、用子进程调用拉取后的 `deploy.ps1` / `deploy.sh`。因此即使本次拉取更新了部署脚本本身，也会在同一个进程中直接使用新版本，不需要再执行第二次。部署细节全部留在 `deploy.*` 中，后续调整部署流程不需要改入口。

Windows（仓库根目录，管理员 PowerShell）：

```powershell
# 已有仓库：一条命令完成拉取和部署
.\bootstrap.ps1

# 全新机器：一条命令克隆并部署
git clone https://github.com/TSF2000/vocab-hub.git vocab-hub; cd vocab-hub; .\bootstrap.ps1
```

参数会原样透传给 `deploy.ps1`：

```powershell
.\bootstrap.ps1 -DbUrl 'mysql+pymysql://vocab:你的密码@127.0.0.1:3306/vocab_hub?charset=utf8mb4' -Port 8080
```

Linux（仓库根目录）：

```bash
# 已有仓库
bash bootstrap.sh

# 全新机器
git clone https://github.com/TSF2000/vocab-hub.git vocab-hub && cd vocab-hub && bash bootstrap.sh
```

参数和环境变量同样透传：

```bash
VOCAB_DB_URL='mysql+pymysql://vocab:你的密码@127.0.0.1:3306/vocab_hub?charset=utf8mb4' bash bootstrap.sh
```

离线或需要保留本地未提交改动时可跳过拉取：Windows 用 `-NoPull`，Linux 用 `--no-pull`。macOS 目前会明确提示暂不支持（部署脚本依赖 apt 与 systemd）。

### 7.2 部署脚本

`deploy.ps1` / `deploy.sh` 由入口脚本调用，也可单独执行。重复执行即完成更新（拉取代码 → 安装依赖 → 预检/创建数据库 → 构建前端 → 构建词典 → 迁移数据 → 初始化表结构 → 校验音频缓存 → 重启服务）。`backend/data/`、`backend/audio/` 不在 git 中，更新不会覆盖数据库、资料和音频缓存。

`backend/scripts/prepare_db.py` 会在迁移前检查 MySQL：自动创建 `vocab_hub` 库（`utf8mb4`），并对“服务未启动、账号密码错误、无建库/建表权限、缺少 PyMySQL/cryptography”等情况输出具体修复建议，不再打印原始异常堆栈。配置了 `VOCAB_DB_URL` 但连接失败时部署会中止，不会静默切换到 SQLite 造成两套数据。

词典构建由 `backend/scripts/build_dict.py --if-missing` 自动执行：首次下载 ECDICT/CMUdict 到 `backend/data/` 并生成 `dict.db`，之后重复部署直接跳过。没有网络时可先把 `ecdict.csv` 放到 `backend/data/` 再执行脚本。

音频缓存校验由 `backend/scripts/check_audio.py` 完成：按词库重新计算应有的单词发音、中文释义和英文例句音频，文件缺失、过小或 MP3 头损坏时删除并用 edge-tts 重新生成。校验只读本地文件，速度很快；只有需要补齐时才联网生成。首次部署若例句音频尚未生成，默认并发 8 大约需要 5–6 分钟（约 900 条），之后每次部署通常只需几秒。

### 7.3 Linux（systemd）

```bash
# 方式一（推荐）：全新服务器，一条命令克隆、拉取并部署
git clone https://github.com/TSF2000/vocab-hub.git /opt/vocab-hub && sudo bash /opt/vocab-hub/bootstrap.sh

# 方式二：已克隆仓库，在仓库根目录执行（一次即可，自动使用拉取后的最新 deploy.sh）
sudo bash bootstrap.sh

# 方式三：不保留仓库，直接执行远端最新的 deploy.sh
curl -fsSL https://raw.githubusercontent.com/TSF2000/vocab-hub/master/deploy.sh | sudo bash
```

脚本会自动安装 git、Python 3、Node.js 20（系统版本低于 18 时），克隆到 `/opt/vocab-hub`，创建虚拟环境，构建前端并同步到 `backend/dist`，写入 `/etc/systemd/system/vocab-hub.service` 并启动。

可用环境变量覆盖默认值：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `VOCAB_REPO_URL` | `https://github.com/TSF2000/vocab-hub.git` | 仓库地址 |
| `VOCAB_BRANCH` | `master` | 分支 |
| `VOCAB_DIR` | `/opt/vocab-hub` | 安装目录 |
| `VOCAB_PORT` | `8000` | 服务端口 |
| `VOCAB_SERVICE` | `vocab-hub` | systemd 服务名 |
| `VOCAB_SKIP_AUDIO_CHECK` | 空 | 设为 `1` 跳过部署时的音频校验 |
| `VOCAB_SKIP_DICT_BUILD` | 空 | 设为 `1` 跳过词典库构建 |
| `VOCAB_DB_URL` | 空（SQLite） | 部署时设置会写入 `/etc/default/vocab-hub`，供服务使用 |

日常管理：

```bash
systemctl status vocab-hub
systemctl restart vocab-hub
journalctl -u vocab-hub -f
```

数据库、本地模型等配置写在 `/etc/default/vocab-hub`（首次部署自动生成），修改后执行 `systemctl restart vocab-hub`。外部访问需要放行对应端口，例如 `ufw allow 8000/tcp` 或在云服务器安全组中放行。

### 7.4 Windows（计划任务）

以管理员身份打开 PowerShell，在仓库根目录执行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\bootstrap.ps1
```

脚本会安装依赖（缺失时尝试 winget 安装）、构建前端、同步 `backend/dist`，并注册名为 `vocab-hub` 的开机自启计划任务，立即启动服务。

可选参数：`-Port 8080`、`-Dir C:\vocab-hub`、`-Branch master`、`-RepoUrl <仓库地址>`、`-SkipAudioCheck`、`-SkipDictBuild`、`-DbUrl "mysql+pymysql://..."`。设置 `-DbUrl` 或环境变量 `VOCAB_DB_URL` 时会写入 `backend\.env`，计划任务启动的服务也会读取；未设置则使用 SQLite。不在仓库目录执行时会自动克隆到 `-Dir`（默认 `C:\ProgramData\vocab-hub`）。

```powershell
# 使用 MySQL 的示例（密码含特殊字符时建议用单引号）
.\bootstrap.ps1 -DbUrl 'mysql+pymysql://vocab:你的密码@127.0.0.1:3306/vocab_hub?charset=utf8mb4'
```

入口脚本的参数会原样传给 `deploy.ps1`；也可以跳过入口直接执行 `.\deploy.ps1`。

日常管理：

```powershell
Get-ScheduledTask -TaskName vocab-hub
Start-ScheduledTask -TaskName vocab-hub
Stop-ScheduledTask -TaskName vocab-hub
```

外部访问需要在 Windows 防火墙或云服务器安全组中放行对应 TCP 端口。

> 迁移服务器时，复制 `backend/data/` 和 `backend/audio/` 即可保留词库、错题、原始资料和已生成音频。

## 8. 可选：配置 LM Studio 本地模型

只有使用“本地模型”生成例句、词根词缀或同族词时才需要配置。普通查询、练习、熟词和错题功能不依赖 LM Studio。

1. 在 LM Studio 中加载模型并启动本地服务。
2. 确认 OpenAI 兼容接口可访问，默认地址为 `http://127.0.0.1:1234/v1`。
3. 在启动后端的同一个 PowerShell 窗口中按需设置环境变量：

```powershell
$env:VOCAB_LOCAL_LLM_BASE_URL = "http://127.0.0.1:1234/v1"
$env:VOCAB_LOCAL_LLM_MODEL = "你的模型 ID"
$env:VOCAB_LOCAL_LLM_TIMEOUT = "180"
```

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `VOCAB_LOCAL_LLM_BASE_URL` | `http://127.0.0.1:1234/v1` | OpenAI 兼容接口地址，不带末尾 `/` |
| `VOCAB_LOCAL_LLM_MODEL` | 空 | 模型 ID；留空时自动选择服务返回的第一个非 embedding 模型 |
| `VOCAB_LOCAL_LLM_TIMEOUT` | `180` | 本地模型请求超时时间，单位秒 |

环境变量只对当前终端及由它启动的进程生效，设置后需要重启后端。服务地址和模型名也可以在 `backend/app/config.py` 中核对。

## 9. 常用检查

前端生产构建检查：

```powershell
cd E:\Projects\vocab-hub\frontend
npm run build
```

后端 Python 语法编译检查：

```powershell
cd E:\Projects\vocab-hub\backend
python -m compileall app
```

接口健康检查：启动后端后访问 `http://localhost:8000/docs`，能看到 Swagger 页面即表示 FastAPI 已正常运行。

## 10. 常见问题

### `5173` 页面正常，但 `8000` 没有新功能

`5173` 使用当前前端源码，`8000` 使用 `backend/dist` 的旧构建。重新执行第 6 节的构建和同步步骤，然后强制刷新浏览器。

### `8000` 根路径只显示 JSON

说明后端启动时没有检测到完整的 `backend/dist`。检查该目录及 `index.html`、`assets/` 是否存在，再重启后端。

### 前端提示 API 请求失败

确认后端已启动在 `8000`。如果修改了后端端口，需要同步修改 `frontend/vite.config.mjs` 中 `/api` 和 `/audio` 的代理目标，并重启 Vite。

### 启动时提示端口被占用

可以释放对应端口，或修改 Uvicorn 的 `--port`。如果修改后端端口，开发模式的 Vite 代理也必须同步调整。

### 本地模型功能不可用

检查 LM Studio 服务是否启动、模型是否已加载，以及 `VOCAB_LOCAL_LLM_BASE_URL` 是否正确。也可直接访问 `http://127.0.0.1:1234/v1/models` 检查模型列表。

### 没有声音

先检查 `backend/audio/word/` 是否已有对应 MP3。缺失音频由 edge-tts 在线生成，需要网络；生成成功后才能稳定离线播放。

### 切换到 MySQL 后启动报连接错误

确认 MySQL 服务已启动、`VOCAB_DB_URL` 中的账号密码和库名正确，且连接串带 `?charset=utf8mb4`。环境变量只对设置它的终端及其子进程生效，修改后需要重启后端。迁移存量数据时执行 `python scripts\migrate_sqlite_to_mysql.py`，先用 `--help` 可以查看参数。
