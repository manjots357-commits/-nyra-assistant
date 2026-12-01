# -*- coding: utf-8 -*-
"""
Punjabi voice samples for NYRA -- listen and pick.

Makes the SAME NYRA line in:
  00_current_nyra_voice.*   -> the voice NYRA uses today (for comparison)
  <model>_<voice>_gurmukhi.wav / _roman.wav -> Google Gemini TTS, which
                               supports Punjabi, using your existing
                               GEMINI_API_KEY (read by NYRA's own settings,
                               never printed).

Read-only helper: changes no NYRA code or .env. Output goes to
voice_samples_gemini\  and a short ASCII log nyra_voice_samples_log.txt.
"""
import base64
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import wave

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "voice_samples_gemini")
LOG = os.path.join(ROOT, "nyra_voice_samples_log.txt")

TEXT_GURMUKHI = ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ! ਮੈਂ ਨਾਇਰਾ ਹਾਂ। ਦੱਸੋ ਕੀ ਹਾਲ ਆ? "
                 "ਉਹ ਸਾਲ ਵੰਡ ਹੋਈ ਸੀ, ਪੰਜਾਬ ਦੋ ਪਾਸੇ ਵੰਡਿਆ ਗਿਆ।")
TEXT_ROMAN = ("Sat Sri Akal ji! Main NYRA haan. Dasso ki haal aa? "
              "Uh saal vand hoyi si, Punjab do paase vandeya gya.")
STYLE = ("Speak this in natural, warm Punjabi with a Majha (Amritsar) accent, "
         "like a close friend chatting, not like a news reader: ")

MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts",
          "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"]
VOICES = ["Kore", "Aoede", "Leda", "Despina"]

lines = []


def log(msg):
    msg = msg.encode("ascii", "replace").decode("ascii")
    print(msg)
    lines.append(msg)


def pcm_to_wav(pcm, rate):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def tts(key, model, voice, text):
    url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model
    body = {
        "contents": [{"parts": [{"text": STYLE + text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("x-goog-api-key", key)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read()[:200].decode("utf-8", "replace")
        return None, time.perf_counter() - t0, "HTTP %s %s" % (e.code, detail.replace("\n", " "))
    except Exception as e:
        return None, time.perf_counter() - t0, "ERROR %s" % type(e).__name__
    secs = time.perf_counter() - t0
    try:
        part = data["candidates"][0]["content"]["parts"][0]["inlineData"]
    except Exception:
        return None, secs, "no audio in response"
    raw = base64.b64decode(part.get("data", ""))
    mime = (part.get("mimeType") or "").lower()
    if "wav" in mime or raw[:4] == b"RIFF":
        return raw, secs, "ok"
    m = re.search(r"rate=(\d+)", mime)
    return pcm_to_wav(raw, int(m.group(1)) if m else 24000), secs, "ok"


def main():
    os.makedirs(OUT, exist_ok=True)
    from app.core.config import settings

    # 1) Today's NYRA voice, for comparison (provider/voice names only).
    try:
        from app.voice.tts import get_tts_provider
        prov = get_tts_provider()
        chain = []
        p = prov
        while p is not None:
            chain.append(type(p).__name__)
            p = getattr(p, "primary", None)
        log("[INFO] NYRA TTS today: TTS_PROVIDER=%s chain=%s voice_language=%s nyra_voice=%s"
            % (settings.tts_provider, ">".join(chain), settings.voice_language,
               getattr(settings, "nyra_voice_name", "")))
        target = os.path.join(OUT, "00_current_nyra_voice.mp3")
        prov.synthesize_to_file(TEXT_ROMAN, target)
        log("[OK] 00_current_nyra_voice.mp3")
    except Exception as e:
        log("[WARN] could not make the current-voice sample: %s" % type(e).__name__)

    key = (settings.gemini_api_key or "").strip()
    if not key:
        log("[STOP] GEMINI_API_KEY is empty in .env")
        return

    # 2) Find a Gemini TTS model this key can use.
    model_ok = None
    for model in MODELS:
        audio, secs, status = tts(key, model, VOICES[0], TEXT_GURMUKHI)
        log("[TRY] %-30s %s (%.1fs)" % (model, status[:120], secs))
        if audio:
            model_ok = model
            with open(os.path.join(OUT, "%s_%s_gurmukhi.wav" % (model, VOICES[0])), "wb") as f:
                f.write(audio)
            break
    if not model_ok:
        log("[STOP] No Gemini TTS model worked with this key.")
        return

    # 3) All voices x both scripts on the working model.
    for voice in VOICES:
        for tag, text in (("gurmukhi", TEXT_GURMUKHI), ("roman", TEXT_ROMAN)):
            name = "%s_%s_%s.wav" % (model_ok, voice, tag)
            if os.path.exists(os.path.join(OUT, name)):
                continue
            audio, secs, status = tts(key, model_ok, voice, text)
            if audio:
                with open(os.path.join(OUT, name), "wb") as f:
                    f.write(audio)
                log("[OK] %s (%.1fs)" % (name, secs))
            else:
                log("[FAIL] %s %s" % (name, status[:120]))
    log("[DONE] Open the voice_samples_gemini folder and listen.")


if __name__ == "__main__":
    try:
        main()
    finally:
        with open(LOG, "w", encoding="ascii", errors="replace") as f:
            f.write("\n".join(lines) + "\n")
