"""
Compare candidate Edge-TTS voices for NYRA (read-only helper).
Writes one mp3 per candidate voice into voice_samples\ using the SAME
romanized Punjabi/Hinglish text NYRA actually replies with today.
Touches no NYRA config or code.
"""
import asyncio
import os
import edge_tts

TEXT = ("Sat sri akal ji, main NYRA haan. Dasso ki haal aa? "
        "Tuhada kamm main hun shuru kar dinni haan.")

CANDIDATES = [
    ("1_hindi_swara.mp3", "hi-IN-SwaraNeural"),
    ("2_indian_english_neerja.mp3", "en-IN-NeerjaNeural"),
    ("3_indian_english_neerja_expressive.mp3", "en-IN-NeerjaExpressiveNeural"),
    ("4_urdu_gul.mp3", "ur-IN-GulNeural"),
    ("5_gujarati_dhwani.mp3", "gu-IN-DhwaniNeural"),
]

OUT_DIR = "voice_samples"


async def synth(text: str, voice: str, path: str) -> None:
    communicate = edge_tts.Communicate(text, voice)
    with open(path, "wb") as fh:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                fh.write(chunk["data"])
    print(f"[OK] {voice:36s} -> {path}")


async def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    for filename, voice in CANDIDATES:
        path = os.path.join(OUT_DIR, filename)
        try:
            await synth(TEXT, voice, path)
        except Exception as exc:
            print(f"[FAIL] {voice}: {exc}")
    print("[DONE] samples are in the voice_samples folder")


if __name__ == "__main__":
    asyncio.run(main())
