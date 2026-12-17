@echo off
title Cyber pytest suite
cd /d "C:\Users\hp\cyber-laptop-agent"
echo Running full pytest suite, please wait...
".venv\Scripts\python.exe" -m pytest -q > pytest_run.txt 2>&1
echo.
echo ---- last lines ----
powershell -NoProfile -Command "Get-Content pytest_run.txt -Tail 25"
echo.
echo Full output: pytest_run.txt
timeout /t 30
