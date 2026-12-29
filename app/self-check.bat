@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
if exist "%~dp0self-check-guide.txt" (
    type "%~dp0self-check-guide.txt"
) else (
    echo Press any key to start the local check. See LOCAL_RECOVERY.md for help.
)
pause >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -SelfCheck -NonInteractive
if errorlevel 1 echo Check incomplete. See LOCAL_RECOVERY.md.
pause
