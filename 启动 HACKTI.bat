@echo off
cd /d "%~dp0"
echo Starting HACKTI ...
echo In the game terminal: type red or blue, then Enter.
py -3.10 main.py
if errorlevel 1 pause
