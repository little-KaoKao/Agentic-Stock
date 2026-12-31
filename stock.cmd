@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".cache\tmp" mkdir ".cache\tmp"
set "TEMP=%CD%\.cache\tmp"
set "TMP=%TEMP%"
set "UV_CACHE_DIR=%CD%\.cache\uv"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONNOUSERSITE=1"
if not exist ".venv\Scripts\python.exe" (
  echo Missing project Python. See README.md for offline recovery.
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -m stock %*
exit /b %errorlevel%
