@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting HACKTI ...
echo 进入游戏后：主菜单 →「进入红蓝靶场」，或「防御值班」→ 按 ~ 打开实战终端
py -3.10 main.py
if errorlevel 1 pause
