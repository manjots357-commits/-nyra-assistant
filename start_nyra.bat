@echo off
title NYRA AI Assistant
cd /d "C:\Users\hp\cyber-laptop-agent"
echo ======================================================
echo  Starting NYRA AI Assistant...
echo  Dashboard: http://127.0.0.1:8756
echo ======================================================
call "C:\Users\hp\cyber-laptop-agent\.venv\Scripts\activate.bat"
start "" "http://127.0.0.1:8756"
python main.py
pause
