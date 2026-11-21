#Requires -Version 5.1
<#
vocab-hub 一键拉取部署脚本（Windows，计划任务开机自启）

用法（以管理员身份打开 PowerShell）：
    Set-ExecutionPolicy -Scope Process Bypass -Force
    .\deploy.ps1

参数示例：
    .\deploy.ps1 -Port 8080
    .\deploy.ps1 -RepoUrl https://github.com/TSF2000/vocab-hub.git -Branch master -Dir C:\vocab-hub

全新机器（已装 Python/Node/MySQL 并准备好数据库连接）可下载单文件后直接执行：
    powershell -ExecutionPolicy Bypass -Command "iwr https://raw.githubusercontent.com/TSF2000/vocab-hub/master/deploy.ps1 -OutFile $env:TEMP\vocab-deploy.ps1; & $env:TEMP\vocab-deploy.ps1 -DbUrl 'mysql+pymysql://user:pass@127.0.0.1:3306/vocab_hub?charset=utf8mb4'"

重复执行即完成更新：拉取代码 -> 安装依赖 -> 预检数据库（自动建库）-> 构建前端 -> 构建词典 -> 迁移数据 -> 初始化表结构（补列/回填）-> 校验表结构 -> 校验音频缓存 -> 预热 -> 重启服务。
停旧服务被安排在最后一步，前面的构建与迁移不会造成整段停机；服务日志写入 backend\logs。
backend\data、backend\audio 不在 git 中，更新不会覆盖数据库、资料和音频缓存。
用 -DbUrl 或 VOCAB_DB_URL 指定 MySQL；脚本会写入 backend\.env 并自动建库，连接失败时中止而不会静默回退 SQLite。
词典库 backend\data\dict.db 首次部署自动下载 ECDICT/CMUdict 并构建（约 100 MB）；加 -SkipDictBuild 可跳过。
音频缓存校验会补齐缺失或损坏的单词发音、中文释义和例句语音；加 -SkipAudioCheck 可跳过。
#>
[CmdletBinding()]
param(
    [string]$RepoUrl = "https://github.com/TSF2000/vocab-hub.git",
    [string]$Branch = "master",
    [string]$Dir = (Join-Path $env:ProgramData "vocab-hub"),
    [int]$Port = 8000,
    [string]$ServiceName = "vocab-hub",
    [string]$DbUrl = "",
    [switch]$RunOnly,
    [switch]$SkipAudioCheck,
    [switch]$SkipDictBuild
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[警告] $Message" -ForegroundColor Yellow
}

function Fail([string]$Message) {
    Write-Host "[错误] $Message" -ForegroundColor Red
    exit 1
}

function Get-BackendDbUrl([string]$BackendDir) {
    $envFile = Join-Path $BackendDir ".env"
    if (-not (Test-Path $envFile)) { return "" }
    foreach ($line in (Get-Content -Path $envFile -Encoding UTF8)) {
        if ($line -match '^\s*VOCAB_DB_URL\s*=\s*(.*)$') {
            $value = $matches[1].Trim()
            if ($value.StartsWith('"') -and $value.EndsWith('"')) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            elseif ($value.StartsWith("'") -and $value.EndsWith("'")) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            return $value
        }
    }
    return ""
}

function Set-BackendDbUrl([string]$BackendDir, [string]$DatabaseUrl) {
    $envFile = Join-Path $BackendDir ".env"
    $lines = @()
    if (Test-Path $envFile) {
        $lines = @(Get-Content -Path $envFile -Encoding UTF8)
    }
    $updated = New-Object System.Collections.Generic.List[string]
    $found = $false
    foreach ($line in $lines) {
        if ($line -match '^\s*VOCAB_DB_URL\s*=') {
            if (-not $found) {
                $updated.Add("VOCAB_DB_URL=$DatabaseUrl")
                $found = $true
            }
        }
        else {
            $updated.Add($line)
        }
    }
    if (-not $found) { $updated.Add("VOCAB_DB_URL=$DatabaseUrl") }
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines($envFile, $updated, $utf8)
    $env:VOCAB_DB_URL = $DatabaseUrl
    Write-Host "[配置] 已写入 $envFile 的 VOCAB_DB_URL（密码不会显示）" -ForegroundColor Cyan
}

