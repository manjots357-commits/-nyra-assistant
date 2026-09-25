@echo off
title NYRA Punjabi fix tests
cd /d "C:\Users\hp\cyber-laptop-agent"
".venv\Scripts\python.exe" -m pytest -q tests/test_punjabi_stt_and_latency_fix.py tests/test_phase2.py tests/test_phase3.py tests/test_wake_ambiguous_auto_exit.py tests/test_wake_greeting_bugfix.py tests/test_continuous_speech_capture.py tests/test_persona_and_dynamic_recording.py tests/test_nyra_phase2_brain.py > pytest_punjabi_fix.txt 2>&1
type pytest_punjabi_fix.txt | more
pause
