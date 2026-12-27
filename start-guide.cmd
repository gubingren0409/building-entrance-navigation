@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run Python 3.12 setup_guide.py first. See README.md.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -B guide.py %*
if errorlevel 1 (
    pause
    exit /b 1
)
