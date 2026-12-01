@echo off
title NYRA Punjabi voice samples
cd /d "C:\Users\hp\cyber-laptop-agent"
".venv\Scripts\python.exe" nyra_voice_samples_gemini.py
echo.
echo Folder: voice_samples_gemini
start "" "voice_samples_gemini"
pause
