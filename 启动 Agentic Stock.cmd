@echo off
setlocal
cd /d "%~dp0"
call "%~dp0stock.cmd" serve %*
if errorlevel 1 pause
