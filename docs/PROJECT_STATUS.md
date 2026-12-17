# PROJECT STATUS

> Rolling status for `C:\Users\hp\cyber-laptop-agent`.
> Detail lives in `CYBER_CONTEXT.md` / `CYBER_SINGH_CONTEXT.md` — this file
> is the short view only.

Last reviewed: 2026-11-14 (voice/TTS sections re-read from code; no tests
re-run on this date)

## COMPLETED

- **CYBER AI Phases 1–14** — dashboard, voice pipeline, wake word, command
  orchestration, Windows control, browser automation, file management,
  coding assistant, episode foundation, social + notifications, local
  memory, permission enforcement, startup diagnostics, packaging checks.
- **CYBER AI Phases 15–26** (CYBER SINGH Episode Production Automation) —
  Episode Studio, AI Story Engine, image generation + QC, video
  generation + QC, DaVinci integration, thumbnail + metadata, Publishing
  Center with exact-match publish approval, approval + safety system,
  Command Center, Universal Knowledge + Control Center.
- **Post-Phase-26 Real-World JARVIS Control Layer** — launch-and-verify,
  process checks, widened Hinglish phrasings; registry at 69 commands.
- **Cyber track** (implemented, tests passing, not in the phase docs) —
  multi-model brain router (Claude / Gemini / OpenAI), Cyber Majha Punjabi
  persona, conversation layer, personal memory, smart browser, web
  intelligence, Focus Lock, camera + screen vision via Gemini, Telegram
  control, Google Gmail/Drive/Calendar, Spotify, WhatsApp Business API,
  task scheduler, 3D second-brain UI.
- Neural TTS via Edge, now `hi-IN-SwaraNeural` (`TTS_PROVIDER=edge`), with
  offline SAPI fallback; en-IN voice guard; ElevenLabs path configured.
- **Edge TTS asyncio fix** — `app/voice/tts.py` `EdgeTTS.synthesize_to_file`
  runs synthesis on a worker thread when an event loop is already running
  (the cause of the silent Zira fallback). In code; not re-verified live on
  2026-11-14.
- **Punjabi voice work (post-Sept-20)** — offline Punjabi TTS
  (`MmsPunjabiTTS`, `facebook/mms-tts-pan`), Gemini TTS path, Gemini STT
  (`STT_PROVIDER=gemini`), Gurmukhi handling; tests in
  `tests/test_mms_punjabi_tts.py`, `test_gemini_tts.py`,
  `test_punjabi_stt_and_latency_fix.py`.
- **One-Time Boot Voice Lock** — `app/voice/speaker_verify.py`
  (`SpeakerGate`), wired into `pipeline.py`, `wake_service.py`,
  `wakeword.py`, `orchestrator.py`, `dashboard/server.py`, `cyber.html`,
  `config.py`. "Cyber wake up and verify my voice" unlocks once per laptop
  boot (`data/voice_unlock_session.json` keyed on OS boot time); "lock"
  phrases re-lock. Enabled in `.env`; voice print enrolled 2026-09-27
  (8 samples). Tests: `tests/test_speaker_verify.py`. **See Known Issue 1 —
  it does not currently compare voices.**
- **Last full test run: 2575 passed, 0 failed** (`pytest_results.txt`) —
  predates the voice work above.

## IN PROGRESS

- Documentation catch-up — `CYBER_CONTEXT.md` still describes the
  pre-voice-lock state (Jenny voice, TTS bug open).
- Documentation catch-up: `PHASES.md` / `CURRENT_STATE.md` predate the
  entire Cyber track and now understate the project.

## PENDING

- Command Center **Sound/Color** stage — stub.
- Command Center **Final MP4 Export** stage — stub.
- Real YouTube Data API client.
- Real social platform adapters (Instagram, Facebook, LinkedIn, X).
- Real image, video and thumbnail generation API clients.
- Dashboard panel for pending confirmations (currently voice-only).
- DaVinci Resolve project/timeline editing (detection + launch only).
- Distributable package/installer (`dist/cyber-ui-package.zip` is a UI
  bundle, not an installer).
