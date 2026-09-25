@echo off
title NYRA voice comparison (edge-tts)
cd /d "C:\Users\hp\cyber-laptop-agent"
echo Generating voice samples...
".venv\Scripts\python.exe" nyra_voice_compare.py > nyra_voice_compare_log.txt 2>&1
type nyra_voice_compare_log.txt
echo.
start "" "voice_samples"
timeout /t 15
