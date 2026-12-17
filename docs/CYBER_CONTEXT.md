# Cyber / CYBER AI — Context

> Scope: `C:\Users\hp\cyber-laptop-agent` only.
> Sources: `README.md`, `PHASES.md`, `CURRENT_STATE.md`, `pytest_results.txt`,
> `requirements.txt`, and the actual `app/` + `tests/` tree.
> Nothing here is inferred beyond those files.

## Naming

Two names, one system. **CYBER AI** is the original project/codebase name
(`README.md`, `PHASES.md`, `CURRENT_STATE.md`, `app/core/version.py`,
`data/cyber_ai.db`, `logs/cyber-ai.log`). **Cyber** is the assistant's
current persona and product identity (`start_cyber.bat`,
`app/dashboard/static/cyber.html`, `CYBER_PERSONA` in `app/ai/brain.py`, and
every newer module and test file). Use Cyber when talking about the
assistant, CYBER AI when talking about the repo/phase history.

## What it is

A modular, voice-driven personal AI assistant for Windows, with a Punjabi
(Majha dialect) female companion persona. It runs as a local FastAPI
dashboard, sits in STANDBY listening for a wake word, and executes
commands through an explicit allowlisted command registry. There is no
path from voice input to a shell.

- Entry point: `python main.py` (also `--check`, `--version`)
- Launcher: `start_cyber.bat` (activates `.venv`, opens the dashboard)
- Dashboard: `http://127.0.0.1:8756` — token auth, bound to `127.0.0.1`
- Version constant: `app/core/version.py` → `12.0.0` (stale; scheme is
  "MAJOR = highest completed roadmap phase")
- Stack: Python 3.12 venv, FastAPI + Uvicorn, SQLite (`data/cyber_ai.db`),
  python-dotenv, pydantic, faster-whisper (STT), edge-tts + pyttsx3/SAPI
  (TTS), httpx, psutil, pywin32, numpy/scipy/sounddevice/soundfile.
  Optional and commented out in `requirements.txt`: `playwright==1.47.0`,
  `opencv-python==4.10.0.84`.

## Two roadmaps run in this one repo

1. **CYBER AI roadmap** — Phases 1–14 (core) plus Phases 15–26 (CYBER
   SINGH Episode Production Automation), then a Post-Phase-26 Real-World
   JARVIS Control Layer. Tracked in `PHASES.md` / `CURRENT_STATE.md`.
2. **Cyber roadmap** — a separate "Cyber → JARVIS" track layered on top,
   evidenced only by test files: `test_cyber_phase1_conversation.py`,
   `phase2_brain`, `phase3_voice`, `phase4_computer_control`,
   `phase5_smart_browser`, `phase6_web_intelligence`,
   `phase7_personal_memory`, plus focus lock, vision, Telegram, Google,
   Spotify, WhatsApp, scheduler and 3D brain suites. **Not written into
   `PHASES.md` or `CURRENT_STATE.md`.**

## Architecture (`app/`)

| Module | Responsibility |
|---|---|
| `core/` | config, logging, SQLite DB, system status, startup preflight, version, episodes, providers, davinci, text chunker, playback controller |
| `ai/` | command registry (`commands.py`, 153 KB), orchestrator, **brain router** (`brain.py` — `CYBER_PERSONA`), **multi-model providers** (`providers.py` — Claude / OpenAI / Gemini over httpx), conversation, knowledge |
| `voice/` | microphone, STT, TTS (`tts.py`, 53 KB), wake service (39 KB), conversation/wake state, pipeline |
| `windows/` | allowlisted app/URL/folder launcher (`shell=False`, fixed argv) |
| `browser/` | Playwright automated browser, allowlisted navigation only |
| `files/` | allowlisted file create/list/read/move — **no delete** |
| `automation/` | coding assistant (VS Code, git status/pull, tests, build) within `PROJECTS_ROOT` |
| `security/` | permission levels + confirmation enforcement |
| `approval/` | approval + safety layer |
| `memory/` | local key-value memory (no secrets) |
| `knowledge/` | knowledge base, registry, search, accounts, session |
| `command_center/` | CYBER SINGH Command Center stages + tools |
| `story/` `image/` `video/` `thumbnail/` `metadata/` `davinci/` | episode production pipeline stages + QC |
| `youtube/` `social/` `publishing/` | provider boundaries + publishing dispatcher |
| `notifications/` | local Windows desktop notifications (pywin32) |
| `dashboard/` | FastAPI server + web UI (`index.html`, `cyber.html`, `brain3d.html`) |
| `focus/` | Focus Lock — foreground-window watcher, Punjabi callouts, no AI/network needed |
| `vision/` | webcam + screen capture (`capture.py`), Gemini vision brain (`gemini_vision.py`) |
| `telegram/` | Telegram bot — same brain and command registry as voice |
| `google/` | OAuth (`auth.py`) + Gmail, Drive, Calendar via REST |
| `spotify/` | OAuth + playback control via Spotify Web API |
| `whatsapp/` | WhatsApp Business Cloud API client |
| `scheduler/` | cron-like task scheduler, JSON-backed, daemon thread |
| `brain3d/` | 3D second-brain node graph for the Three.js UI (read-only) |
| `system/` | hardware status |

