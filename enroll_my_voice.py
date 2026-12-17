"""
Cyber voice lock -- save Manjot's voice print (run: enroll_my_voice.bat).

Records the lines in app.voice.speaker_verify.ENROLL_LINES, saves the
averaged voice print to data/voice_profile.json (numbers only -- no audio
is kept), then tests it once with your voice and, optionally, once with
someone else's voice / a video. The scores go to voice_enroll_log.txt so
the right SPEAKER_VERIFY_THRESHOLD can be chosen.
"""
from __future__ import annotations

import sys
from datetime import datetime

LOG_FILE = "voice_enroll_log.txt"
RECORD_SECONDS = 6


def _log(lines: list[str]) -> None:
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _record(prompt: str, device, record_audio, VoiceError):
    input(prompt)
    print(f"  Recording {RECORD_SECONDS} seconds... BOLO!")
    try:
        return record_audio(RECORD_SECONDS, device)
    except VoiceError as exc:
        print(f"  Awaaz nahi aayi ({exc}).")
        return None


def main() -> int:
    from app.core.config import settings
    from app.voice.errors import VoiceError
    from app.voice.microphone import record_audio, resolve_device_index
    from app.voice.speaker_verify import (
        ENROLL_LINES,
        MIN_ENROLL_SAMPLES,
        SpeakerVerifier,
        SpeakerVerifyError,
        build_profile,
        save_profile,
        suggest_threshold,
        voiced_audio,
    )

    print("=" * 60)
    print(" Cyber voice lock - apni awaaz save karo")
    print("=" * 60)
    _log([f"[START] {datetime.now().isoformat(timespec='seconds')}"])
    device = resolve_device_index(interactive=False)
    verifier = SpeakerVerifier()
    print("Voice model load ho reha aa (pehli vaari ~380 MB download, udeek karo)...")
    try:
        verifier.warm_up()
    except SpeakerVerifyError as exc:
        print(f"\nFAILED: {exc}")
        _log([f"[FAIL] model: {exc}"])
        return 1

    print("\nHar line te: Enter dabao, fir normal awaaz vich line bolo.")
    embeddings = []
    for i, line in enumerate(ENROLL_LINES, 1):
        for _attempt in range(3):
            audio = _record(f"\n[{i}/{len(ENROLL_LINES)}] Enter dabao, fir bolo:\n    {line}\n",
                            device, record_audio, VoiceError)
            speech = voiced_audio(audio) if audio is not None else None
            if speech is None:
                print("  Bahut ghatt awaaz aayi -- dobara, thoda uchi bolo.")
                continue
            try:
                embeddings.append(verifier.embed(speech))
            except SpeakerVerifyError as exc:
                print(f"\nFAILED: {exc}")
                _log([f"[FAIL] embed: {exc}"])
                return 1
            print("  OK")
            break

    if len(embeddings) < MIN_ENROLL_SAMPLES:
        print(f"\nFAILED: sirf {len(embeddings)} line save hoiyan. Dobara chalao.")
        _log([f"[FAIL] only {len(embeddings)} samples"])
        return 1

    profile = build_profile(embeddings)
    path = save_profile(profile)
    print(f"\nAwaaz save ho gayi: {path}")
    _log([f"[SAVED] {path} samples={profile['samples']} self_scores={profile['self_scores']}"])

    own = verifier.verify(_record("\nTEST 1: Enter dabao te bolo:  Cyber wake up and verify my voice\n",
                                  device, record_audio, VoiceError))
    print(f"  Tuhadi awaaz: status={own.status} score={own.score}")
    _log([f"[TEST own] status={own.status} score={own.score}"])

    other_scores = []
    answer = input("\nTEST 2 (optional): kise hor nu bulvauna ya YouTube video chalauni? (y/n): ").strip().lower()
    if answer.startswith("y"):
        other = verifier.verify(_record("Enter dabao, fir OHNA nu bolan deo (6 second)...\n",
                                        device, record_audio, VoiceError))
        print(f"  Hor awaaz: status={other.status} score={other.score}")
        _log([f"[TEST other] status={other.status} score={other.score}"])
        other_scores.append(other.score)

    suggestion = suggest_threshold(list(profile["self_scores"]) + [own.score], other_scores)
    _log([f"[SUGGEST] SPEAKER_VERIFY_THRESHOLD={suggestion} (now {settings.speaker_verify_threshold})",
          f"[END] {datetime.now().isoformat(timespec='seconds')}"])
    print("\n" + "=" * 60)
    print(" DONE. Hun .env file vich eh 2 lines rakho:")
    print("   SPEAKER_VERIFY_ENABLED=true")
    print(f"   SPEAKER_VERIFY_THRESHOLD={suggestion}")
    print(" Fir Cyber restart karo te bolo: Cyber wake up and verify my voice")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
