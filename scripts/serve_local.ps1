<#
  AI Credits Hub —— 前台运行器（供计划任务/终端直接占用，不派生后台进程）

  与 scripts/run_local.ps1 的区别：本脚本把 uvicorn 跑在前台，进程生命周期等于脚本生命周期，
  适合交给 Windows 计划任务托管，避免父进程退出时把服务一起带走。

  用法：
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/serve_local.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/serve_local.ps1 -Port 8081 -Scheduler off
#>
param(
    [int]$Port = 8080,
    [ValidateSet('on', 'off')][string]$Scheduler = 'on'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

$env:HUB_DB_PATH = Join-Path $root 'data/hub.db'
$env:HUB_KEY_FILE = Join-Path $root 'secrets/hub_key'
$env:HUB_LIVE_ENABLED = 'true'
$env:HUB_STATIC_DIR = Join-Path $root 'frontend/dist'
$env:HUB_EXECUTOR_CONCURRENCY = '8'
$env:HUB_PLATFORM_MIN_INTERVAL_MS = '0'
if ($Scheduler -eq 'on') { $env:HUB_SCHEDULER_ENABLED = 'true' } else { $env:HUB_SCHEDULER_ENABLED = 'false' }

$outLog = Join-Path $root 'data/server.out.log'
$errLog = Join-Path $root 'data/server.err.log'

Write-Host ("[{0}] starting AI Credits Hub on http://127.0.0.1:{1} (scheduler={2})" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Port, $Scheduler)

Set-Location (Join-Path $root 'backend')
# 交给 cmd 做重定向：PowerShell 把 uvicorn 的 stderr INFO 当成 NativeCommandError，
# 在 ErrorActionPreference=Stop 下会直接终止脚本；cmd 的 >> 没有这个副作用。
$line = "python -m uvicorn app.main:app --host 127.0.0.1 --port $Port --workers 1 1>> `"$outLog`" 2>> `"$errLog`""
cmd.exe /c $line
exit $LASTEXITCODE