- Live end-to-end verification: spoken wake word, spoken command through
  microphone → STT → TTS, spoken "yes"/"no" confirmation, dashboard UI
  clicked through in a real browser, real `npm run build`.
- Bump `app/core/version.py` (still `12.0.0`).
- Untracked root helper scripts — decide whether to commit:
  `enroll_my_voice.py/.bat`, `test_my_voice.py/.bat`,
  `verify_voice_lock.py` (misnamed: it is a TTS audit, not a lock check),
  `test_full_roundtrip_audio.py`, `live_voice_test.py`,
  `punjabi_voice_test.py`, `cyber_voice_samples_gemini.py/.bat`,
  `install_punjabi_voice.bat`. They only call `app.voice.*`; no logic of
  their own.

## KNOWN ISSUES

1. **Voice lock does not actually check the voice** (found 2026-11-14 by
   reading code; fix not started, owner chose docs-only for now):
   - `speaker_verify._load_bundle()` always returns `"lightweight"`, so the
     WavLM model is never loaded even though torch + transformers are
     installed.
   - With the WavLM-enrolled profile, `SpeakerVerifier.verify()` then
     returns `ok` (fixed score 0.92) for any audio that is loud enough.
   - `orchestrator.py` (~285–303), `dashboard/server.py` (~376–381) and
     `wake_service.py` (~1662–1670) set `speaker_gate._verified = True` on
     the phrase text alone, including typed text.
   - `warm_up()` raises in lightweight mode, so `enroll_my_voice.py` and
     `test_my_voice.py` are expected to stop at model load (not run).
2. **OpenAI and Claude API keys are out of credits** — Gemini is the only
   working provider on this machine, and the only one wired to vision.
3. **Docs disagree on test count** — 1846 vs 527 in `CURRENT_STATE.md`,
   2575 in `pytest_results.txt`. **NEEDS CONFIRMATION.**
4. **Docs disagree on Phase 24** — recorded as both "VERIFIED and CLOSED"
   and "NOT STARTED" in `CURRENT_STATE.md`; `tests/test_phase24.py`
   exists and passes. **NEEDS CONFIRMATION.**
5. **`CURRENT_STATE.md` says "no real AI client exists in this build"** —
   contradicted by working Claude/OpenAI/Gemini clients in
   `app/ai/providers.py`. **NEEDS CONFIRMATION.**
6. **`CLAUDE.md` sits in a nested `cyber-laptop-agent\cyber-laptop-agent\`
   folder**, not at the real project root; its `docs/...` paths are
   relative. These docs were created at the real root.
   **NEEDS CONFIRMATION.**
7. **Phase-number collision** — the Cyber track has its own Phases 1–7 that
   clash with CYBER AI's Phases 1–7. **NEEDS CONFIRMATION.**
8. `app/core/version.py` is stale at `12.0.0`.
9. Memory recall is exact-key only, no fuzzy matching.
10. Google CAPTCHA blocks the automated-browser search page (external).
11. Loose `debug_*.py` scratch scripts sit in the project root.
12. `mcp_config.json` declares ~19 MCP servers with blank credentials —
    unclear which are in use. **NEEDS CONFIRMATION.**

## NEXT ACTIONS

1. Confirm the six NEEDS CONFIRMATION items above — they gate accurate
   status reporting.
2. Re-run `python -m pytest -q` and record the authoritative test count.
3. Decide on the voice-lock fix (Known Issue 1): load the real WavLM
   bundle and route the three phrase-only unlocks through
   `speaker_gate._verify(audio)` — existing Cyber only, no parallel
   architecture. Then live-verify the TTS asyncio fix by ear.
4. Fold the Cyber track into `PHASES.md` / `CURRENT_STATE.md` and agree a
   phase-naming convention so the two roadmaps stop colliding.
5. Bump `app/core/version.py`.
6. Pick the next scoped item — Sound/Color stage, Final MP4 Export, or a
   real provider adapter — and wait for explicit approval before starting.
