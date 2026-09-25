# -*- coding: utf-8 -*-
"""
Read-only check: can NYRA's ElevenLabs key use voice 'Viraj' via the API?
- reads ELEVENLABS_API_KEY from .env (never printed)
- tries a few models, reports HTTP status per model, saves mp3 on success
Changes no NYRA code or config. Console/log output is ASCII only.
"""
import json, os, urllib.request, urllib.error

VOICE_ID = "tSVwqkJGEKjLklhiN0Nx"
OUT_DIR = "voice_samples3"
MODELS = ["eleven_v3", "eleven_multilingual_v2", "eleven_flash_v2_5"]
TEXTS = {
    "roman": "Sat sri akal ji, main NYRA haan. Dasso ki haal aa?",
    "gurmukhi": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ, ਮੈਂ NYRA ਹਾਂ। ਦੱਸੋ ਕੀ ਹਾਲ ਆ?",
}

def read_key():
    for line in open(".env", encoding="utf-8"):
        line = line.strip()
        if line.startswith("ELEVENLABS_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""

def call(method, url, key, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("xi-api-key", key)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return -1, str(e).encode("utf-8", "replace")

def short_err(raw):
    try:
        d = json.loads(raw.decode("utf-8", "replace")).get("detail", {})
        if isinstance(d, dict):
            return "%s / %s" % (d.get("code") or d.get("status"), d.get("message", "")[:160])
        return str(d)[:160]
    except Exception:
        return raw[:160].decode("ascii", "replace")

def main():
    key = read_key()
    if not key:
        print("[FAIL] ELEVENLABS_API_KEY is empty in .env"); return
    print("[INFO] API key found in .env (not shown)")

    st, raw = call("GET", "https://api.elevenlabs.io/v1/user/subscription", key)
    if st == 200:
        s = json.loads(raw)
        print("[INFO] plan tier=%s  characters used=%s / %s" % (s.get("tier"), s.get("character_count"), s.get("character_limit")))
    else:
        print("[INFO] plan lookup not permitted for this key (HTTP %s) - skipping" % st)

    st, raw = call("GET", "https://api.elevenlabs.io/v1/voices/" + VOICE_ID, key)
    if st == 200:
        v = json.loads(raw)
        labels = v.get("labels") or {}
        print("[INFO] voice name=%s category=%s gender=%s accent=%s" % (
            v.get("name"), v.get("category"), labels.get("gender"), labels.get("accent")))
    else:
        print("[INFO] voice lookup HTTP %s: %s" % (st, short_err(raw)))

    os.makedirs(OUT_DIR, exist_ok=True)
    for model in MODELS:
        for tag, text in TEXTS.items():
            url = "https://api.elevenlabs.io/v1/text-to-speech/%s?output_format=mp3_44100_128" % VOICE_ID
            st, raw = call("POST", url, key, {"text": text, "model_id": model})
            if st == 200 and raw[:3] in (b"ID3", b"\xff\xfb", b"\xff\xf3") or (st == 200 and len(raw) > 1000):
                path = os.path.join(OUT_DIR, "viraj_%s_%s.mp3" % (model, tag))
                open(path, "wb").write(raw)
                print("[OK]   %-24s %-8s -> %s" % (model, tag, path))
            else:
                print("[FAIL] %-24s %-8s HTTP %s: %s" % (model, tag, st, short_err(raw)))
            if st == 402:
                break  # same block applies to every text for this model
    print("[DONE]")

if __name__ == "__main__":
    main()
