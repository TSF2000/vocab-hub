#!/usr/bin/env bash
# vocab-hub 一键拉取部署脚本（Linux，systemd）
#
# 用法一（推荐，在服务器任意目录执行）：
#   curl -fsSL https://raw.githubusercontent.com/TSF2000/vocab-hub/master/deploy.sh | sudo bash
#
# 用法二（已经克隆了仓库）：
#   sudo bash deploy.sh
#
# 可选环境变量：
#   VOCAB_REPO_URL  仓库地址，默认 https://github.com/TSF2000/vocab-hub.git
#   VOCAB_BRANCH    分支，默认 master
#   VOCAB_DIR       安装目录，默认 /opt/vocab-hub
#   VOCAB_PORT      服务端口，默认 8000
#   VOCAB_SERVICE   systemd 服务名，默认 vocab-hub
#   VOCAB_PYTHON    Python 命令，默认 python3
#   VOCAB_SKIP_AUDIO_CHECK  设为 1 跳过音频缓存校验
#   VOCAB_SKIP_DICT_BUILD   设为 1 跳过词典库构建
#   VOCAB_DB_URL            MySQL 连接串，写入运行配置供服务使用
#
# 重复执行即完成更新：拉取代码 -> 安装依赖 -> 预检数据库 -> 构建前端 -> 构建词典 -> 迁移数据 -> 初始化表结构 -> 校验音频缓存 -> 预热 -> 重启服务。
# backend/data、backend/audio 不在 git 中，更新不会覆盖数据库、资料和音频缓存。
# 用 VOCAB_DB_URL 指定 MySQL 时会写入 /etc/default/<service>；脚本自动建库，连接失败时中止，不会静默回退 SQLite。
# 词典库 backend/data/dict.db 首次部署自动下载 ECDICT/CMUdict 并构建；VOCAB_SKIP_DICT_BUILD=1 可跳过。
# 音频缓存校验会补齐缺失或损坏的单词发音、中文释义和例句语音；首次补齐例句可能耗时数分钟。

set -euo pipefail

REPO_URL="${VOCAB_REPO_URL:-https://github.com/TSF2000/vocab-hub.git}"
BRANCH="${VOCAB_BRANCH:-master}"
APP_DIR="${VOCAB_DIR:-/opt/vocab-hub}"
PORT="${VOCAB_PORT:-8000}"
SERVICE_NAME="${VOCAB_SERVICE:-vocab-hub}"
PYTHON_BIN="${VOCAB_PYTHON:-python3}"
ENV_FILE="/etc/default/${SERVICE_NAME}"
UNIT_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

log()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[警告] %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[错误] %s\033[0m\n' "$*" >&2; exit 1; }

# ---------- 基本检查 ----------

[ "$(uname -s)" = "Linux" ] || die "此脚本仅用于 Linux；Windows 请使用 deploy.ps1"
[ "$(id -u)" -eq 0 ] || die "请使用 root 执行：sudo bash $0"

# 有 sudo 时把服务归属到实际登录用户，直接以 root 登录时则用 root
RUN_USER="${SUDO_USER:-root}"
if [ "$RUN_USER" != "root" ] && ! id "$RUN_USER" >/dev/null 2>&1; then
    warn "用户 $RUN_USER 不存在，服务将以 root 运行"
    RUN_USER="root"
fi

# 脚本位于仓库内时直接使用该仓库，否则安装到 VOCAB_DIR
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/backend/app/main.py" ] && [ -d "$SCRIPT_DIR/.git" ]; then
    APP_DIR="$SCRIPT_DIR"
fi

# ---------- 系统依赖 ----------

if command -v apt-get >/dev/null 2>&1; then
    PM="apt"
elif command -v dnf >/dev/null 2>&1; then
    PM="dnf"
elif command -v yum >/dev/null 2>&1; then
    PM="yum"
else
    PM=""
fi

log "安装系统依赖"
case "$PM" in
    apt)
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -y
        apt-get install -y git curl ca-certificates python3 python3-venv python3-pip
        ;;
    dnf|yum)
        "$PM" install -y git curl ca-certificates python3 python3-pip
        ;;
    *)
        warn "未识别的包管理器，跳过系统依赖安装；请确认 git/curl/python3/npm 已可用"
        ;;