## Features

- **Voice pipeline** — faster-whisper STT (local/offline); Edge Neural TTS
  (`en-US-JennyNeural`, rate −4%, `humanize_for_speech()`) with automatic
  offline pyttsx3 / SAPI "Microsoft Zira" fallback; ElevenLabs configured
  as an additional TTS path (`ELEVENLABS_*`, `eleven_multilingual_v2`).
- **Wake word** — continuous background monitoring for "Cyber wake up",
  "Hey Cyber", "Hello Cyber" in 3-second chunks (whisper engine default;
  Porcupine optional).
- **Multi-model AI brain** — `BrainRouter` picks a provider per task
  (coding / quick factual / general conversation); default order
  `claude,gemini,openai` via `CYBER_DEFAULT_PROVIDER_ORDER`. Every provider
  returns a typed `ProviderResult`. Deterministic commands stay fully
  separate from this generative layer.
- **Cyber persona** — pure Majha Punjabi in Roman script, short punchy
  replies, JARVIS-style dry wit, explicit banned-Hindi-word list. Shared
  by voice, Telegram and vision so there is one personality, not three.
- **Command orchestration** — regex natural-language matching, politeness
  filler stripping, synonyms, Punjabi/Hinglish transliterations
  ("Chrome kholo", "Time ki aa", "screen vekh", "brain dikhaa").
- **Windows control** — allowlisted launches (Chrome, VS Code, Notepad,
  Calculator, Explorer, Terminal, Settings, DaVinci Resolve), folder and
  URL opening, real `psutil` "is `<app>` running" checks, launch-and-verify.
- **Browser automation** — Playwright session, allowlisted navigation,
  search, read page, scroll, page info. No click/type/form-submit.
- **File management** — create/list/read/move inside approved folders only.
- **Coding assistant** — VS Code open, git status, git pull (refuses dirty
  tree), run tests, run build — inside `PROJECTS_ROOT` only.
- **Focus Lock** — samples the foreground window every 2 s, 6 s drift
  grace, 45 s callout cooldown; works with zero API keys and no network.
- **Vision** — webcam ("camera vekh") and screen ("screen vekh") capture,
  answered by Gemini in the same Punjabi voice.
- **Telegram control** — same brain, same `COMMAND_REGISTRY`, same
  permission gates; chat-ID allowlist via `TELEGRAM_ALLOWED_USERS`; photos
  routed to Gemini vision.
- **Google** — Gmail, Drive and Calendar over OAuth2 + REST.
- **Spotify** — play/pause/next/previous/volume/search/recently-played.
- **WhatsApp** — Business Cloud API text and template messages.
- **Scheduler** — one-time, recurring and daily tasks in
  `data/scheduled_tasks.json`; actions: run_command, open_app, open_url,
  send_notification, run_script.
- **3D second brain** — memory / command / conversation nodes linked by
  keyword overlap; read-only.
- **Local memory** — remember/recall/forget key-value facts; credential-
  looking keys/values refused.
- **Episode production pipeline** — 19-state workflow, Episode Studio,
  AI story engine, image/video generation + QC, DaVinci integration,
  thumbnail + metadata, Publishing Center, approval/safety layer,
  Command Center (16 stages).

## Locked rules

From `CLAUDE.md` and the project's own history:

