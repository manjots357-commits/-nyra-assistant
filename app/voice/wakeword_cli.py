"""
Standalone manual test for the Phase 3 wake-word listener — no dashboard
needed. Say "Hey Cyber" or "Hello Cyber" while this is running; CYBER AI
stays in STANDBY (nothing you say before that is processed as a command)
until it hears the wake phrase, then runs one full Phase 2 command
capture (record -> transcribe -> respond -> speak) and returns to
STANDBY automatically.

Run:
    python -m app.voice.wakeword_cli

Ctrl+C to stop.
"""
from __future__ import annotations

import sys
import time

from app.core.config import settings
from app.core.database import init_db
from app.voice.errors import VoiceError
from app.voice.state import VoiceState, voice_state
from app.voice.wake_service import run_wake_loop_iteration
from app.voice.wakeword import get_wake_word_provider


def main() -> int:
    print("=" * 60)
    print(" CYBER AI — Phase 3 Wake-Word Test")
    print("=" * 60)

    init_db()

    try:
        provider = get_wake_word_provider()
    except VoiceError as exc:
        print(f"[FAILED] {exc}")
        return 1

    print(f"Engine: {settings.wake_word_engine}")
    print(f"Wake phrase(s): {settings.wake_phrase}")
    print('Listening for the wake word... (Ctrl+C to stop)')
    print("CYBER AI stays in STANDBY between wake words -- nothing you say")
    print("is processed as a command until the wake phrase is heard.\n")

    try:
        while True:
            state = voice_state.snapshot()["state"]
            if state == VoiceState.STANDBY.value:
                print(".", end="", flush=True)
            detected = run_wake_loop_iteration(provider)
            if detected:
                print("\n[OK] Wake word detected -- command cycle complete. Back to STANDBY.\n")
            else:
                time.sleep(0.05)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