esac

command -v git >/dev/null 2>&1 || die "缺少 git"
command -v curl >/dev/null 2>&1 || die "缺少 curl"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || die "缺少 $PYTHON_BIN"
"$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
    || die "需要 Python 3.10 及以上，当前版本：$("$PYTHON_BIN" -V 2>&1)"

NODE_MAJOR=""
if command -v node >/dev/null 2>&1; then
    NODE_MAJOR="$(node -v | sed 's/^v//' | cut -d. -f1)"
fi
if [ -z "$NODE_MAJOR" ] || [ "$NODE_MAJOR" -lt 18 ]; then
    log "安装 Node.js 20 LTS"
    case "$PM" in
        apt)
            curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
            apt-get install -y nodejs
            ;;
        dnf|yum)
            curl -fsSL https://rpm.nodesource.com/setup_20.x | bash -
            "$PM" install -y nodejs
            ;;
        *)
            die "需要 Node.js 18 及以上，请手动安装后重新执行"
            ;;
    esac
fi
command -v npm >/dev/null 2>&1 || die "缺少 npm"

# ---------- 拉取代码 ----------

if [ -d "$APP_DIR/.git" ]; then
    log "拉取最新代码（$BRANCH）"
    git -C "$APP_DIR" -c safe.directory="$APP_DIR" fetch --prune origin "$BRANCH"
    git -C "$APP_DIR" -c safe.directory="$APP_DIR" merge --ff-only FETCH_HEAD \
        || die "更新失败：服务器工作区有本地修改或分支分叉，请先处理：git -C $APP_DIR status"
else
    log "克隆代码到 $APP_DIR"
    mkdir -p "$(dirname "$APP_DIR")"
    git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi

# 首次由 root 克隆时，把目录交给实际运行服务的用户
if [ "$RUN_USER" != "root" ]; then
    chown -R "$RUN_USER":"$(id -gn "$RUN_USER")" "$APP_DIR" 2>/dev/null \
        || warn "无法修改 $APP_DIR 的归属用户，服务可能没有写入权限"
fi

# ---------- 停掉旧服务 ----------

if systemctl list-unit-files 2>/dev/null | grep -q "^${SERVICE_NAME}.service"; then
    log "停止旧服务"
    systemctl stop "$SERVICE_NAME" || true
fi

mkdir -p "$APP_DIR/backend/data" "$APP_DIR/backend/audio/word"
if [ "$RUN_USER" != "root" ]; then
    chown -R "$RUN_USER":"$(id -gn "$RUN_USER")" "$APP_DIR/backend/data" "$APP_DIR/backend/audio" 2>/dev/null || true
fi

# ---------- 运行配置 ----------

if [ ! -f "$ENV_FILE" ]; then
    log "生成配置文件：$ENV_FILE（修改后执行 systemctl restart $SERVICE_NAME 生效）"
    cat > "$ENV_FILE" <<'EOF'
# vocab-hub 运行配置（仅在这里放数据库、本地模型等设置）
# VOCAB_DB_URL=mysql+pymysql://user:password@127.0.0.1:3306/vocab_hub?charset=utf8mb4
# VOCAB_LOCAL_LLM_BASE_URL=http://127.0.0.1:1234/v1
# VOCAB_LOCAL_LLM_MODEL=
EOF
    chmod 644 "$ENV_FILE"
fi

# 部署命令里显式传入的 MySQL 连接串写入运行配置，供 systemd 与实际服务共用
if [ -n "${VOCAB_DB_URL:-}" ]; then
    grep -v '^VOCAB_DB_URL=' "$ENV_FILE" > "$ENV_FILE.tmp" || true
    printf 'VOCAB_DB_URL=%s\n' "$VOCAB_DB_URL" >> "$ENV_FILE.tmp"
    mv "$ENV_FILE.tmp" "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    log "已把 VOCAB_DB_URL 写入 $ENV_FILE（密码不会显示）"
