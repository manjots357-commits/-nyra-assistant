@echo off
title Cyber voice tests
cd /d "C:\Users\hp\cyber-laptop-agent"
".venv\Scripts\python.exe" -m pytest -q tests/test_phase3.py tests/test_phase14.py tests/test_stt_confidence_filter.py tests/test_stt_language_hallucination_fix.py tests/test_wake_alias_fix.py tests/test_wake_scenarios_abcd.py tests/test_wake_variant_fix.py tests/test_phase2.py > pytest_voice.txt 2>&1
timeout /t 5
