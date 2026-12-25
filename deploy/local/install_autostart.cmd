@echo off
rem ===== AI Credits Hub autostart registration =====
rem Run once inside THIS folder; re-run after moving the folder.
cd /d "%~dp0"
set ENTRY=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\AICreditsHub.cmd
> "%ENTRY%" echo @call "%~dp0start_local.cmd"
echo autostart registered: %ENTRY%
pause
