@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Missing virtual environment. Follow the setup steps in README.md.
    exit /b 1
)
".venv\Scripts\python.exe" run_local.py
