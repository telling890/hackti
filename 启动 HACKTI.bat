@echo off
cd /d "%~dp0"
pyw -3.10 -c "import sys" >nul 2>nul
if errorlevel 1 (
  py -3.10 main.py
) else (
  start "" pyw -3.10 main.py
)
