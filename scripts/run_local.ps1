<#
  AI Credits Hub —— Windows 本地演示脚本（不使用 Docker）

  用法：
    powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1
    powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Scheduler off   # 关掉自动调度，手动“立即签到”每次都会生成新任务
    powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Reset           # 清空 data/ 与密钥，重建 8 平台 / 10 模拟账号
    powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Stop            # 停掉本脚本启动的实例

  说明：只监听 127.0.0.1，只跑模拟适配器；HUB_LIVE_ENABLED 固定 false，
  对真实平台的执行请求一律 409 LIVE_NOT_APPROVED，不会发出任何外网请求。
#>
param(
    [int]$Port = 8080,
    [ValidateSet('on', 'off')][string]$Scheduler = 'on',
    [switch]$Reset,
    [switch]$Stop,
    [string]$AdminUser = 'admin',
    [string]$AdminPassword = 'password123'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$dataDir = Join-Path $root 'data'
$secretsDir = Join-Path $root 'secrets'
$keyFile = Join-Path $secretsDir 'hub_key'
$dbFile = Join-Path $dataDir 'hub.db'
$pidFile = Join-Path $dataDir 'server.pid'

function Get-HubListener {
    param([int]$p)
    $conn = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $conn) { return $null }
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($conn.OwningProcess)" -ErrorAction SilentlyContinue
    if ($proc -and $proc.CommandLine -match 'uvicorn' -and $proc.CommandLine -match 'app\.main:app') { return $proc }
    return $null
}

if ($Stop) {
    $stopped = $false
    if (Test-Path $pidFile) {
        $oldPid = (Get-Content $pidFile -Raw).Trim()
        if ($oldPid -match '^\d+$') {
            Stop-Process -Id ([int]$oldPid) -Force -ErrorAction SilentlyContinue
            Write-Host "已停止实例 PID=$oldPid"
            $stopped = $true
        }
        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    }
    $listener = Get-HubListener -p $Port
    if ($listener) {
        Stop-Process -Id $listener.ProcessId -Force -ErrorAction SilentlyContinue
        Write-Host "已停止端口 $Port 上的实例 PID=$($listener.ProcessId)"
        $stopped = $true
    }
    if (-not $stopped) { Write-Host "端口 $Port 上没有本项目的实例在运行。" }
    return
}

if ($Reset) {
    & $PSCommandPath -Stop -Port $Port | Out-Null
    Start-Sleep -Milliseconds 800
    foreach ($f in @($dbFile, "$dbFile-wal", "$dbFile-shm", $keyFile)) {
        if (Test-Path $f) { Remove-Item $f -Force }
    }
    Write-Host "已清空演示数据库与密钥（data/、secrets/）。"
}

New-Item -ItemType Directory -Force -Path $dataDir, $secretsDir | Out-Null

$env:HUB_DB_PATH = $dbFile
$env:HUB_KEY_FILE = $keyFile
$env:HUB_LIVE_ENABLED = 'false'
$env:HUB_STATIC_DIR = Join-Path $root 'frontend/dist'
if ($Scheduler -eq 'on') { $env:HUB_SCHEDULER_ENABLED = 'true' } else { $env:HUB_SCHEDULER_ENABLED = 'false' }

Push-Location $backend
try {
    if (-not (Test-Path $keyFile)) {
        python -m app.cli gen-key --out $keyFile | Out-Null
        Write-Host "已生成凭据加密密钥：$keyFile"
    }
    if (-not (Test-Path $dbFile)) {
        $AdminPassword | python -m app.cli init-admin --username $AdminUser --password-stdin | Out-Null
        Write-Host "已初始化管理员：$AdminUser"
    }

    & $PSCommandPath -Stop -Port $Port | Out-Null
    Start-Sleep -Milliseconds 600

    $outLog = Join-Path $dataDir 'server.out.log'
    $errLog = Join-Path $dataDir 'server.err.log'

    # 刚被强制停止的实例会在数据库里留下最长 120s 的单实例锁（services/instance.py STALE_SECONDS），
    # 这里遇到该错误就等待旧锁过期后重试，避免“停完立刻起”报 ConfigError。
    $proc = $null
    $ok = $false
    for ($attempt = 1; $attempt -le 6; $attempt++) {
        $proc = Start-Process -FilePath 'python' `
            -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', $Port, '--workers', '1' `
            -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput $outLog -RedirectStandardError $errLog
        Set-Content -Path $pidFile -Value $proc.Id -Encoding ascii

        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 700
            try {
                $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health/ready" -UseBasicParsing -TimeoutSec 3
                if ($r.StatusCode -eq 200) { $ok = $true; break }
            } catch { }
            if ($proc.HasExited) { break }
        }
        if ($ok) { break }

        $errText = Get-Content $errLog -Raw -ErrorAction SilentlyContinue
        if ($attempt -lt 6 -and $errText -match '单实例锁') {
            Write-Host ("旧实例锁仍有效，等待后重试（第 {0}/6 次）……" -f ($attempt + 1))
            Start-Sleep -Seconds 25
            continue
        }
        break
    }

    if ($ok) {
        Write-Host ""
        Write-Host "AI Credits Hub 已启动"
        Write-Host ("  地址：http://127.0.0.1:{0}" -f $Port)
        Write-Host ("  账号：{0} / {1}" -f $AdminUser, $AdminPassword)
        Write-Host ("  调度：{0}（on=按账号计划自动排队模拟签到；off=只手动触发）" -f $Scheduler)
        Write-Host ("  PID：{0}   日志：data\server.out.log / data\server.err.log" -f $proc.Id)
        Write-Host "  停止：powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Stop"
        Write-Host "  重置：powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Reset"
    } else {
        Write-Host "启动失败，最近日志："
        Get-Content $errLog -Tail 30 -ErrorAction SilentlyContinue
        exit 1
    }
} finally {
    Pop-Location
}
