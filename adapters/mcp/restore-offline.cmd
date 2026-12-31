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
if not exist "%TEMP%" mkdir "%TEMP%"
set "UV_PROJECT_ENVIRONMENT=%~dp0.venv"
if not exist "%~dp0..\..\.venv\Scripts\python.exe" (
  echo Workbench Python 3.11 missing. No download attempted.
  exit /b 1
)
uv sync --offline --frozen --no-config --no-build --no-install-project --no-python-downloads --project "%~dp0." --python "%~dp0..\..\.venv\Scripts\python.exe"
exit /b %errorlevel%