1. Fix/upgrade the **existing** Cyber only — never a new assistant,
   chatbot, or parallel architecture.
2. Preserve the existing architecture; upgrade rather than duplicate.
3. Make minimal, targeted changes; do not modify unrelated files.
4. Read only the context file relevant to the task; do not scan the whole
   project.
5. Never claim something is tested unless it was actually tested.
6. Never modify secrets or the real `.env`.
7. Do not install dependencies unless necessary.
8. Phase-gate: do not begin a new phase until explicitly instructed.
9. Protect the passing test suite.
10. Keep responses concise. Workflow: TARGET → INSPECT MINIMUM → EDIT
    MINIMUM → TEST TARGET → REPORT BRIEFLY.

## Security decisions (in force)

1. No arbitrary execution — no voice → shell/PowerShell path.
2. `subprocess.Popen` always `shell=False` with fixed argv.
3. Allowlists only: `APP_ALLOWLIST`, `BROWSER_SITE_ALLOWLIST` /
   `BROWSER_ALLOWED_DOMAINS`.
4. No arbitrary JavaScript in browser automation (no `page.evaluate()`).
5. Credential redaction in all logs.
6. Four permission levels (SAFE / LOW_RISK / CONFIRM_REQUIRED /
   HIGH_RISK), enforced in `orchestrator.execute_command()` — the sole
   call site for `Command.handle()`, checked by test.
7. `en-IN` voice guard — substitutes `en-US-JennyNeural` unless `en-IN`
   was asked for deliberately.
8. TTS network boundary: `edge` sends text to Microsoft; `local` is fully
   on-device.
9. File commands confined to approved folders via `resolve_safe_path()`;
   no delete anywhere.
10. Project commands confined to `PROJECTS_ROOT` via
    `resolve_project_path()`; no `git add/commit/push`.
11. Provider boundaries never fake success — typed `ProviderResult`
    (`PROVIDER_NOT_CONFIGURED` / `NOT_IMPLEMENTED` / `CONFIRM_REQUIRED` /
    `SUCCESS` / `ERROR`).
12. No secrets in the memory store.
13. Confirmation enforcement — `PendingConfirmation` (120 s expiry)
    resolved only by an anchored "yes"/"no"; every attempt written to
    `audit_log`.
14. Startup checks only read the environment; never weaken the launcher.
15. Telegram: chat-ID allowlist, no secrets in messages, no credentials /
    payments / account creation through the bot; same permission gates as
    voice.

## Technical decisions worth keeping

- Each `app/<module>` is independent and exposes tools to the
  orchestrator; new capabilities become new modules, not edits to
  existing ones.
- Heavy/optional dependencies are imported lazily inside their function
  and every failure comes back as a speakable Punjabi sentence, never an
  exception — so a missing camera or TTS library can't stop the dashboard
  or the voice loop from starting.
- Background services (wake word, focus monitor) follow one pattern: a
  process-wide singleton owning one daemon thread, idempotent
  `start()`/`stop()`, and per-tick logic factored out for unit testing
  without threads or a real desktop.
- `edge-tts` is deliberately **not** version-pinned (Microsoft rotates the
  endpoint auth token); `pyttsx3` stays the offline fallback.
- Gemini is the only provider wired to vision on purpose — it is the one
  with a working key on this machine (OpenAI and Claude are out of
  credits) and its free tier accepts images.
- Integrations use plain `urllib.request` / `httpx` REST calls rather than
  vendor SDKs (Google, Spotify, WhatsApp).
- Image verification is signature-based (no Pillow dependency); reference
  asset selection is filename-based.
- Version is single-sourced in `app/core/version.py`.

## Status

- **CYBER AI Phases 1–14:** complete.
- **CYBER AI Phases 15–26** (episode automation): verified/closed in
  `CURRENT_STATE.md`.
- **Post-Phase-26 Real-World JARVIS Control Layer:** complete and
  verified; registry at 69 commands at that point.
- **Cyber track** (brain router, multi-model providers, focus lock,
  vision, Telegram, Google, Spotify, WhatsApp, scheduler, 3D brain):
  implemented with passing test suites, **undocumented in the phase docs**.
- **Last recorded full test run:** `pytest_results.txt` —
  **2575 passed in 220.37 s**, zero failures.
