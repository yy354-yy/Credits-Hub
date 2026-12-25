@echo off
rem AI Credits Hub 便携启动器：放在工程目录 deploy\local\ 下，整包复制到任何位置都能跑
setlocal
cd /d "%~dp0..\.."

set PYTHONPATH=backend
set HUB_DB_PATH=data/hub.db
set HUB_KEY_FILE=secrets/hub_key
set HUB_STATIC_DIR=frontend/dist
set HUB_PUBLIC_ORIGIN=http://127.0.0.1:8898
set HUB_LIVE_ENABLED=true
set HUB_SCHEDULER_ENABLED=true

rem 已在运行就不重复启动（端口被占用时直接退出）
netstat -ano | findstr /C:":8898" | findstr /C:"LISTENING" >nul && (
  echo Hub already running on http://127.0.0.1:8898
  timeout /t 3 >nul
  exit /b 0
)

rem 清理上次异常退出留下的单实例锁
backend\.venv\Scripts\python.exe deploy\local\clear_lock.py

start "AI Credits Hub" /min cmd /c "backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8898 >> data\hub8898.out.log 2>&1"
echo Hub starting on http://127.0.0.1:8898 (最小化窗口即服务本体，勿关)
timeout /t 3 >nul
