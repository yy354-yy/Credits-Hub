@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   AI Credits Hub - update server 8898
echo ============================================
python "%~dp0scripts\deploy_server.py"
if errorlevel 1 goto failed
echo.
echo [OK] server updated: http://62.234.114.23:8898
goto end
:failed
echo.
echo [FAILED] update did not finish. Send the output above to the bot.
:end
ping -n 8 127.0.0.1 >nul