# 计划任务调用此分支：前台运行服务
if ($RunOnly) {
    $backend = Join-Path $PSScriptRoot "backend"
    $pythonExe = Join-Path $backend ".venv\Scripts\python.exe"
    if (-not (Test-Path $pythonExe)) {
        Fail "虚拟环境不存在，请先执行 deploy.ps1 完成部署：$pythonExe"
    }
    $logDir = Join-Path $backend "logs"
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    $stdoutLog = Join-Path $logDir "server.out.log"
    $stderrLog = Join-Path $logDir "server.err.log"
    $env:TZ = "Asia/Shanghai"
    # 前台等待子进程，计划任务保持运行；输出落盘便于健康检查失败时排查
    $proc = Start-Process -FilePath $pythonExe `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "$Port") `
        -WorkingDirectory $backend -NoNewWindow -PassThru `
        -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
    $proc.WaitForExit()
    exit $proc.ExitCode
}

# ---------- 基本检查 ----------

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Fail "请以管理员身份运行 PowerShell 后重新执行（右键“以管理员身份运行”）"
}

# 脚本位于仓库内时直接使用该仓库，否则安装到 -Dir
$appDir = $Dir
if ((Test-Path (Join-Path $PSScriptRoot "backend\app\main.py")) -and (Test-Path (Join-Path $PSScriptRoot ".git"))) {
    $appDir = $PSScriptRoot
}

# ---------- 基础工具 ----------

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

function Ensure-Tool([string]$Command, [string]$PackageId, [string]$DisplayName, [string]$Hint) {
    if (Get-Command $Command -ErrorAction SilentlyContinue) { return }
    if (Get-Command winget.exe -ErrorAction SilentlyContinue) {
        Write-Warn "未找到 $DisplayName，尝试用 winget 安装 ..."
        & winget.exe install --id $PackageId -e --source winget --accept-package-agreements --accept-source-agreements --silent | Out-Null
        Update-SessionPath
    }
    if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) {
        Fail "未找到 $DisplayName，请安装后重试：$Hint"
    }
}

Ensure-Tool -Command "git" -PackageId "Git.Git" -DisplayName "Git" -Hint "https://git-scm.com/download/win"
Ensure-Tool -Command "python" -PackageId "Python.Python.3.12" -DisplayName "Python 3.10+" -Hint "https://www.python.org/downloads/windows/"
Ensure-Tool -Command "npm.cmd" -PackageId "OpenJS.NodeJS.LTS" -DisplayName "Node.js 18+" -Hint "https://nodejs.org/zh-cn/download"
Ensure-Tool -Command "node" -PackageId "OpenJS.NodeJS.LTS" -DisplayName "Node.js 18+" -Hint "https://nodejs.org/zh-cn/download"

$pythonVersion = & python -c "import sys; print(sys.version_info[0] * 100 + sys.version_info[1])"
if ($LASTEXITCODE -ne 0 -or -not $pythonVersion -or [int]$pythonVersion -lt 310) {
    Fail "需要 Python 3.10 及以上，当前版本：$(& python -V 2>&1)"
}
$nodeVersion = (& node -v 2>$null)
if (-not $nodeVersion -or [int](($nodeVersion.TrimStart('v') -split '\.')[0]) -lt 18) {
    Fail "需要 Node.js 18 及以上，当前版本：$nodeVersion"
}

# ---------- 停掉旧服务 ----------

function Stop-ServiceOnPort([int]$ListenPort, [string]$TaskName) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
    }
    for ($i = 0; $i -lt 10; $i++) {
        $listeners = @(Get-NetTCPConnection -LocalPort $ListenPort -State Listen -ErrorAction SilentlyContinue)
        if (-not $listeners) { return }
        foreach ($listener in $listeners) {
            if ($listener.OwningProcess -eq $PID) { continue }
            $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" -ErrorAction SilentlyContinue
            $commandLine = if ($proc) { [string]$proc.CommandLine } else { "" }
            if ($commandLine -match 'uvicorn\s+app\.main:app') {
                Stop-Process -Id $listener.OwningProcess -Force -ErrorAction SilentlyContinue
            }
            else {
                Fail "端口 $ListenPort 被其他进程占用（PID $($listener.OwningProcess)）：$commandLine。请先停止该进程，或使用 -Port 指定其他端口。"
            }
        }
        Start-Sleep -Seconds 1
    }
    if (Get-NetTCPConnection -LocalPort $ListenPort -State Listen -ErrorAction SilentlyContinue) {
        Fail "端口 $ListenPort 仍被占用，服务无法启动。请停止占用进程后重试。"
    }
}

# ---------- 拉取代码 ----------

if (Test-Path (Join-Path $appDir ".git")) {
    Write-Step "拉取最新代码（$Branch）"
    Push-Location $appDir
    try {
        & git.exe fetch --prune origin $Branch
        if ($LASTEXITCODE -ne 0) { Fail "git fetch 失败：$RepoUrl" }
        & git.exe merge --ff-only FETCH_HEAD
        if ($LASTEXITCODE -ne 0) {
            Fail "更新失败：服务器工作区有本地修改或分支分叉，请先处理：git -C `"$appDir`" status"
        }
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Step "克隆代码到 $appDir"
    $parent = Split-Path -Parent $appDir
    if ($parent -and -not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    & git.exe clone --branch $Branch $RepoUrl $appDir
    if ($LASTEXITCODE -ne 0) { Fail "git clone 失败：$RepoUrl" }
}

