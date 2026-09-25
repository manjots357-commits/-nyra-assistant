"""
Standalone Edge-TTS voice check for NYRA (read-only helper).
Does NOT touch any NYRA config or code -- it only:
  1. writes two sample mp3 files using hi-IN-SwaraNeural
  2. writes the list of available Indian-locale voices to voices_indian.txt
"""
import asyncio
import edge_tts

VOICE = "hi-IN-SwaraNeural"

SAMPLES = [
    # Romanized text -- this is what NYRA actually replies with today
    ("test_voice_roman.mp3", "NYRA hazir hai ji, dasso ki haal aa. Main tuhadi seva vich hazir haan."),
    # Native-script text -- for comparison
    ("test_voice_deva.mp3", "नायरा हाज़िर है जी, दसो की हाल आ। मैं तुहाडी सेवा विच हाज़िर हां।"),
]


async def synth(text: str, path: str) -> None:
    communicate = edge_tts.Communicate(text, VOICE)
    with open(path, "wb") as fh:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                fh.write(chunk["data"])
    print(f"[OK] wrote {path}")


async def dump_voices() -> None:
    voices = []
    try:
        voices = await edge_tts.list_voices()
    except Exception as exc:  # older/newer API shapes
        print(f"[WARN] list_voices() failed ({exc}); trying VoicesManager")
        try:
            mgr = await edge_tts.VoicesManager.create()
            voices = mgr.voices
        except Exception as exc2:
            print(f"[FAIL] could not list voices: {exc2}")
            return

    wanted = ("hi-IN", "pa-IN", "en-IN", "ur-IN", "gu-IN")
    with open("voices_indian.txt", "w", encoding="utf-8") as fh:
        for v in voices:
            short = v.get("ShortName", "")
            if short.startswith(wanted):
                fh.write(f"{short}\t{v.get('Gender', '')}\t{v.get('FriendlyName', '')}\n")
    print("[OK] wrote voices_indian.txt")


async def main() -> None:
    for path, text in SAMPLES:
        try:
            await synth(text, path)
        except Exception as exc:
            print(f"[FAIL] {path}: {exc}")
    await dump_voices()
    print("[DONE]")


if __name__ == "__main__":
    asyncio.run(main())
