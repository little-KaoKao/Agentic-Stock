@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".cache\tmp" mkdir ".cache\tmp"
set "TEMP=%CD%\.cache\tmp"
set "TMP=%TEMP%"
set "UV_CACHE_DIR=%CD%\.cache\uv"
set "UV_PYTHON_DOWNLOADS=never"
set "UV_PYTHON_INSTALL_DIR=%APPDATA%\uv\python"
set "UV_PROJECT_ENVIRONMENT=%CD%\.venv"
set "UV_OFFLINE=1"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONNOUSERSITE=1"
set "STOCK_OFFLINE=1"
if /I "%~1"=="--verify" set "UV_PROJECT_ENVIRONMENT=%CD%\.cache\repair-verify"
if /I not "%~1"=="--verify" if exist "data\service.json" (
  echo Stop Agentic Stock before offline repair. See README.md.
  pause
  exit /b 1
)
echo Checking the local locked environment. No network access.
uv sync --frozen --offline --inexact --link-mode copy --no-python-downloads
if errorlevel 1 goto fail
"%UV_PROJECT_ENVIRONMENT%\Scripts\python.exe" -X utf8 -c "from stock import api, etf, dividend, research, reports; import openpyxl,xlrd,defusedxml,tzdata,flask,waitress,apscheduler; print('Agentic Stock dependencies OK.')"
if errorlevel 1 goto fail
if /I not "%~1"=="--verify" pause
exit /b 0
:fail
echo Local Python 3.11, uv, project cache and uv.lock are required. See README.md.
if /I not "%~1"=="--verify" pause
exit /b 1
