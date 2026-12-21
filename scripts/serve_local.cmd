@echo off
REM AI Credits Hub - Windows 常驻启动器（供计划任务 AICreditsHub 调用）
REM 为什么用 .cmd 而不是 .ps1：PowerShell 把 uvicorn 的 stderr INFO 当 NativeCommandError，
REM 在 ErrorActionPreference=Stop 下脚本会自己退出；cmd 的重定向没有这个副作用。
REM 计划任务 /TR 有 261 字符限制，所以这里用相对路径 + pushd。

set "ROOT=%~dp0.."
pushd "%ROOT%"

set "HUB_DB_PATH=%ROOT%\data\hub.db"
set "HUB_KEY_FILE=%ROOT%\secrets\hub_key"
set "HUB_STATIC_DIR=%ROOT%\frontend\dist"
set "HUB_LIVE_ENABLED=true"
set "HUB_SCHEDULER_ENABLED=true"
set "HUB_EXECUTOR_CONCURRENCY=8"
set "HUB_PLATFORM_MIN_INTERVAL_MS=0"

cd /d "%ROOT%\backend"
echo [%DATE% %TIME%] starting hub on http://127.0.0.1:8080 >> "%ROOT%\data\server.out.log"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --workers 1 1>> "%ROOT%\data\server.out.log" 2>> "%ROOT%\data\server.err.log"
set "CODE=%ERRORLEVEL%"
echo [%DATE% %TIME%] hub exited with code %CODE% >> "%ROOT%\data\server.out.log"
popd
exit /b %CODE%
