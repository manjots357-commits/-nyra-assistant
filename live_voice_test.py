import os
import sys
import time
import winsound
from pathlib import Path

# UTF-8 stdout
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from app.core.config import settings
from app.voice.microphone import record_audio, list_input_devices, NoSpeechDetectedError
from app.voice.stt import GeminiSTT
from app.voice.tts import EdgeTTS
from app.ai.brain import BrainRouter

print("==================================================")
print(" NYRA END-TO-END LIVE VOICE TURN TEST")
print("==================================================")

devices = list_input_devices()
print(f"Detected {len(devices)} input audio device(s):")
for d in devices:
    marker = " [CONFIGURED]" if str(d.get("index")) == str(settings.voice_input_device) else ""
    print(f"  [{d.get('index')}] {d.get('name')}{marker}")

dev_idx = int(settings.voice_input_device) if settings.voice_input_device and str(settings.voice_input_device).isdigit() else 1
print(f"\nTarget Input Device: Index {dev_idx}")

# Step 1: Audible Beep cue
print("\n[STEP 1] Sounding 500ms Beep cue (1000Hz)...")
try:
    winsound.Beep(1000, 500)
    print("         >> BEEP PLAYED: Microphone listening now! <<")
except Exception as e:
    print(f"         Beep warning: {e}")

# Step 2: Record 6s
print(f"\n[STEP 2] Recording 6 seconds from Device {dev_idx}...")
try:
    audio_data = record_audio(duration_seconds=6.0, device_index=dev_idx, dynamic=False)
    print(f"         Captured {len(audio_data):,} audio samples at 16kHz.")
except NoSpeechDetectedError:
    audio_data = None
    print("         Notice: Hardware mic returned silence (NoSpeechDetectedError).")
except Exception as e:
    audio_data = None
    print(f"         Recording exception: {e}")

# Step 3: Transcribe via GeminiSTT
user_text = ""
if audio_data is not None:
    print("\n[STEP 3] Transcribing captured audio with Gemini STT...")
    stt = GeminiSTT()
    t0 = time.perf_counter()
    try:
        user_text = stt.transcribe(audio_data)
        stt_dur = time.perf_counter() - t0
        print(f"         STT Completed in {stt_dur:.2f}s.")
        print(f"         User Spoke: {repr(user_text)}")
    except Exception as e:
        print(f"         STT Exception: {e}")
else:
    print("\n[STEP 3] Skipped transcription: clip was silent.")

# Step 4: Handle response
tts = EdgeTTS()
router = BrainRouter()

if user_text and user_text.strip():
    print(f"\n[STEP 4] Sending input to NYRA Brain: {user_text}")
    t0 = time.perf_counter()
    brain_res = router.generate(prompt=user_text)
    brain_dur = time.perf_counter() - t0
    reply = brain_res.message.strip()
    provider = brain_res.data.get("provider", "unknown")
    print(f"         Brain LLM ({provider}) replied in {brain_dur:.2f}s:")
    print(f"         >> \"{reply}\"")
    
    print("\n[STEP 5] Speaking response via EdgeTTS (hi-IN-SwaraNeural)...")
    t0 = time.perf_counter()
    tts.speak(reply)
    tts_dur = time.perf_counter() - t0
    print(f"         Speech playback completed in {tts_dur:.2f}s.")
else:
    print("\n[STEP 4 & 5] Silence detected on mic.")
    print("             Testing graceful fallback response & playback:")
    greeting = "Main bilkul ready haan. Dasso, tussi ki keh rahe si?"
    print(f"             Fallback spoken: \"{greeting}\"")
    t0 = time.perf_counter()
    tts.speak(greeting)
    print(f"             Playback completed in {time.perf_counter() - t0:.2f}s.")

print("\n==================================================")
print(" LIVE VOICE CONVERSATION TURN TEST COMPLETED!")
print("==================================================")
