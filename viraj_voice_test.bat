@echo off
title Viraj voice API test
cd /d "C:\Users\hp\cyber-laptop-agent"
".venv\Scripts\python.exe" viraj_voice_test.py > viraj_voice_test_log.txt 2>&1
type viraj_voice_test_log.txt
if exist voice_samples3 start "" "voice_samples3"
timeout /t 20
