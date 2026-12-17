@echo off
title Cyber voice lock - save my voice
cd /d "C:\Users\hp\cyber-laptop-agent"
".venv\Scripts\python.exe" enroll_my_voice.py
echo.
echo If something FAILED, tell Claude - it will read voice_enroll_log.txt
pause
