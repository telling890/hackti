@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting HACKTI ...
echo 启动即终端：输入 red 或 blue 开始对抗
py -3.10 main.py
if errorlevel 1 pause