$backend = Join-Path $appDir "backend"
$frontend = Join-Path $appDir "frontend"
$pythonExe = Join-Path $backend ".venv\Scripts\python.exe"

New-Item -ItemType Directory -Path (Join-Path $backend "data"), (Join-Path $backend "audio\word") -Force | Out-Null

# ---------- 数据库连接配置 ----------

$databaseUrl = if ($DbUrl) { $DbUrl } else { $env:VOCAB_DB_URL }
if (-not $databaseUrl) {
    $databaseUrl = Get-BackendDbUrl -BackendDir $backend
    if ($databaseUrl) {
        Write-Host "[配置] 沿用 backend\.env 中已有的 VOCAB_DB_URL（密码不会显示）" -ForegroundColor Cyan
    }
}
if ($databaseUrl) {
    $env:VOCAB_DB_URL = $databaseUrl
    Set-BackendDbUrl -BackendDir $backend -DatabaseUrl $databaseUrl
}
else {
    $mysqlService = Get-Service -Name "MySQL*" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($mysqlService) {
        Write-Warn "检测到 MySQL 服务（$($mysqlService.Name)），但未提供 -DbUrl 或 VOCAB_DB_URL，本次使用 SQLite。"
        Write-Warn "如需 MySQL，请重新执行：.\deploy.ps1 -DbUrl 'mysql+pymysql://用户:密码@127.0.0.1:3306/vocab_hub?charset=utf8mb4'"
    }
    else {
        Write-Host "[配置] 未提供 -DbUrl 或 VOCAB_DB_URL，将使用 SQLite（backend\data\vocab.db）" -ForegroundColor Cyan
    }
}

# ---------- 后端依赖 ----------

Write-Step "安装 Python 依赖"
if (-not (Test-Path $pythonExe)) {
    & python -m venv (Join-Path $backend ".venv")
    if ($LASTEXITCODE -ne 0) { Fail "创建虚拟环境失败" }
}
& $pythonExe -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { Fail "pip 升级失败" }
& $pythonExe -m pip install -r (Join-Path $backend "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "Python 依赖安装失败" }

# 数据导出/导入脚本（scripts\export_data.py、scripts\import_data.py）的依赖。
# requirements.txt 已包含，这里显式安装一次，确保旧部署升级后一定能运行数据导入。
& $pythonExe -m pip install --quiet "SQLAlchemy>=2.0.0" "PyMySQL>=1.1.0" "python-dotenv>=1.0.0"
if ($LASTEXITCODE -ne 0) { Fail "数据脚本依赖安装失败" }

# ---------- 数据库预检 ----------

Write-Step "检查数据库配置（MySQL 自动建库 / 字符集校验）"
Push-Location $backend
try {
    $env:TZ = "Asia/Shanghai"
    & $pythonExe "scripts\prepare_db.py"
    if ($LASTEXITCODE -ne 0) {
        Fail "数据库预检失败。请按上方提示修复 MySQL 服务、账号权限或 backend\.env 中的 VOCAB_DB_URL 后重试"
    }
}
finally {
    Pop-Location
}

# ---------- 前端构建 ----------

Write-Step "构建前端"
Push-Location $frontend
try {
    & npm.cmd ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) {
        & npm.cmd install --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { Fail "npm 依赖安装失败" }
    }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { Fail "前端构建失败" }
}
finally {
    Pop-Location
}

Write-Step "同步前端产物到 backend\dist"
if (Test-Path (Join-Path $backend "dist")) {
    Remove-Item -Recurse -Force (Join-Path $backend "dist")
}
Copy-Item -Recurse (Join-Path $frontend "dist") (Join-Path $backend "dist")

# ---------- 词典库 ----------

