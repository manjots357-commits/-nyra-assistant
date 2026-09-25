# CYBER AI

A modular, voice-driven personal AI assistant for a Windows laptop — a real
control layer for your apps, files, browser, dev workflow, and (later)
social/YouTube workflows. Built incrementally, phase by phase, with a
permission system that keeps it from doing anything destructive without
your confirmation.

**Current status: Phase 14 of 14 complete — plus Phases 15-23, 25, and
26 of a separate CYBER SINGH EPISODE PRODUCTION AUTOMATION extension
(Phases 15-26).**
CYBER AI stays in STANDBY, listens for the wake word, captures your
command for the configured window, and executes it through an explicit,
allowlisted command registry (no shell/PowerShell execution from voice
input, ever). Almost every command reachable by voice is SAFE/LOW_RISK;
shutdown/restart/sleep/delete-a-real-file/click/form-submit are still
not wired up. Phase 12 built a real confirmation-enforcement mechanism
(`app/security/confirmation.py`), and Phase 25's CYBER SINGH COMMAND
CENTER (`app/command_center/`) is the first phase to actually wire a
`CONFIRM_REQUIRED` action to voice through it — publishing an episode
("episode `<N>` nu publish karo") — every other consequential action
remains a deliberate, separate future decision. See
[PHASES.md](./PHASES.md) for the phase-by-phase roadmap and
[CURRENT_STATE.md](./CURRENT_STATE.md) for the current, continuously
verified state of every phase.

## Architecture

```
cyber-ai/
├── app/
│   ├── core/          # config, logging, SQLite database, system status
│   ├── ai/            # command registry + orchestrator          (Phase 4-5, this build)
│   ├── voice/         # STT, TTS, wake word                     (Phase 2-3)
│   ├── browser/       # Playwright browser control              (Phase 6, this build)
│   ├── windows/       # allowlisted app/URL/folder launcher      (Phase 4-5, this build)
│   ├── files/         # file management tools                  (Phase 7, done)
│   ├── automation/    # dev workflow (VS Code, git, builds)     (Phase 8, done)
│   ├── youtube/        # YouTube readiness + provider boundary   (Phase 9, done)
│   ├── social/        # social draft/prepare + provider boundary (Phase 10, done)
│   ├── notifications/ # local desktop notifications              (Phase 10, done)
│   ├── memory/        # local key-value memory                   (Phase 11, done)
│   ├── security/      # permission levels + real enforcement      (Phase 12, done)
│   └── dashboard/     # FastAPI server + web UI                 (Phase 1, this build)

core/ also holds the CYBER SINGH EPISODES shared foundation
(episodes.py, providers.py, davinci.py — Phase 9) and startup
diagnostics (startup.py, version.py — Phase 13).
├── config/
├── data/               # cyber_ai.db (SQLite) — gitignored
├── logs/               # cyber-ai.log — gitignored
├── scripts/            # setup.ps1 and future install scripts
├── tests/
├── .env.example
├── requirements.txt
└── main.py
```

Each `app/<module>` is independent — it exposes tools to the (future) AI
orchestrator without the orchestrator needing to know how the module
works internally. New capabilities become new modules, not edits to
existing ones.

## Why this stack

- **Python** — orchestration layer, easiest to wire into Windows APIs,
  Playwright, and every AI/STT/TTS provider's SDK.
- **FastAPI + Uvicorn** — the local dashboard/API server. Binds to
  `127.0.0.1` only by default — never expose this to your network without
  adding real authentication beyond the bearer token used today.
- **SQLite** — activity log, audit log, and (from Phase 11) memory. Zero
  setup, file-based, easy to inspect or wipe.
- **python-dotenv** — all secrets come from `.env`, never hard-coded.

## Installation (Phase 1)

Requirements: **Python 3.10+** on Windows. (Node/Git/VS Code are needed
starting Phase 8 for the coding-assistant module — not required yet.)

```powershell
cd cyber-ai
.\scripts\setup.ps1
```

This creates a virtual environment, installs dependencies, and copies
`.env.example` to `.env` if you don't already have one.

