@echo off
cd /d "%~dp0"
echo HACKTI debug console
py -3.10 main.py
if errorlevel 1 pause
