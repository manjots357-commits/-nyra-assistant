# PROJECT STATUS

> Rolling status for `C:\Users\hp\cyber-laptop-agent`.
> Detail lives in `NYRA_CONTEXT.md` / `CYBER_SINGH_CONTEXT.md` — this file
> is the short view only.

Last reviewed: 2026-09-20 (from the connected project folder)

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
- **NYRA track** (implemented, tests passing, not in the phase docs) —
  multi-model brain router (Claude / Gemini / OpenAI), NYRA Majha Punjabi
  persona, conversation layer, personal memory, smart browser, web
  intelligence, Focus Lock, camera + screen vision via Gemini, Telegram
  control, Google Gmail/Drive/Calendar, Spotify, WhatsApp Business API,
  task scheduler, 3D second-brain UI.
- Neural TTS (`en-US-JennyNeural`) with offline SAPI fallback; en-IN voice
  guard; ElevenLabs path configured.
- **Last full test run: 2575 passed, 0 failed** (`pytest_results.txt`).

## IN PROGRESS

- TTS reliability — diagnostic written
  (`Claude outputs/nyra_tts_diagnostic_prompt.txt`), fix explicitly
  deferred, no code changed yet.
- Documentation catch-up: `PHASES.md` / `CURRENT_STATE.md` predate the
  entire NYRA track and now understate the project.

## PENDING

- Command Center **Sound/Color** stage — stub.
- Command Center **Final MP4 Export** stage — stub.
- Real YouTube Data API client.
- Real social platform adapters (Instagram, Facebook, LinkedIn, X).
- Real image, video and thumbnail generation API clients.
- Dashboard panel for pending confirmations (currently voice-only).
- DaVinci Resolve project/timeline editing (detection + launch only).
- Distributable package/installer (`dist/nyra-ui-package.zip` is a UI
  bundle, not an installer).
- Live end-to-end verification: spoken wake word, spoken command through
  microphone → STT → TTS, spoken "yes"/"no" confirmation, dashboard UI
  clicked through in a real browser, real `npm run build`.
- Bump `app/core/version.py` (still `12.0.0`).

## KNOWN ISSUES

1. **Edge TTS falls back silently to the robotic Zira voice** —
   `asyncio.run() cannot be called from a running event loop`. Root-cause
   diagnostic requested; not yet fixed.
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
7. **Phase-number collision** — the NYRA track has its own Phases 1–7 that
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
3. Decide the TTS asyncio fix approach and implement it under the
   phase-gate rule (fix the existing NYRA only — no new assistant, no
   parallel architecture).
4. Fold the NYRA track into `PHASES.md` / `CURRENT_STATE.md` and agree a
   phase-naming convention so the two roadmaps stop colliding.
5. Bump `app/core/version.py`.
6. Pick the next scoped item — Sound/Color stage, Final MP4 Export, or a
   real provider adapter — and wait for explicit approval before starting.
