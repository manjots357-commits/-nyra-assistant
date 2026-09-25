# ============================================================
# CYBER AI - Phase 6 real-hardware verification (PowerShell wrapper)
# Run from the project root in PowerShell:
#     .\scripts\verify_phase6.ps1
#
# Does everything scripts\verify_phase6.py does (check/install
# playwright, install the Chromium browser, run the full pytest
# suite, then exercise the 8 Phase 6 browser commands for real) using
# the project's existing virtual environment if one exists.
# ============================================================

$ErrorActionPreference = "Stop"

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host " CYBER AI - Phase 6 Verification" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan

if (Test-Path ".\.venv\Scripts\python.exe") {
    $python = ".\.venv\Scripts\python.exe"
    Write-Host "[OK] Using project virtual environment (.venv)" -ForegroundColor Green
} else {
    $python = "python"
    Write-Host "[WARN] No .venv found - using system 'python' instead." -ForegroundColor Yellow
}

& $python "scripts\verify_phase6.py"
$exitCode = $LASTEXITCODE

Write-Host "==============================================" -ForegroundColor Cyan
if ($exitCode -eq 0) {
    Write-Host " Verification finished - see the summary above." -ForegroundColor Green
} else {
    Write-Host " Verification finished with at least one FAILED step - see the summary above." -ForegroundColor Yellow
}
Write-Host " A full transcript was also written to the logs folder." -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan

exit $exitCode
