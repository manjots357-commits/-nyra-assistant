@echo off
title NYRA voice test (edge-tts)
cd /d "C:\Users\hp\cyber-laptop-agent"
echo Running edge-tts voice test...
".venv\Scripts\python.exe" nyra_voice_test.py > nyra_voice_test_log.txt 2>&1
type nyra_voice_test_log.txt
echo.
echo Playing romanized sample...
start "" "test_voice_roman.mp3"
timeout /t 8 >nul
echo Playing native-script sample...
start "" "test_voice_deva.mp3"
echo.
echo Done. Log: nyra_voice_test_log.txt
timeout /t 20
