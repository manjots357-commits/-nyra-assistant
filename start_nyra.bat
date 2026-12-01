@echo off
setlocal enabledelayedexpansion
title NYRA AI Assistant
REM Run from this script's folder so the repo works wherever it is cloned.
cd /d "%~dp0"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"

set "NYRA_URL=http://127.0.0.1:8756"
set /a CRASHES=0
set /a MAX_CRASHES=10

echo ======================================================
echo  Starting NYRA AI Assistant (supervised / auto-restart)
echo  Dashboard: %NYRA_URL%
echo ======================================================

:loop
python main.py
set "EXITCODE=!ERRORLEVEL!"

REM Exit 0 = clean shutdown (Ctrl-C / normal stop) -- do not restart.
if "!EXITCODE!"=="0" (
  echo.
  echo NYRA shut down normally.
  goto :end
)

REM Exit 1 = startup/config failure -- restarting will not help; stop and show it.
if "!EXITCODE!"=="1" (
  echo.
  echo NYRA could not start ^(exit 1 - see the startup checks above^).
  echo Fix the reported problem, then run this again.
  goto :end
)

REM Any other code = the server was running and crashed mid-run
REM (e.g. a native audio/PortAudio abort, exit code 4) -- auto-restart.
set /a CRASHES+=1
if !CRASHES! geq !MAX_CRASHES! (
  echo.
  echo NYRA crashed !MAX_CRASHES! times ^(last exit code !EXITCODE!^) - stopping so it does not loop.
  echo See logs\cyber-ai.log for details.
  goto :end
)

echo.
echo [supervisor] NYRA exited unexpectedly ^(code !EXITCODE!^) - restarting in 2s ^(!CRASHES!/!MAX_CRASHES!^)...
REM Do not re-open the browser on restart; the open dashboard/avatar tab reconnects itself.
set "NYRA_NO_BROWSER=1"
timeout /t 2 /nobreak >nul
goto :loop

:end
echo.
pause
endlocal
