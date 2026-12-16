@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m career_agent ui
if errorlevel 1 pause
