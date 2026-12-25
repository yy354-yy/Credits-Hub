@echo off
rem AI Credits Hub stopper
cd /d "%~dp0..\.."
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /C:":8898" ^| findstr /C:"LISTENING"') do taskkill /F /PID %%p >nul 2>&1
echo Hub stopped.
timeout /t 2 >nul
