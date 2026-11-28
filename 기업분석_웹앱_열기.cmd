@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py web --port 0 --open
) else (
    uv run --locked python main.py web --port 0 --open
)
if errorlevel 1 pause
