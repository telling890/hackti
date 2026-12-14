@echo off
chcp 65001 >nul
cd /d "%~dp0web"
echo Starting HACKTI web on http://127.0.0.1:8123/
start "" /b py -3.10 -m http.server 8123
timeout /t 2 >nul
start "" http://127.0.0.1:8123/
echo Close this window to stop the server.
pause
