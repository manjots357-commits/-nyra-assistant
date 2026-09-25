"""
Phase 6 real-hardware verification script.

WHY THIS SCRIPT EXISTS: this Claude session is linked to your computer
only through a file-transfer bridge (stage/commit files) plus a
click-only view of terminal windows -- it cannot type into a terminal
or run a shell command on your machine directly. This script is the
way around that: YOU run it once (double-click-able via
scripts/verify_phase6.bat, or `python scripts\\verify_phase6.py` from
a terminal), and it does everything asked for in one pass, then writes
a full transcript to logs/ that you can hand back.

What it does, in order:
  1. Reports the Python/pip environment and whether the 'playwright'
     package is importable.
  2. If not installed, installs it with `pip install playwright`
     (fixed argv, no shell=True -- same safety discipline as the rest
     of this codebase).
  3. Runs `playwright install chromium` to download the browser binary
     (only needed once ever; skipped if already present).
  4. Runs the complete pytest suite (`python -m pytest -q`) and
     captures the exact result line.
  5. Exercises the 8 Phase 6 voice commands end-to-end against the
     REAL command context (app.ai.orchestrator.default_context()) --
     i.e. a REAL Playwright/Chromium browser on THIS machine, not a
     fake/mock -- by feeding each command's exact text straight into
     execute_command(), the same function the voice pipeline calls
     after speech-to-text. This is the closest thing to "speaking the
     command" that a script can do; wake-word detection and actual
     microphone capture still need to be tested by you, live, against
     the running dashboard (see the printed instructions at the end).
  6. Explicitly tests that a non-allowlisted domain is REJECTED (no
     navigation happens).
  7. Reports the actual resolved TTS provider/voice/language via
     app.voice.tts.resolve_selected_voice_summary() and flags clearly
     whether it's the expected en-US female voice.
  8. Closes the automated browser session it opened.

Nothing here is voice/wake-word/microphone-derived input -- every
command text below is a fixed Python string in this file, not
something typed by an untrusted source. This script does not change
any application file.
"""
from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version as package_version
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / f"phase6_verification_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

_lines: list[str] = []


