import os
import sys
import time
from pathlib import Path
import numpy as np

# UTF-8 stdout
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from app.core.config import settings
from app.voice.stt import GeminiSTT
from app.voice.tts import EdgeTTS
from app.ai.brain import BrainRouter

print("==================================================")
print(" NYRA FULL ROUND-TRIP AUDIO -> STT -> BRAIN -> TTS TEST")
print("==================================================")

tts = EdgeTTS()
stt = GeminiSTT()
router = BrainRouter()

# 1. Create a clean audio file containing a spoken Punjabi question
test_audio_path = "tmp_voice_test/punjabi_question.mp3"
Path("tmp_voice_test").mkdir(exist_ok=True)
question_text = "NYRA, ki haal chal hai? Sab theek chal reha?"

print(f"\n[1] Generating clean spoken Punjabi audio question: \"{question_text}\"")
tts.synthesize_to_file(question_text, test_audio_path)
size = Path(test_audio_path).stat().st_size
print(f"    - Generated audio question: {size:,} bytes")

# Read audio bytes
with open(test_audio_path, "rb") as f:
    audio_bytes = f.read()

# 2. Transcribe using Gemini STT
print("\n[2] Feeding audio directly to Gemini STT...")
t0 = time.perf_counter()
transcription = stt.transcribe(audio_bytes)
stt_dur = time.perf_counter() - t0
print(f"    - Gemini STT completed in {stt_dur:.2f}s")
print(f"    - Recognized text: \"{transcription}\"")
assert len(transcription.strip()) > 0, "Gemini STT should return non-empty transcript"

# 3. Brain Generative Turn
print(f"\n[3] Routing transcript to NYRA Brain...")
t0 = time.perf_counter()
brain_res = router.generate(prompt=transcription)
brain_dur = time.perf_counter() - t0
reply = brain_res.message.strip()
provider = brain_res.data.get("provider", "unknown")
print(f"    - Brain LLM ({provider}) replied in {brain_dur:.2f}s:")
print(f"    - Reply: \"{reply}\"")
assert len(reply) > 0, "Brain reply should not be empty"

# 4. Spoken Synthesis via EdgeTTS (hi-IN-SwaraNeural)
print(f"\n[4] Synthesizing Brain reply via EdgeTTS ({tts.voice})...")
reply_audio_path = "tmp_voice_test/roundtrip_reply.mp3"
t0 = time.perf_counter()
tts_lat = tts.synthesize_to_file(reply, reply_audio_path)
reply_size = Path(reply_audio_path).stat().st_size
print(f"    - EdgeTTS latency: {tts_lat:.2f}s | Audio size: {reply_size:,} bytes")
assert reply_size > 5000, "Reply audio too small"

print("\n==================================================")
print(" ROUND-TRIP AUDIO -> STT -> BRAIN -> TTS SUCCEEDED!")
print(f" Total pipeline latency: {stt_dur + brain_dur + tts_lat:.2f}s")
print("==================================================")
