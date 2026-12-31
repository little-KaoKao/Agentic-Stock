@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
call "%~dp0stock.cmd" backup create
set "backupResult=%errorlevel%"
if /I not "%~1"=="--no-pause" pause
exit /b %backupResult%