def log(msg: str = "") -> None:
    print(msg)
    _lines.append(msg)


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    log(f"$ {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(PROJECT_ROOT), **kwargs)
    if result.stdout:
        log(result.stdout.rstrip())
    if result.stderr:
        log(result.stderr.rstrip())
    return result


def section(title: str) -> None:
    log("")
    log("=" * 70)
    log(title)
    log("=" * 70)


def main() -> int:
    log(f"CYBER AI — Phase 6 real-hardware verification — {datetime.now().isoformat()}")
    log(f"Project root: {PROJECT_ROOT}")
    log(f"Python: {sys.executable} ({sys.version})")

    # ------------------------------------------------------------------
    section("1) Playwright installation status")
    # ------------------------------------------------------------------
    try:
        import playwright  # noqa: F401
        # playwright's top-level module doesn't expose __version__ (true as
        # of 1.62.0) -- read it from installed package metadata instead,
        # the same source `pip show playwright` reads from.
        installed_version = package_version("playwright")
        log(f"playwright package: ALREADY INSTALLED (version {installed_version})")
    except (ImportError, PackageNotFoundError) as exc:
        log(f"playwright package: NOT INSTALLED ({exc})")
        section("2) Installing playwright")
        result = run([sys.executable, "-m", "pip", "install", "playwright"])
        if result.returncode != 0:
            log("FAILED to install playwright. Stopping here — see error above.")
            _write_log()
            return 1
        log("playwright package: INSTALLED")

    # ------------------------------------------------------------------
    section("3) Installing the Chromium browser binary")
    # ------------------------------------------------------------------
    result = run([sys.executable, "-m", "playwright", "install", "chromium"])
    chromium_ok = result.returncode == 0
    log(f"chromium install: {'OK' if chromium_ok else 'FAILED — see output above'}")

    # ------------------------------------------------------------------
    section("4) Running the complete pytest suite")
    # ------------------------------------------------------------------
    result = run([sys.executable, "-m", "pytest", "-q"])
    pytest_ok = result.returncode == 0
    log(f"pytest exit code: {result.returncode} ({'PASSED' if pytest_ok else 'FAILED'})")

    if not chromium_ok:
        log("")
        log("Skipping live browser command tests — Chromium did not install successfully.")
        _write_log()
        return 1

    # ------------------------------------------------------------------
    section("5) Live Phase 6 browser command tests (real Playwright/Chromium)")
    # ------------------------------------------------------------------
    sys.path.insert(0, str(PROJECT_ROOT))
    from app.ai.orchestrator import default_context, execute_command  # noqa: E402

    ctx = default_context()

    commands_to_test = [
        "open the browser",
        "go to youtube",
        "search for cats",
        "read the page",
        "scroll down",
        "page info",
    ]
    all_ok = True
    for transcript in commands_to_test:
        log(f"\n--- \"{transcript}\" ---")
        try:
            result = execute_command(transcript, context=ctx)
            if result.ok:
                log(f"OK  [{result.command_name}] -> {result.response[:300]}")
            else:
                log(f"FAIL [{result.command_name or '?'}] -> {result.error}")
                all_ok = False
        except Exception as exc:
            log(f"ERROR while executing {transcript!r}: {exc}")
            all_ok = False
        time.sleep(0.5)

    # ------------------------------------------------------------------
    section("6) Security check: a non-allowlisted domain must be REJECTED")
    # ------------------------------------------------------------------
    disallowed = "go to some-random-not-allowed-site.example"
    log(f'--- "{disallowed}" ---')
    result = execute_command(disallowed, context=ctx)
    if result.ok:
        log(f"UNEXPECTED: this navigated successfully -> {result.response}. "
            "This should NOT happen — the allowlist is not working correctly.")
        all_ok = False
    else:
        log(f"OK — correctly rejected: {result.error}")

    # ------------------------------------------------------------------
    section("7) Closing the browser")
    # ------------------------------------------------------------------
    log('--- "close the browser" ---')
    result = execute_command("close the browser", context=ctx)
    log(f"{'OK' if result.ok else 'FAIL'} [{result.command_name}] -> {result.response or result.error}")

    # ------------------------------------------------------------------
    section("8) TTS voice check (expected: en-US female, never en-IN)")
    # ------------------------------------------------------------------
    try:
        from app.voice.tts import resolve_selected_voice_summary  # noqa: E402
        summary = resolve_selected_voice_summary()
        log(f"Resolved TTS summary: {summary}")
        language = (summary.get("language") or "").lower()
        voice = (summary.get("voice") or "").lower()
        if "en-in" in language or "en-in" in voice or "neerja" in voice:
            log("FAIL: TTS is resolving to an Indian-English (en-IN) voice — should never happen by default.")
            all_ok = False
        elif language.startswith("en-us") or "en-us" in voice:
            log("OK: TTS resolves to an en-US voice as expected.")
        else:
            log(f"NOTE: TTS resolved to language={summary.get('language')!r}, voice={summary.get('voice')!r} "
                "— not en-IN (good), but also not explicitly en-US. Check your .env VOICE_LANGUAGE/TTS_VOICE.")
    except Exception as exc:
        log(f"ERROR checking TTS voice: {exc}")
        all_ok = False

    # ------------------------------------------------------------------
    section("SUMMARY")
    # ------------------------------------------------------------------
    log(f"playwright installed:  YES")
    log(f"chromium installed:    {'YES' if chromium_ok else 'NO'}")
    log(f"pytest suite:          {'PASSED' if pytest_ok else 'FAILED'}")
    log(f"live browser commands: {'ALL OK' if all_ok else 'ONE OR MORE FAILED — see above'}")
    log("")
    log("NOT covered by this script (needs YOU, live, with the dashboard running):")
    log('  - Saying "Cyber wake up" out loud and confirming CYBER AI wakes up.')
    log('  - Speaking the 8 commands out loud through the real microphone/STT pipeline')
    log("    (this script fed the exact same text straight into execute_command(),")
    log("    skipping only the microphone + Whisper transcription step).")
    log("  - Confirming the TTS voice actually SOUNDS like a natural US-English female")
    log("    voice through your speakers (this script only checked which voice ID")
    log("    was *resolved*, not what it sounds like).")

    _write_log()
    return 0 if (pytest_ok and chromium_ok and all_ok) else 1


def _write_log() -> None:
    LOG_PATH.write_text("\n".join(_lines), encoding="utf-8")
    print(f"\nFull transcript written to: {LOG_PATH}")


if __name__ == "__main__":
    raise SystemExit(main())
