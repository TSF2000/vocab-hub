#!/usr/bin/env bash
# 外层一键入口：识别环境 -> 拉取最新代码 -> 用子进程执行最新的 deploy.sh
# 具体部署逻辑全部留在 deploy.sh；本文件只保持这三个步骤，尽量不需要再改。
# 用法：./bootstrap.sh [--no-pull] [传给 deploy.sh 的参数...]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "$(uname -s)" in
    Linux) ;;
    Darwin)
        echo "[错误] 暂不支持 macOS 一键部署（deploy.sh 依赖 apt 与 systemd）。请在 macOS 上按开发模式手动启动。" >&2
        exit 1
        ;;
    MINGW* | MSYS* | CYGWIN*)
        echo "[错误] 当前是 Windows 环境，请改用 PowerShell 入口：.\\bootstrap.ps1" >&2
        exit 1
        ;;
    *)
        echo "[错误] 不支持的系统：$(uname -s)，仅支持 Linux。" >&2
        exit 1
        ;;
esac

if ! command -v git >/dev/null 2>&1; then
    echo "[错误] 未找到 git，请先安装 Git 后重试。" >&2
    exit 1
fi

if ! git -C "$SCRIPT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "[错误] $SCRIPT_DIR 不是 Git 仓库。请先克隆代码，再运行本脚本：" >&2
    echo "  git clone <仓库地址> vocab-hub && cd vocab-hub && ./bootstrap.sh" >&2
    exit 1
fi

NO_PULL=0
if [ "${1:-}" = "--no-pull" ]; then
    NO_PULL=1
    shift
fi

if [ "$NO_PULL" -eq 0 ]; then
    echo "[bootstrap] 拉取最新代码..."
    if ! git -C "$SCRIPT_DIR" pull --ff-only; then
        echo "[错误] git pull 失败，已停止部署。请修复网络或本地改动后重试；离线时可加 --no-pull 跳过拉取。" >&2
        exit 1
    fi
else
    echo "[bootstrap] 已跳过拉取（--no-pull）"
fi

# 拉取之后再定位并启动 deploy.sh，确保本次使用磁盘上的最新版本
if [ ! -f "$SCRIPT_DIR/deploy.sh" ]; then
    echo "[错误] 未找到 $SCRIPT_DIR/deploy.sh，仓库可能不完整。" >&2
    exit 1
fi

echo "[bootstrap] 使用最新部署脚本：$SCRIPT_DIR/deploy.sh"
exec bash "$SCRIPT_DIR/deploy.sh" "$@"
