"""
Standalone manual test for the Phase 2 voice pipeline — no dashboard, no
browser mic permissions, just your laptop's real microphone and speakers.

Run:
    python -m app.voice.cli_test

If VOICE_INPUT_DEVICE is set in .env, that microphone is used
automatically. Otherwise you'll be shown a numbered list of input
devices and asked to enter one (e.g. 21) — typing anything other than
one of the listed numbers re-prompts instead of being misinterpreted.

To see exactly which local (pyttsx3/SAPI) voices are installed and which
one CYBER AI will auto-select as the female voice, run instead:
    python -m app.voice.cli_test --list-voices
"""
from __future__ import annotations

import sys

from app.core.config import settings
from app.core.database import init_db
from app.voice.errors import TextToSpeechError
from app.voice.microphone import list_input_devices, resolve_device_index
from app.voice.pipeline import run_voice_test
from app.voice.tts import _select_local_voice, list_local_voices


def list_voices() -> int:
    print("=" * 60)
    print(" CYBER AI — Detected local TTS voices (pyttsx3 / Windows SAPI)")
    print("=" * 60)
    try:
        voices = list_local_voices()
    except TextToSpeechError as exc:
        print(f"[FAILED] {exc}")
        return 1

    if not voices:
        print("No voices were detected at all — check that Windows SAPI/pyttsx3")
        print("is installed correctly.")
        return 1

    for v in voices:
        lang_flag = "yes" if v["matches_preferred_language"] else "no"
        print(
            f"  - {v['name']!r}\n"
            f"      id={v['id']}\n"
            f"      gender={v['gender']}   "
            f"matches VOICE_LANGUAGE={settings.voice_language!r}: {lang_flag}   "
            f"english: {'yes' if v['is_english'] else 'no'}"
        )

    chosen = _select_local_voice(voices, settings.voice_gender, settings.voice_language)
    print()
    print(f"VOICE_GENDER={settings.voice_gender!r}  VOICE_LANGUAGE={settings.voice_language!r}")
    if chosen is not None:
        print(f"[OK] CYBER AI will speak using: {chosen['name']!r} (gender={chosen['gender']})")
    elif (settings.voice_gender or "").lower() == "female":
        print("[FAILED] No female voice was detected — the real voice test will report")
        print("         this same error instead of silently using another voice.")
        return 1
    else:
        print("[OK] No gender preference match required; the system default voice will be used.")
    return 0


def main() -> int:
    if "--list-voices" in sys.argv[1:]:
        return list_voices()

    print("=" * 60)
    print(" CYBER AI — Phase 2 Voice Test")
    print("=" * 60)

    # The dashboard normally creates the database on startup; this CLI is
    # meant to work standalone too, so make sure the tables exist here.
    init_db()

    device_index = resolve_device_index(interactive=True)

    device_name = "system default"
    if device_index is not None:
        for d in list_input_devices():
            if d["index"] == device_index:
                device_name = d["name"]
                break
    print(f"\n[OK] Using microphone: {f'[{device_index}] ' if device_index is not None else ''}{device_name}")

    duration = settings.voice_listen_seconds
    print(f"\nListening for {duration:.0f} seconds (one continuous recording) — speak your test command now...")

    def _print_countdown(elapsed: float, total: float) -> None:
        remaining = max(0, int(round(total - elapsed)))
        print(f"\r   Listening... {remaining:3d}s remaining ", end="", flush=True)

    result = run_voice_test(device_index=device_index, on_progress=_print_countdown)
    print()  # move past the countdown line
    if result.ok:
        print(f"[OK] Heard:     {result.transcript!r}")
        print(f"[OK] Responded: {result.response!r}")
        print("(you should have just heard that response spoken aloud)")
        return 0
    else:
        print(f"[FAILED] {result.error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
