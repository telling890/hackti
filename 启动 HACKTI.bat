@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting HACKTI ...
echo 启动即终端：contracts 看合同，select 02 开始任务
py -3.10 main.py
if errorlevel 1 pause
