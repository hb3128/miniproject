@echo off
setlocal
cd /d "%~dp0"
set "APP_PORT=1767"
set "APP_URL=http://127.0.0.1:%APP_PORT%/"
powershell.exe -NoProfile -Command "try { $page = Invoke-WebRequest -UseBasicParsing -Uri $env:APP_URL -TimeoutSec 2 -ErrorAction Stop; if ($page.Content.Contains('company-query') -and $page.Content.Contains('href='+[char]34+'/sample'+[char]34)) { exit 0 } } catch {}; exit 1"
if not errorlevel 1 (
    start "" "%APP_URL%"
    exit /b
)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py web --port %APP_PORT% --open
) else (
    uv run --locked python main.py web --port %APP_PORT% --open
)
if errorlevel 1 pause
