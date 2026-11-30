@echo off
setlocal
cd /d "%~dp0"
set "APP_PORT=1772"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py web --port %APP_PORT% --open
) else (
    uv run --locked python main.py web --port %APP_PORT% --open
)
if errorlevel 1 pause
