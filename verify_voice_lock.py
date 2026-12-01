import os
import sys
import time
from pathlib import Path

# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

print("==================================================")
print(" NYRA VOICE VERIFICATION & LOCK AUDIT")
print("==================================================")

from app.core.config import settings
from app.voice.tts import (
    EdgeTTS,
    _resolve_selected_voice_summary_uncached,
    is_fallback_active,
    gurmukhi_to_deva,
)
from app.ai.brain import BrainRouter

# 1. Verify Configuration & Voice Summary
summary = _resolve_selected_voice_summary_uncached()
print(f"[1] Voice Summary Resolution:")
print(f"    - Provider:         {summary.get('provider')}")
print(f"    - Voice:            {summary.get('voice')}")
print(f"    - Language:         {summary.get('language')}")
print(f"    - Gender:           {summary.get('gender')}")
print(f"    - Fallback Active:  {summary.get('fallback_active')}")
print(f"    - Settings mic dev: {settings.voice_input_device}")

assert summary.get("provider") == "edge", f"Expected provider 'edge', got {summary.get('provider')}"
assert summary.get("voice") == "hi-IN-SwaraNeural", f"Expected 'hi-IN-SwaraNeural', got {summary.get('voice')}"
assert not summary.get("fallback_active"), "Fallback should NOT be active!"
print("    --> PASS: Step 1 Voice Summary is strictly locked.")

# 2. Test EdgeTTS Direct Synthesis with Punjabi (Gurmukhi + Roman)
tts = EdgeTTS()
test_utterances = [
    ("Gurmukhi Script", "ਹਾਂਜੀ, ਮੈਂ ਨਾਇਰਾ ਹਾਂ। ਤੁਹਾਡੀ ਪਰਸਨਲ ਏਆਈ। ਦੱਸੋ, ਅੱਜ ਕੀ ਕਰਨਾ ਹੈ?"),
    ("Roman Punjabi", "Haanji, main NYRA haan. Tuhadi personal AI assistant. Dasso, ki help kar sakdi haan?"),
    ("English", "All systems operational and ready. How can I assist you today?"),
]

print(f"\n[2] Testing EdgeTTS Synthesis ({tts.voice}):")
out_dir = Path("tmp_voice_test")
out_dir.mkdir(exist_ok=True)

for label, text in test_utterances:
    out_file = out_dir / f"test_{label.lower().replace(' ', '_')}.mp3"
    t0 = time.perf_counter()
    latency = tts.synthesize_to_file(text, str(out_file))
    elapsed = time.perf_counter() - t0
    size = out_file.stat().st_size
    print(f"    - [{label}] Latency: {latency:.2f}s (Total: {elapsed:.2f}s) | File size: {size:,} bytes")
    assert size > 5000, f"Audio file too small: {size} bytes"
    assert not is_fallback_active(), "Fallback should NOT be triggered during synthesis!"

print("    --> PASS: EdgeTTS synthesizes Gurmukhi, Roman Punjabi, and English cleanly.")

# 3. Test Brain Router -> Gemini Flash -> EdgeTTS Pipeline
print(f"\n[3] Testing Brain Router -> EdgeTTS Pipeline:")
router = BrainRouter()
prompt = "NYRA, ki haal aa? Ki tussi theek chal rahe ho?"
print(f"    - Prompt: {prompt}")
t0 = time.perf_counter()
result = router.generate(prompt=prompt)
llm_time = time.perf_counter() - t0
reply = result.message.strip()
provider_used = result.data.get("provider", "unknown")
print(f"    - LLM Provider: {provider_used} (in {llm_time:.2f}s)")
print(f"    - Reply: {reply}")

out_brain = out_dir / "test_brain_reply.mp3"
t0 = time.perf_counter()
tts_lat = tts.synthesize_to_file(reply, str(out_brain))
size = out_brain.stat().st_size
print(f"    - Spoken Audio synthesized in {tts_lat:.2f}s | File size: {size:,} bytes")
assert size > 5000, "Brain reply audio file too small"

print("\n==================================================")
print(" ALL CHECKS PASSED: NYRA Voice Architecture Verified!")
print("==================================================")
