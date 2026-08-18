@echo off
REM swing-trader dev launcher (double-click friendly).
REM All logic lives in run.ps1 -- this wrapper only sets up the console.
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
if errorlevel 1 pause
