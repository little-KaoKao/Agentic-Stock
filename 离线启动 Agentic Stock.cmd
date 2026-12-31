@echo off
setlocal
cd /d "%~dp0"
call "%~dp0stock.cmd" serve --offline %*
if errorlevel 1 pause
