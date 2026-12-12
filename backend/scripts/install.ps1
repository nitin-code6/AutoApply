# One-time install: Python packages + Playwright's Chromium into .venv
$ErrorActionPreference = "Stop"
Set-Location (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent)  # repository root
$py = ".venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "== Creating .venv ==" -ForegroundColor Cyan
    py -3.11 -m venv .venv
}

Write-Host "== [1/3] Installing Python packages (about 1-3 min) ==" -ForegroundColor Cyan
& $py -m pip install --upgrade pip --disable-pip-version-check
& $py -m pip install -r backend/requirements.txt --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

$haveBrowser = (Test-Path "C:\Program Files\Google\Chrome\Application\chrome.exe") -or
               (Test-Path "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe") -or
               (Test-Path "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe")
if ($haveBrowser) {
    Write-Host "== [2/3] Chrome/Edge found - the bot uses it, no browser download needed ==" -ForegroundColor Cyan
} else {
    Write-Host "== [2/3] Downloading Chromium for Playwright (about 150 MB) ==" -ForegroundColor Cyan
    & $py -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { throw "playwright install failed" }
}

Write-Host "== [3/3] Checking ==" -ForegroundColor Cyan
& $py -c "import fastapi, uvicorn, playwright, google.genai, cryptography, pypdf, googleapiclient, google_auth_oauthlib, sqlalchemy, bcrypt, jwt; print('All packages OK')"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

Write-Host "INSTALL COMPLETE" -ForegroundColor Green