- `.env` present and untouched; no real publishing, deletion or
  credential creation has ever occurred in this build.

## Pending / not implemented

- Command Center **Sound/Color** and **Final MP4 Export** stages are still
  `_not_implemented_runner` stubs.
- No real API clients for: YouTube Data API, social platforms
  (Instagram/Facebook/LinkedIn/X), image generation, video generation,
  thumbnail generation. All report `PROVIDER_NOT_CONFIGURED` /
  `NOT_IMPLEMENTED` regardless of `.env`.
- No dashboard UI panel for pending confirmations (voice-only "yes"/"no").
- DaVinci Resolve: detection + launch only; no project/timeline editing.
- No distributable package/installer. `dist/cyber-ui-package.zip` is a UI
  bundle, not an installer.
- Destructive actions remain unwired: `delete_file`,
  `git add/commit/push`, `youtube_publish/delete`,
  `social_publish/delete`, `memory_clear_all`, `shutdown_pc`,
  `restart_pc`.

## Known issues

- **Edge TTS asyncio conflict** (`Claude outputs/cyber_tts_diagnostic_prompt.txt`):
  `asyncio.run() cannot be called from a running event loop` makes the
  neural Jenny voice fall back *silently* to the robotic Zira voice. The
  diagnostic was requested; the fix was explicitly deferred.
- **API credits** — OpenAI and Claude keys are out of credits per
  `app/vision/gemini_vision.py`'s own note; Gemini is the working
  provider on this machine.
- **`app/core/version.py` is stale** — `12.0.0` while Phases 1–26 plus the
  JARVIS layer are complete.
- **Never live-verified end to end:** a real spoken wake word, any voice
  command spoken aloud through microphone → STT → command → TTS, the
  confirmation flow via actual speech, the dashboard web UI clicked
  through in a real browser, and `run_build`'s real npm execution path.
- Memory is flat key-value — exact-key recall only, no fuzzy matching.
- Google's CAPTCHA blocks the automated-browser search page (external).
- Loose `debug_*.py` scratch scripts sit in the project root
  (`debug_new_logic.py`, `debug_test.py`, `debug_trailing.py`,
  `debug_trailing2.py`, `debug_wake_service.py`, `debug_wake.py`).
- `mcp_config.json` declares ~19 MCP servers (GitHub, Notion, Supabase,
  Firebase, Postman, Perplexity, Google Cloud, Figma, Lovable, Mobbin,
  chrome-devtools…) with blank credential fields.

## NEEDS CONFIRMATION

1. **`CLAUDE.md` location.** The only `CLAUDE.md` is at
   `cyber-laptop-agent\cyber-laptop-agent\CLAUDE.md` — a nested folder
   holding only that file and `.claude\` — not at the real project root
   where `app/`, `main.py` and `tests/` live. Its context paths are
   relative (`docs/...`), so as written it points at a `docs/` folder
   inside that nested folder. These docs were created at the real root.
   Confirm whether `CLAUDE.md` should be copied up (nothing will be moved
   or deleted without a yes).
2. **Test count.** `CURRENT_STATE.md` says **1846/1846** in its overview
   and **527/527** in its own Verification Status section;
   `pytest_results.txt` says **2575 passed**. Taken here as 2575 being the
   most recent real run — confirm and re-run to settle it.
3. **Phase 24.** `CURRENT_STATE.md` contains both a "Phase 24 — Approval +
   Safety System: VERIFIED and CLOSED" section and a "Next Step" section
   declaring Phase 24 **NOT STARTED**. `tests/test_phase24.py` exists and
   passes, which points to CLOSED — confirm.
4. **Real AI client.** `CURRENT_STATE.md` states "no real AI client exists
   in this build", but `app/ai/providers.py` implements working Claude,
   OpenAI and Gemini clients over httpx and `app/ai/brain.py` routes to
   them. The doc is stale — confirm so it can be corrected.
5. **Cyber phase numbering.** The Cyber track's own phases 1–7 collide with
   CYBER AI's phases 1–7 in conversation. Confirm a naming convention
   (e.g. "Cyber-P3" vs "CYBER-P3") before the next phase is discussed.
6. **MCP servers** — which of the ~19 in `mcp_config.json` are actually in
   use, and whether the blank credential fields are intentional.
