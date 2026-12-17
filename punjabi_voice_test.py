# -*- coding: utf-8 -*-
"""
Makes a sample with Cyber's OFFLINE Punjabi voice (facebook/mms-tts-pan)
through the real app code (app.voice.tts.MmsPunjabiTTS). The text is
already Gurmukhi, so no internet/Gemini call is needed for the rewrite.
First run downloads the model (~150 MB) into the Hugging Face cache.
Log stays ASCII (Windows console cannot print Gurmukhi).
"""
import os
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
OUT_DIR = os.path.join(ROOT, "voice_samples_gemini")
TEXT_1 = "ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ! ਮੈਂ ਸਾਈਬਰ ਹਾਂ। ਦੱਸੋ ਕੀ ਹਾਲ ਆ?"
TEXT_2 = "ਅੱਜ ਪੱਚੀ ਸਤੰਬਰ ਆ। ਯੂਟਿਊਬ ਖੋਲ੍ਹ ਰਹੀ ਆਂ।"


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    from app.voice import tts

    t0 = time.perf_counter()
    tts._load_mms_bundle()
    print("[OK] model loaded in %.1fs" % (time.perf_counter() - t0))
    voice = tts.MmsPunjabiTTS()
    for name, text in (("mms_punjabi_sample_1.wav", TEXT_1), ("mms_punjabi_sample_2.wav", TEXT_2)):
        path = os.path.join(OUT_DIR, name)
        secs = voice.synthesize_to_file(text, path)
        print("[OK] %s  %.2fs  %d bytes" % (name, secs, os.path.getsize(path)))
    print("[DONE] listen in voice_samples_gemini")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("[FAIL] %s: %s" % (type(exc).__name__, str(exc).encode("ascii", "replace").decode()))
        traceback.print_exc()
        sys.exit(1)