else
    if command -v mysql >/dev/null 2>&1 || systemctl list-unit-files 2>/dev/null | grep -Eiq '^(mysql|mariadb)'; then
        warn "检测到本机 MySQL，但未提供 VOCAB_DB_URL，本次使用 SQLite。如需 MySQL，请设置连接串后重新部署。"
    else
        log "未提供 VOCAB_DB_URL，将使用 SQLite（$APP_DIR/backend/data/vocab.db）"
    fi
fi

# ---------- 后端依赖 ----------

log "安装 Python 依赖"
if [ ! -x "$APP_DIR/backend/.venv/bin/python" ]; then
    "$PYTHON_BIN" -m venv "$APP_DIR/backend/.venv"
fi
"$APP_DIR/backend/.venv/bin/python" -m pip install --upgrade pip
"$APP_DIR/backend/.venv/bin/python" -m pip install -r "$APP_DIR/backend/requirements.txt"

# 数据导出/导入脚本（scripts/export_data.py、scripts/import_data.py）的依赖。
# requirements.txt 已包含，这里显式安装一次，确保旧部署升级后一定能运行数据导入。
"$APP_DIR/backend/.venv/bin/python" -m pip install --quiet "SQLAlchemy>=2.0.0" "PyMySQL>=1.1.0" "python-dotenv>=1.0.0"

# ---------- 数据库预检 ----------

log "检查数据库配置（MySQL 自动建库 / 字符集校验）"
(
    if [ -f "$ENV_FILE" ]; then
        set -a
        . "$ENV_FILE"
        set +a
    fi
    "$APP_DIR/backend/.venv/bin/python" "$APP_DIR/backend/scripts/prepare_db.py"
) || die "数据库预检失败。请按上方提示修复 MySQL 服务、账号权限或 $ENV_FILE 中的 VOCAB_DB_URL"

# ---------- 前端构建 ----------

log "构建前端"
cd "$APP_DIR/frontend"
if ! npm ci --no-audit --no-fund; then
    npm install --no-audit --no-fund
fi
npm run build

log "同步前端产物到 backend/dist"
rm -rf "$APP_DIR/backend/dist"
cp -R "$APP_DIR/frontend/dist" "$APP_DIR/backend/dist"

if [ "$RUN_USER" != "root" ]; then
    chown -R "$RUN_USER":"$(id -gn "$RUN_USER")" "$APP_DIR/frontend/node_modules" "$APP_DIR/backend/dist" 2>/dev/null || true
fi

# ---------- 词典库 ----------

if [ "${VOCAB_SKIP_DICT_BUILD:-0}" = "1" ]; then
    log "跳过词典库构建（VOCAB_SKIP_DICT_BUILD=1）"
else
    log "构建本地词典库（首次下载 ECDICT/CMUdict，约 100 MB）"
    "$APP_DIR/backend/.venv/bin/python" "$APP_DIR/backend/scripts/build_dict.py" --if-missing \
        || warn "词典库构建失败，应用可以启动，但词典查询与自动补全为空。联网后重试：$APP_DIR/backend/.venv/bin/python $APP_DIR/backend/scripts/build_dict.py"
fi

# ---------- 数据迁移 ----------

log "迁移 SQLite 数据到 MySQL（全新环境自动跳过）"
(
    if [ -f "$ENV_FILE" ]; then
        set -a
        . "$ENV_FILE"
        set +a
    fi
    "$APP_DIR/backend/.venv/bin/python" "$APP_DIR/backend/scripts/migrate_sqlite_to_mysql.py"
) || warn "MySQL 迁移未完成，继续检查数据库连接"

# ---------- 建表、引导与预热 ----------

log "初始化数据库结构（幂等迁移、引导账号与词表）"
(
    if [ -f "$ENV_FILE" ]; then
        set -a
        . "$ENV_FILE"
        set +a
    fi
    export TZ=Asia/Shanghai
    "$APP_DIR/backend/.venv/bin/python" "$APP_DIR/backend/scripts/init_db.py"
) || die "数据库初始化失败。请查看上方可读错误，修复后重新执行 deploy.sh"