if ($SkipDictBuild) {
    Write-Step "跳过词典库构建（-SkipDictBuild）"
}
else {
    Write-Step "构建本地词典库（首次下载 ECDICT/CMUdict，约 100 MB）"
    Push-Location $backend
    try {
        & $pythonExe "scripts\build_dict.py" --if-missing
        if ($LASTEXITCODE -ne 0) {
            Write-Warn "词典库构建失败，应用可以启动，但词典查询与自动补全为空。联网后重试：cd `"$backend`"; .\.venv\Scripts\python.exe scripts\build_dict.py"
        }
    }
    finally {
        Pop-Location
    }
}

# ---------- 数据迁移 ----------

Write-Step "迁移 SQLite 数据到 MySQL（全新环境自动跳过）"
Push-Location $backend
try {
    $env:TZ = "Asia/Shanghai"
    & $pythonExe "scripts\migrate_sqlite_to_mysql.py"
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "MySQL 迁移未完成（退出码 $LASTEXITCODE），继续检查数据库连接"
    }
}
finally {
    Pop-Location
}

# ---------- 建表、引导与预热 ----------

Write-Step "初始化数据库结构（幂等迁移、引导账号与词表）"
Push-Location $backend
try {
    $env:TZ = "Asia/Shanghai"
    & $pythonExe "scripts\init_db.py"
    if ($LASTEXITCODE -ne 0) {
        Fail "数据库初始化失败。请查看上方可读错误，修复后重新执行 deploy.ps1"
    }
}
finally {
    Pop-Location
}

Write-Step "校验关键表与新增字段"
Push-Location $backend
try {
    & $pythonExe "scripts\verify_schema.py"
    if ($LASTEXITCODE -ne 0) {
        Fail "数据库结构校验失败：关键表或新增列缺失。请执行 backend\.venv\Scripts\python.exe scripts\init_db.py 后重试"
    }
}
finally {
    Pop-Location
}

Write-Step "预热音频与音标缓存"
Push-Location $backend
try {
    $env:TZ = "Asia/Shanghai"
    & $pythonExe "scripts\prewarm.py"
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "预热脚本异常退出（$LASTEXITCODE），已跳过，不影响部署"
    }
}
finally {
    Pop-Location
}

# ---------- 音频缓存校验 ----------

if ($SkipAudioCheck) {
    Write-Step "跳过音频校验（-SkipAudioCheck）"
}
else {
    Write-Step "校验音频缓存（缺失或损坏自动生成）"
    Push-Location $backend
    try {
        & $pythonExe "scripts\check_audio.py"
        if ($LASTEXITCODE -ne 0) {
            Write-Warn "音频校验脚本异常退出（$LASTEXITCODE），已跳过，不影响部署"
        }
    }
    finally {
        Pop-Location
    }
}

# ---------- 计划任务 ----------

$scriptPath = Join-Path $appDir "deploy.ps1"
if (-not (Test-Path $scriptPath)) {
    if (-not $PSCommandPath) { Fail "找不到 deploy.ps1，请把它放到 $appDir 后重试" }
    Copy-Item -Path $PSCommandPath -Destination $scriptPath -Force
}

Write-Step "注册开机自启计划任务：$ServiceName"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`" -RunOnly -Port $Port"
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)
Write-Step "停止旧服务并释放端口 $Port（尽量缩短停机）"
Stop-ServiceOnPort -ListenPort $Port -TaskName $ServiceName

Register-ScheduledTask -TaskName $ServiceName -Action $action -Trigger $trigger `
    -Settings $settings -User "SYSTEM" -RunLevel Highest -Force | Out-Null

Start-ScheduledTask -TaskName $ServiceName

# ---------- 健康检查 ----------

Write-Step "等待服务就绪"
$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/api/lists" -TimeoutSec 3
        if ($response.StatusCode -eq 200) {
            $ready = $true
            break
        }
    }
    catch {
        Start-Sleep -Seconds 1
    }
}

if ($ready) {
    Write-Step "部署完成"
}
else {
    $taskInfo = Get-ScheduledTaskInfo -TaskName $ServiceName -ErrorAction SilentlyContinue
    if ($taskInfo) {
        Write-Host "[诊断] 计划任务状态：$($taskInfo.LastTaskResult)" -ForegroundColor Yellow
    }
    Fail "服务未在 40 秒内响应。请查看日志：$backend\logs\server.err.log，并执行 Get-ScheduledTask -TaskName $ServiceName 检查任务状态"
}

$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    Select-Object -First 1).IPAddress
if (-not $ip) { $ip = "localhost" }

Write-Host ""
Write-Host "访问地址: http://${ip}:$Port"
Write-Host "安装目录: $appDir"
Write-Host "数据文件: $appDir\backend\data\vocab.db"
Write-Host "音频缓存: $appDir\backend\audio\word"
Write-Host "服务日志: $appDir\backend\logs\server.out.log / server.err.log"
Write-Host ""
Write-Host "常用命令:"
Write-Host "  Get-ScheduledTask -TaskName $ServiceName"
Write-Host "  Start-ScheduledTask -TaskName $ServiceName"
Write-Host "  Stop-ScheduledTask -TaskName $ServiceName"
Write-Host ""
Write-Host "导入词库数据（仓库自带 backend\scripts\vocab_seed.json，可重复执行）:"
Write-Host "  cd $appDir\backend; .\.venv\Scripts\python.exe scripts\import_data.py"
Write-Host ""
Write-Host "如果外部访问不了，请在防火墙/安全组放行 TCP $Port"
