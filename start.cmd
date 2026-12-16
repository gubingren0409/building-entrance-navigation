@echo off
cd /d "%~dp0"
python -B restore.py && python -B -X utf8 demo/start.py
if errorlevel 1 pause

