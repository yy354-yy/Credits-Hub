<#
  AI Credits Hub —— 启动脚本（真实上游执行开启）
  与 run_local.ps1 区别：HUB_LIVE_ENABLED=true，允许 /v1/* 与真实平台交互。
#>
param(
    [int]$Port = 8080,
    [ValidateSet('on', 'off')][string]$Scheduler = 'on'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$dataDir = Join-Path $root 'data'
$secretsDir = Join-Path $root 'secrets'
$pidFile = Join-Path $dataDir 'server.pid'
$dbFile = Join-Path $dataDir 'hub.db'
$keyFile = Join-Path $secretsDir 'hub_key'
$outLog = Join-Path $dataDir 'server.out.log'
$errLog = Join-Path $dataDir 'server.err.log'

# stop any instance already listening on the port (kill by listening PID)
for ($i = 0; $i -lt 5; $i++) {
    $conn = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $conn) { break }
    $oldPid = $conn.OwningProcess
    Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue
    Write-Host ("stopped old instance PID={0} on port {1}" -f $oldPid, $Port)
    Start-Sleep -Milliseconds 800
}
# a force-killed instance leaves the single-instance lock behind; clear it
$clearLock = Join-Path $root 'scripts\clear_instance_lock.py'
if (Test-Path $clearLock) { python $clearLock $dbFile | Out-Null }
if (Test-Path $pidFile) { Remove-Item $pidFile -Force -ErrorAction SilentlyContinue }

New-Item -ItemType Directory -Force -Path $dataDir, $secretsDir | Out-Null

$env:HUB_DB_PATH = $dbFile
$env:HUB_KEY_FILE = $keyFile
$env:HUB_STATIC_DIR = Join-Path $root 'frontend/dist'
$env:HUB_LIVE_ENABLED = 'true'
$env:HUB_EXECUTOR_CONCURRENCY = '8'
$env:HUB_PLATFORM_MIN_INTERVAL_MS = '0'
if ($Scheduler -eq 'on') { $env:HUB_SCHEDULER_ENABLED = 'true' } else { $env:HUB_SCHEDULER_ENABLED = 'false' }

$proc = Start-Process -FilePath 'python' `
    -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', $Port, '--workers', '1' `
    -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $outLog -RedirectStandardError $errLog
Set-Content -Path $pidFile -Value $proc.Id -Encoding ascii

$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 700
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health/ready" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -eq 200) { $ok = $true; break }
    } catch { }
    if ($proc.HasExited) { break }
}

if ($ok) {
    Write-Host "AI Credits Hub 已启动（LIVE=true） http://127.0.0.1:$Port  PID=$($proc.Id)"
} else {
    Write-Host "启动失败，最近日志："
    Get-Content $errLog -Tail 40 -ErrorAction SilentlyContinue
    exit 1
}
