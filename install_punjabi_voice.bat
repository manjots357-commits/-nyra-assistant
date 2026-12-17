@echo off
title Cyber offline Punjabi voice install
cd /d "C:\Users\hp\cyber-laptop-agent"
set LOG=punjabi_voice_install_log.txt
echo Installing Cyber offline Punjabi voice (about 1-2 GB). Please wait, this can take 10+ minutes...
echo [START] %date% %time% > "%LOG%"
echo [STEP] torch (CPU) >> "%LOG%"
".venv\Scripts\python.exe" -m pip install torch --index-url https://download.pytorch.org/whl/cpu >> "%LOG%" 2>&1
if errorlevel 1 goto fail
echo [STEP] transformers >> "%LOG%"
".venv\Scripts\python.exe" -m pip install "transformers>=4.40" >> "%LOG%" 2>&1
if errorlevel 1 goto fail
echo Making Punjabi samples...
echo [STEP] sample >> "%LOG%"
".venv\Scripts\python.exe" punjabi_voice_test.py >> "%LOG%" 2>&1
if errorlevel 1 goto fail
echo Running tests...
echo [STEP] tests >> "%LOG%"
".venv\Scripts\python.exe" -m pytest -q tests/test_mms_punjabi_tts.py tests/test_gemini_tts.py tests/test_punjabi_stt_and_latency_fix.py tests/test_phase2.py tests/test_phase3.py >> "%LOG%" 2>&1
echo [END] %date% %time% >> "%LOG%"
echo.
echo DONE. Listen: voice_samples_gemini\mms_punjabi_sample_1.wav
start "" "voice_samples_gemini"
pause
exit /b 0
:fail
echo [FAIL] %date% %time% >> "%LOG%"
echo.
echo Something FAILED - tell Claude, it will read %LOG%
pause
exit /b 1
