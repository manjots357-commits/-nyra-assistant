# ============================================================
# CYBER AI - Windows setup script (Phase 1)
# Run from the project root in PowerShell:
#     .\scripts\setup.ps1
# ============================================================

$ErrorActionPreference = "Stop"

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host " CYBER AI - Environment Setup (Phase 1)" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan

# 1. Check Python
try {
    $pyVersion = python --version 2>&1
    Write-Host "[OK] Python found: $pyVersion" -ForegroundColor Green
} catch {
    Write-Host "[MISSING] Python not found. Install from https://www.python.org/downloads/ (check 'Add to PATH')." -ForegroundColor Red
    exit 1
}

# 2. Create virtual environment
if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment (.venv)..." -ForegroundColor Yellow
    python -m venv .venv
} else {
    Write-Host "[OK] Virtual environment already exists." -ForegroundColor Green
}

# 3. Activate and install dependencies
Write-Host "Installing dependencies..." -ForegroundColor Yellow
& ".\.venv\Scripts\pip.exe" install --upgrade pip | Out-Null
& ".\.venv\Scripts\pip.exe" install -r requirements.txt

# 4. Create .env if missing
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[OK] Created .env from .env.example - edit it before Phase 2 (API keys)." -ForegroundColor Yellow
} else {
    Write-Host "[OK] .env already exists - leaving it untouched." -ForegroundColor Green
}

# 5. Ensure data/logs folders exist
New-Item -ItemType Directory -Force -Path "data" | Out-Null
New-Item -ItemType Directory -Force -Path "logs" | Out-Null

# 6. Verify the install is actually healthy (Phase 13) -- runs the same
#    preflight checks main.py itself runs before starting the server,
#    without starting it, so a broken/incomplete install is caught here
#    instead of the first time you run `python main.py` for real.
Write-Host "Verifying install..." -ForegroundColor Yellow
& ".\.venv\Scripts\python.exe" main.py --check
$checkExitCode = $LASTEXITCODE

Write-Host "==============================================" -ForegroundColor Cyan
if ($checkExitCode -eq 0) {
    Write-Host " Setup complete." -ForegroundColor Green
} else {
    Write-Host " Setup finished, but the install check above reported a" -ForegroundColor Red
    Write-Host " CRITICAL failure -- see [FAIL] lines above before continuing." -ForegroundColor Red
}
Write-Host " Next steps:" -ForegroundColor Cyan
Write-Host "   1. .\.venv\Scripts\Activate.ps1"
Write-Host "   2. python -m pytest -q          (run the test suite)"
Write-Host "   3. python main.py               (start the dashboard)"
Write-Host "   4. open http://127.0.0.1:8756 and paste the printed token"
Write-Host "==============================================" -ForegroundColor Cyan
