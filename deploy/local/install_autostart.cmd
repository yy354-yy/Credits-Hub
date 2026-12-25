@echo off
rem ===== AI Credits Hub 开机自启注册 =====
rem 在「当前这份工程」里运行一次即可；以后整包移动位置后，
rem 到新位置再运行一次本脚本即可更新自启动指向（旧指向自动覆盖）。
cd /d "%~dp0"
set ENTRY=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\AICreditsHub.cmd
> "%ENTRY%" echo @call "%~dp0start_local.cmd"
echo autostart registered: %ENTRY%
echo (points to %~dp0start_local.cmd)
pause
