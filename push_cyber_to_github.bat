@echo off
title Cyber - Private GitHub backup
cd /d "C:\Users\hp\cyber-laptop-agent"
if not exist "Claude outputs" mkdir "Claude outputs"
set "OUT=Claude outputs"

echo.
echo ==== Cyber ^> GitHub (private) ====
echo.

where git >nul 2>&1
if errorlevel 1 (
  echo [STOP] Git is not installed on this laptop.
  echo        Install from https://git-scm.com/download/win and run this file again.
  echo GIT_MISSING> "%OUT%\cyber_push_result.txt"
  pause
  exit /b 1
)

if not exist ".git" git init -q
git config user.name >nul 2>&1 || git config user.name "manjots357-commits"
git config user.email >nul 2>&1 || git config user.email "manjots357@gmail.com"

echo [1/4] Collecting code files (secrets are skipped by .gitignore)...
git add -A
git diff --cached --name-only > "%OUT%\cyber_push_files.txt"

echo [2/4] Safety check for secret files...
set "BLOCK="
findstr /i /x /c:".env" /c:"mcp_config.json" /c:".agents/mcp_config.json" "%OUT%\cyber_push_files.txt" > "%OUT%\cyber_push_blocked.txt" && set "BLOCK=1"
findstr /i /b /c:".env.bak" /c:"env_" /c:"sk-" /c:"data/" /c:"logs/" /c:"Claude outputs/" "%OUT%\cyber_push_files.txt" >> "%OUT%\cyber_push_blocked.txt" && set "BLOCK=1"
findstr /i /c:"_token.json" /c:"client_secret" "%OUT%\cyber_push_files.txt" >> "%OUT%\cyber_push_blocked.txt" && set "BLOCK=1"
if defined BLOCK (
  echo [STOP] Secret-looking files were about to be uploaded. NOTHING was pushed.
  type "%OUT%\cyber_push_blocked.txt"
  git reset -q
  echo BLOCKED> "%OUT%\cyber_push_result.txt"
  pause
  exit /b 1
)
echo       OK - no secret files in the list.

echo [3/4] Saving a snapshot (commit)...
git commit -q -m "Cyber: private backup of existing code" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_01S3gzzmuaveRd5bmpyJoGAd" >nul 2>&1
git branch -M main
git remote remove origin >nul 2>&1
git remote add origin https://github.com/manjots357-commits/-nyra-assistant.git

echo [4/4] Uploading to GitHub...
echo       If a GitHub sign-in window opens, sign in and click Authorize.
git push -u origin main
if errorlevel 1 (
  echo.
  echo [FAILED] Upload did not finish. Take a screenshot of this window.
  echo PUSH_FAILED> "%OUT%\cyber_push_result.txt"
) else (
  echo.
  echo [DONE] Cyber code is now in your PRIVATE GitHub repo.
  git ls-remote --heads origin > "%OUT%\cyber_push_result.txt" 2>&1
)
echo.
pause
