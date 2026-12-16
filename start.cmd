@echo off
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -B restore.py && "%PY%" -B -X utf8 demo/start.py
if errorlevel 1 pause

