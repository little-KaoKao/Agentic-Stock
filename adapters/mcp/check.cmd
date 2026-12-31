@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "TEMP=%~dp0..\..\.cache\tmp"
set "TMP=%TEMP%"
set "UV_CACHE_DIR=%~dp0..\..\.cache\uv"
set "UV_PYTHON_DOWNLOADS=never"
set "UV_OFFLINE=1"
set "STOCK_OFFLINE=1"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Adapter environment missing. Run restore-offline.cmd in this folder.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -I -B -X utf8 "%~dp0check.py"
exit /b %errorlevel%
