@echo off
rem AI Credits Hub local launcher (data migrated from cloud)
cd /d D:\HUB\AI-Credits-Hub-latest-2026-12-21\AI-Credits-Hub
set PYTHONPATH=backend
set HUB_DB_PATH=data/hub.db
set HUB_KEY_FILE=secrets/hub_key
set HUB_STATIC_DIR=frontend/dist
set HUB_PUBLIC_ORIGIN=http://127.0.0.1:8898
set HUB_LIVE_ENABLED=true
set HUB_SCHEDULER_ENABLED=true
backend\.venv\Scripts\python.exe deploy\local\clear_lock.py
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8898
