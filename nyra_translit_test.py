# -*- coding: utf-8 -*-
"""
A/B sample test: same NYRA line spoken two ways.
  A = Roman text  + en-IN-NeerjaNeural   (current behaviour)
  B = Devanagari  + hi-IN-SwaraNeural    (proposed: transliterate before speaking)

Read-only helper. Changes no NYRA config, code or persona.
Console output stays ASCII on purpose (Windows console cannot print Devanagari).
"""
import asyncio
import os
import edge_tts

VOICE_A = "en-IN-NeerjaNeural"
VOICE_B = "hi-IN-SwaraNeural"
OUT_DIR = "voice_samples2"

# Real NYRA lines taken from her own persona examples.
PAIRS = [
    (
        "1",
        "Bas vadhiya. Tu dass, ki chal reha?",
        "बस वधिया। तू दस्स, की चल रेहा?",
    ),
    (
        "2",
        "Uh saal vand hoyi si. Punjab do paase vandeya gya, te ujaadaa sabto vadh saade hi lokaan te peya.",
        "उह साल वंड होई सी। पंजाब दो पासे वंडेया ग्या, ते उजाड़ा सबतो वध साडे ही लोकां ते पेया।",
    ),
    (
        "3",
        "Haanji yaad aa, kal jehri gal kiti si. Dass, agge ki socheya?",
        "हांजी याद आ, कल जेहड़ी गल कीती सी। दस्स, अग्गे की सोचेया?",
    ),
]


async def synth(text, voice, path):
    communicate = edge_tts.Communicate(text, voice)
    with open(path, "wb") as fh:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                fh.write(chunk["data"])
    print("[OK] " + path)


async def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for tag, roman, deva in PAIRS:
        try:
            await synth(roman, VOICE_A, os.path.join(OUT_DIR, tag + "A_roman_neerja.mp3"))
            await synth(deva, VOICE_B, os.path.join(OUT_DIR, tag + "B_devanagari_swara.mp3"))
        except Exception as exc:
            print("[FAIL] pair " + tag + ": " + str(exc))
    print("[DONE] listen to A vs B in the voice_samples2 folder")


if __name__ == "__main__":
    asyncio.run(main())
