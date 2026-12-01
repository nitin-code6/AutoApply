@echo off
rem Double-click to open AutoApply. The first run installs everything.
rem The server runs in a minimised window; close that window to stop the app.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating Python environment...
    py -3.11 -m venv .venv || python -m venv .venv
)
".venv\Scripts\python.exe" -c "import fastapi, playwright, google.genai, sqlalchemy, jwt, bcrypt" 2>nul || (
    echo Installing packages, please wait...
    powershell -NoProfile -ExecutionPolicy Bypass -File backend\scripts\install.ps1 || (pause & exit /b 1)
)
if not exist .env copy .env.example .env >nul
start "AutoApply (close to stop)" /min /d "%~dp0backend" "%~dp0.venv\Scripts\python.exe" app.py
