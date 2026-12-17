"""
Cyber voice lock -- check the saved voice print (run: test_my_voice.bat).

No re-enrolling: each round records 6 seconds and prints the match score
against data/voice_profile.json. "1" = your voice, "2" = someone else /
a video. Scores go to voice_enroll_log.txt so the right
SPEAKER_VERIFY_THRESHOLD can be picked from real numbers.
"""
from __future__ import annotations

import sys
from datetime import datetime

LOG_FILE = "voice_enroll_log.txt"
RECORD_SECONDS = 6


def _log(line: str) -> None:
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main() -> int:
    from app.voice.errors import VoiceError
    from app.voice.microphone import record_audio, resolve_device_index
    from app.voice.speaker_verify import SpeakerVerifier, SpeakerVerifyError, suggest_threshold

    device = resolve_device_index(interactive=False)
    verifier = SpeakerVerifier()
    print("Voice model load ho reha aa...")
    try:
        verifier.warm_up()
    except SpeakerVerifyError as exc:
        print(f"FAILED: {exc}")
        _log(f"[FAIL] model: {exc}")
        return 1
    _log(f"[TEST-START] {datetime.now().isoformat(timespec='seconds')}")
    own, other = [], []
    while True:
        choice = input("\n1 = MERI awaaz,  2 = HOR awaaz / video,  q = band karo: ").strip().lower()
        if choice.startswith("q"):
            break
        if choice not in ("1", "2"):
            continue
        who = "own" if choice == "1" else "other"
        print(f"  Recording {RECORD_SECONDS} seconds... poore 6 second bolo!")
        try:
            audio = record_audio(RECORD_SECONDS, device)
        except VoiceError as exc:
            print(f"  Awaaz nahi aayi ({exc}).")
            audio = None
        result = verifier.verify(audio)
        print(f"  {who}: status={result.status} score={result.score}")
        _log(f"[TEST {who}] status={result.status} score={result.score}")
        if result.score is not None:
            (own if who == "own" else other).append(result.score)
    if own:
        _log(f"[SUGGEST] own={own} other={other} -> SPEAKER_VERIFY_THRESHOLD={suggest_threshold(own, other)}")
    _log(f"[TEST-END] {datetime.now().isoformat(timespec='seconds')}")
    print("\nDONE. Claude nu dasso -- oh voice_enroll_log.txt padhega.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
