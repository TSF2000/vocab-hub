# 外层一键入口：识别环境 -> 拉取最新代码 -> 用子进程执行最新的 deploy.ps1
# 具体部署逻辑全部留在 deploy.ps1；本文件只保持这三个步骤，尽量不需要再改。
# 用法：.\bootstrap.ps1 [-NoPull] [传给 deploy.ps1 的参数...]
$ErrorActionPreference = "Stop"

$isWindowsHost = if (Get-Variable IsWindows -ErrorAction SilentlyContinue) { $IsWindows } else { $env:OS -eq "Windows_NT" }
if (-not $isWindowsHost) {
    Write-Host "[错误] 当前不是 Windows 环境，请改用 ./bootstrap.sh" -ForegroundColor Red
    exit 1
}

if (-not $PSScriptRoot) {
    Write-Host "[错误] 无法确定脚本所在目录，请用 -File 方式运行：powershell -File bootstrap.ps1" -ForegroundColor Red
    exit 1
}
$root = $PSScriptRoot

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "[错误] 未找到 git，请先安装 Git for Windows 并加入 PATH" -ForegroundColor Red
    exit 1
}

Push-Location $root
try {
    git rev-parse --is-inside-work-tree 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[错误] $root 不是 Git 仓库。请先克隆代码，再运行本脚本：" -ForegroundColor Red
        Write-Host "  git clone <仓库地址> vocab-hub; cd vocab-hub; .\bootstrap.ps1"
        exit 1
    }

    # 参数原样透传给 deploy.ps1；-NoPull 仅由本入口消费
    $deployArgs = @()
    $noPull = $false
    foreach ($item in $args) {
        if ($item -eq "-NoPull") { $noPull = $true } else { $deployArgs += $item }
    }

    if (-not $noPull) {
        Write-Host "[bootstrap] 拉取最新代码..." -ForegroundColor Cyan
        git pull --ff-only
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[错误] git pull 失败，已停止部署。请修复网络或本地改动后重试；离线时可加 -NoPull 跳过拉取。" -ForegroundColor Red
            exit $LASTEXITCODE
        }
    }
    else {
        Write-Host "[bootstrap] 已跳过拉取（-NoPull）" -ForegroundColor Cyan
    }

    # 拉取之后再定位并启动 deploy.ps1，确保本次使用磁盘上的最新版本
    $deploy = Join-Path $root "deploy.ps1"
    if (-not (Test-Path -LiteralPath $deploy)) {
        Write-Host "[错误] 未找到 $deploy，仓库可能不完整" -ForegroundColor Red
        exit 1
    }

    $hostExe = (Get-Process -Id $PID).Path
    if (-not $hostExe -or $hostExe -notmatch "(?i)(powershell|pwsh)\.exe$") {
        $hostExe = "powershell.exe"
    }

    Write-Host "[bootstrap] 使用最新部署脚本：$deploy" -ForegroundColor Cyan
    & $hostExe -NoProfile -ExecutionPolicy Bypass -File $deploy @deployArgs
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
