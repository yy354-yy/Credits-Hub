@echo off
rem AI Credits Hub portable launcher (works from any folder location)
setlocal
cd /d "%~dp0..\.."

set PYTHONPATH=backend
set HUB_DB_PATH=data/hub.db
set HUB_KEY_FILE=secrets/hub_key
set HUB_STATIC_DIR=frontend/dist
set HUB_PUBLIC_ORIGIN=http://127.0.0.1:8898
set HUB_LIVE_ENABLED=true
set HUB_SCHEDULER_ENABLED=true

rem skip if already running
netstat -ano | findstr /C:":8898" | findstr /C:"LISTENING" >nul && (
  echo Hub already running on http://127.0.0.1:8898
  timeout /t 3 >nul
  exit /b 0
)

rem clear stale single-instance lock from a previous crash
backend\.venv\Scripts\python.exe deploy\local\clear_lock.py

start "AI Credits Hub" /min cmd /c "backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8898 >> data\hub8898.out.log 2>&1"
echo Hub starting on http://127.0.0.1:8898 (keep the minimized window open)
timeout /t 3 >nul