log "校验关键表与新增字段"
(
    if [ -f "$ENV_FILE" ]; then
        set -a
        . "$ENV_FILE"
        set +a
    fi
    "$APP_DIR/backend/.venv/bin/python" "$APP_DIR/backend/scripts/verify_schema.py"
) || die "数据库结构校验失败：关键表或新增列缺失。请执行 $APP_DIR/backend/.venv/bin/python $APP_DIR/backend/scripts/init_db.py 后重试"

log "预热音频与音标缓存"
(
    if [ -f "$ENV_FILE" ]; then
        set -a
        . "$ENV_FILE"
        set +a
    fi
    export TZ=Asia/Shanghai
    "$APP_DIR/backend/.venv/bin/python" "$APP_DIR/backend/scripts/prewarm.py"
) || warn "预热脚本异常退出，已跳过，不影响部署"

# ---------- 音频缓存校验 ----------

if [ "${VOCAB_SKIP_AUDIO_CHECK:-0}" = "1" ]; then
    log "跳过音频校验（VOCAB_SKIP_AUDIO_CHECK=1）"
else
    log "校验音频缓存（缺失或损坏自动生成，首次补齐例句可能耗时数分钟）"
    # 读取与 systemd 相同的数据库配置，避免校验脚本回落到默认 SQLite
    (
        if [ -f "$ENV_FILE" ]; then
            set -a
            . "$ENV_FILE"
            set +a
        fi
        "$APP_DIR/backend/.venv/bin/python" "$APP_DIR/backend/scripts/check_audio.py"
    ) || warn "音频校验脚本异常退出，已跳过，不影响部署"
    if [ "$RUN_USER" != "root" ]; then
        chown -R "$RUN_USER":"$(id -gn "$RUN_USER")" "$APP_DIR/backend/audio" 2>/dev/null || true
    fi
fi

# ---------- systemd 服务 ----------

log "写入 systemd 服务：$UNIT_FILE"
cat > "$UNIT_FILE" <<EOF
[Unit]
Description=vocab-hub vocabulary service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${APP_DIR}/backend
Environment=PYTHONUNBUFFERED=1
Environment=TZ=Asia/Shanghai
EnvironmentFile=-${ENV_FILE}
ExecStart=${APP_DIR}/backend/.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "$SERVICE_NAME"

if command -v ss >/dev/null 2>&1; then
    if ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN && ! systemctl is-active --quiet "$SERVICE_NAME"; then
        ss -ltnp "sport = :$PORT" 2>/dev/null || true
        die "端口 $PORT 已被其他进程占用，且 $SERVICE_NAME 未运行。请先停止占用进程，或使用 PORT 环境变量指定其他端口。"
    fi
fi

systemctl restart "$SERVICE_NAME"

# ---------- 健康检查 ----------

log "等待服务就绪"
READY=0
for _ in $(seq 1 40); do
    if curl -fsS "http://127.0.0.1:${PORT}/api/lists" >/dev/null 2>&1; then
        READY=1
        break
    fi
    sleep 1
done

if [ "$READY" -eq 1 ]; then
    log "部署完成"
else
    systemctl status "$SERVICE_NAME" --no-pager -l || true
    die "服务未在 40 秒内响应。请查看日志：journalctl -u ${SERVICE_NAME} -n 100 --no-pager"
fi

cat <<EOF

访问地址: http://<服务器IP>:${PORT}
安装目录: ${APP_DIR}
运行用户: ${RUN_USER}
数据文件: ${APP_DIR}/backend/data/vocab.db
音频缓存: ${APP_DIR}/backend/audio/word/

常用命令:
  systemctl status ${SERVICE_NAME}
  systemctl restart ${SERVICE_NAME}
  journalctl -u ${SERVICE_NAME} -f

导入词库数据（仓库自带 backend/scripts/vocab_seed.json，可重复执行）:
  cd ${APP_DIR}/backend && ./.venv/bin/python scripts/import_data.py

如果外部访问不了，请放行端口：${PORT}
  ufw allow ${PORT}/tcp          # Ubuntu/Debian
  firewall-cmd --add-port=${PORT}/tcp --permanent && firewall-cmd --reload   # CentOS/RHEL
EOF
