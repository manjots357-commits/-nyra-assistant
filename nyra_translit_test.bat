@echo off
title NYRA transliteration A/B test
cd /d "C:\Users\hp\cyber-laptop-agent"
echo Generating A/B samples...
".venv\Scripts\python.exe" nyra_translit_test.py > nyra_translit_test_log.txt 2>&1
type nyra_translit_test_log.txt
start "" "voice_samples2"
timeout /t 15