Then:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -q        # run the Phase 1 test suite
python main.py              # start the dashboard
```

Open **http://127.0.0.1:8756** in a browser. The server prints a
**dashboard token** to the console and to `logs/cyber-ai.log` on startup —
paste that into the login box. This token is regenerated every run unless
you set `CYBER_DASHBOARD_TOKEN` in `.env`.

## Configuration

Copy `.env.example` → `.env` and fill in what you have. Everything has a
safe default so Phase 1 runs with **no keys at all** — the AI/STT/TTS/wake
word provider keys are only required starting Phase 2-4.

| Variable | Purpose |
|---|---|
| `CYBER_HOST` / `CYBER_PORT` | Where the local dashboard binds |
| `CYBER_DASHBOARD_TOKEN` | Dashboard login token (auto-generated if blank) |
| `AI_PROVIDER` / `AI_API_KEY` | The AI brain (Phase 4) |
| `STT_PROVIDER` / `STT_API_KEY` | Speech-to-text (Phase 2) |
| `TTS_PROVIDER` / `TTS_API_KEY` | Text-to-speech (Phase 2) |
| `WAKE_WORD_ENGINE` / `WAKE_WORD_ACCESS_KEY` | Wake-word engine (Phase 3) |
| `PROJECTS_ROOT`, `DEFAULT_BROWSER`, `VSCODE_PATH` | Local environment paths |
| `CONFIRM_LEVEL_2`, `CONFIRM_LEVEL_3` | Keep confirmation prompts on (recommended: leave `true`) |

`.env` is git-ignored. Never commit it.

## Security model (in place from day one)

- Dashboard is **local-only** (`127.0.0.1`) and **token-authenticated**.
- Every log line is passed through a redaction filter that strips anything
  matching `api_key=`, `token=`, `password=`, `secret=` before it's written.
- `app/security/permissions.py` defines four permission levels
  (`SAFE`, `LOW_RISK`, `CONFIRM_REQUIRED`, `HIGH_RISK`). Every tool added
  in later phases declares its level up front; `CONFIRM_REQUIRED` and
  `HIGH_RISK` tools cannot run without an explicit "yes" (voice + dashboard
  confirm dialog), enforced starting Phase 4/12.
- Nothing in Phase 1 executes system commands, deletes files, or touches
  the network beyond the local dashboard — there is nothing to confirm yet
  because there are no active tools yet.

## Voice I/O (Phase 2)

After installing the updated `requirements.txt` (see "Applying this
update" below), test the pipeline directly from the terminal:

```powershell
python -m app.voice.cli_test
```

It lists your input devices, listens continuously for
`VOICE_LISTEN_SECONDS` (default and minimum: 10 seconds — larger values
like 30, 60, or 120 are fine, smaller ones are automatically raised to
10), showing a live countdown while it listens, transcribes it, and speaks a
response back — the whole mic → STT → TTS chain, without needing the
dashboard open. The dashboard's **TEST VOICE** panel does the same thing
server-side, with the same live countdown.

- **STT** defaults to `faster-whisper` running locally (no API key, no
  data leaves your machine). First run downloads the model (`small` by
  default) — needs internet once, then works offline.
- **TTS** defaults to `pyttsx3` (Windows SAPI voices, fully offline). For
  noticeably better voice quality, `pip install edge-tts playsound==1.2.2`
  and set `TTS_PROVIDER=edge` in `.env` — free, no API key, but needs
  internet per utterance since Microsoft's service does the synthesis.
- **Voice defaults to female.** `VOICE_GENDER=female` (the default) makes
  CYBER AI auto-detect an installed female voice rather than using
  whatever Windows happens to default to — preferring an Indian-English
  voice (`VOICE_LANGUAGE=en-IN`, also the default) like SAPI's "Heera" if
  it's installed, otherwise falling back to any other English female
  voice. Run `python -m app.voice.cli_test --list-voices` to see exactly
  which voices are installed and which one will be used. If you'd rather
  pin one specific voice yourself, set `TTS_VOICE` — it always overrides
  auto-detection.
- Hinglish/English code-switched speech: Whisper auto-detects language
  per utterance by default. If that's inconsistent for your voice, set
  `STT_LANGUAGE=en` or `STT_LANGUAGE=hi` in `.env` to force one.

## Wake word (Phase 3)

CYBER AI no longer processes everything it hears — it sits in
**STANDBY** and only opens the Phase 2 command pipeline after hearing
**"Cyber wake up"** (the default `WAKE_PHRASE`). This starts automatically when
the dashboard boots (`WAKE_WORD_AUTOSTART=true` by default) — the
dashboard's new **WAKE WORD** panel also has a manual START/STOP toggle
and shows the engine, last detection time, and any error.

```powershell
# No dashboard needed:
python -m app.voice.wakeword_cli
```

- **Engine** defaults to `WAKE_WORD_ENGINE=whisper` — it reuses the
  same local, offline faster-whisper STT from Phase 2 to check short
  chunks (`WAKE_WORD_CHUNK_SECONDS`, default 3s) against the configured
  `WAKE_PHRASE` (default `cyber wake up`, comma-separated if you add
  more phrases). No extra API key, no extra download beyond what Phase 2
  already needs.
- **`WAKE_WORD_ENGINE=porcupine`** is available for a purpose-built,
  lower-CPU wake-word engine (Picovoice Porcupine), but needs a free
  `WAKE_WORD_ACCESS_KEY` from picovoice.ai *and* a custom "Hey Cyber"
  keyword file you train there (`WAKE_WORD_KEYWORD_PATH`) — Porcupine
  doesn't ship that phrase as a built-in keyword.
- Once the wake word is heard, CYBER AI moves STANDBY → LISTENING (the
  same 10-second-minimum command capture from Phase 2) → THINKING →
  SPEAKING → back to STANDBY automatically.

## Voice commands (Phase 4-5)

After the wake word, whatever you say during the capture window is now
matched against an explicit, allowlisted command registry
(`app/ai/commands.py`) and actually executed — **there is no path from
voice input to a shell, PowerShell, or arbitrary command execution**;
anything not in the list below gets a spoken "Sorry, I didn't
understand that command" instead of being run as anything.

| Say | What happens |
|---|---|
| "open Chrome" | Launches Chrome (via a fixed, allowlisted app entry — not an arbitrary path) |
| "open VS Code" | Launches Visual Studio Code |
| "open Notepad" | Launches Notepad |
| "open Calculator" | Launches Calculator |
| "open File Explorer" | Launches File Explorer |
| "open Terminal" | Launches Windows Terminal |
| "open Settings" | Launches the Windows Settings app |
| "open YouTube" | Opens youtube.com in your default browser |
| "open Downloads" | Opens your Downloads folder in Explorer |
| "open `<website>`" (e.g. "open wikipedia.org") | Opens that URL in your default browser |
| "what's the time" / "tell me the current time" | Speaks the current time |
| "system status" | Speaks CPU/RAM/disk (and battery, if present) |
| "battery status" | Speaks battery percent and whether it's plugged in |
| "CPU status" / "RAM status" / "storage status" | Speaks CPU/RAM/storage usage only (no battery) |
| "open the browser" | Starts CYBER AI's own automated (Playwright) browser session — separate from Chrome |
| "close the browser" | Closes the automated browser session |
| "go to `<site>`" / "navigate to `<site>`" (e.g. "go to youtube") | Navigates the automated browser to an **allowlisted** site/domain only |
| "search for `<query>`" | Searches Google in the automated browser |
| "read the page" / "what does the page say" | Speaks back the current automated-browser page's text |
| "scroll down" / "scroll up" | Scrolls the automated browser page |
| "page info" / "what page is this" | Speaks the current automated-browser page's title and URL |

Every command is either `SAFE` or `LOW_RISK` in the existing permission
model (`app/security/permissions.py`) — nothing here needs a
confirmation prompt yet (that enforcement lands in Phase 12 for
`CONFIRM_REQUIRED`/`HIGH_RISK` tools added in later phases). Neither
Phase 5 nor Phase 6 add shutdown, restart, sleep, delete/format, click,
or form-submit commands — those wait until the confirmation system
exists (and click/form-submit aren't planned for the automated browser
at all yet). "go to `<site>`"/"navigate to `<site>`" can only ever
reach a small fixed allowlist of sites (plus any extra domains you add
via `BROWSER_ALLOWED_DOMAINS` in `.env`) — see
`app/browser/tools.py::BROWSER_SITE_ALLOWLIST`. An unlisted site gets a
spoken "not an allowed site" response instead of navigating there.

## Troubleshooting

- **"Python not found"** — install Python 3.10+ from python.org and check
  "Add python.exe to PATH" during install.
- **Dashboard shows 401 / login loop** — the token in the console differs
  from what you pasted (each `python main.py` run regenerates it unless
  `CYBER_DASHBOARD_TOKEN` is set in `.env`). Copy the token from the
  terminal that's currently running.
- **Port already in use** — change `CYBER_PORT` in `.env`.
- **"No input devices detected" / recording is silent** — check Windows
  Settings → Privacy & security → Microphone, and that the correct
  device is set as default. `python -m app.voice.cli_test` prints all
  detected device indexes; set `MIC_DEVICE_INDEX` in `.env` to pick one.
- **First voice test is slow** — the Whisper model downloads and loads
  into memory on first use only; subsequent tests are fast.
- **TTS produces no sound** — confirm Windows output volume/device, and
  that `pyttsx3` initialized without error in `logs/cyber-ai.log`.
- **"No female voice could be detected on this system"** — your Windows
  install genuinely has no female voice in its SAPI voice list. Run
  `python -m app.voice.cli_test --list-voices` to see everything that
  was found (the error message itself also lists them); add a female
  English voice via Windows Settings → Time & Language → Speech →
  Manage voices, then re-run. Or set `VOICE_GENDER=any`/`male` in
  `.env` if you don't want the female preference enforced.
- **"Error opening InputStream: Invalid device [PaErrorCode -9996]"** —
  fixed as of this patch: the pipeline now probes each device's actual
  supported samplerate/channels (via `sounddevice.check_input_settings`)
  instead of assuming 16kHz/mono always works, and resamples afterwards
  if needed. `logs/cyber-ai.log` will show which samplerate/channels
  were actually selected for your device.

## Development method

This project is built in 14 phases (see PHASES.md). After each phase: run
it, test it, fix anything broken, report what's done, then move to the
next phase — never all at once.

## Adding plugins (future work, beyond this 14-phase roadmap)

Future integrations (a real YouTube Data API client, real social
platform adapters, GitHub, etc.) will live under `plugins/<name>/` and
register their own tools with the orchestrator rather than being wired
into `main.py` directly.
