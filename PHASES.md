# CYBER AI — Phase Tracker

| # | Phase | Status |
|---|---|---|
| 1 | Project foundation + dashboard + configuration | ✅ Done |
| 2 | Voice input/output (STT/TTS pipeline) | ✅ Done |
| 3 | Wake-word detection ("Hey Cyber" / "Hello Cyber") | ✅ Done |
| 4 | AI command orchestrator + tool registry | ✅ Done — this build (6 safe commands) |
| 5 | Windows control (apps, files, power, system info) | ✅ Done — this build (SAFE/LOW_RISK apps + read-only status only; power actions deferred) |
| 6 | Browser automation (Playwright) | ✅ Done — this build (open/close/navigate/search/read/scroll/info; navigation strictly allowlisted; no click/type/form-submit) |
| 7 | File management | ✅ Done (create/create-folder/list/read/move within approved folders; no delete) |
| 8 | Coding assistant (VS Code, git, builds) | ✅ Done (VS Code/git status/git pull/tests/build within `PROJECTS_ROOT`; no git add/commit/push) |
| 9 | YouTube module | ✅ Done (shared episode workflow foundation + readiness/metadata prep; provider boundary, no real API client) |
| 10 | Social media workflow modules | ✅ Done (per-platform draft/prepare + local desktop notifications; provider boundary, no real adapters) |
| 11 | Memory system | ✅ Done (local key-value remember/recall/forget/list; no secrets stored) |
| 12 | Security + permissions enforcement | ✅ Done (real confirmation gate in `execute_command()`; no command wired above LOW_RISK) |
| 13 | Startup + packaging | ✅ Done (`main.py --check`/`--version`, real preflight diagnostics) |
| 14 | Testing + documentation | ✅ Done (full registry/config/permission consistency audit; this doc pass) |

Phases 1-14 above are the original roadmap and are all complete. Below
is a new, separate extension — **CYBER SINGH EPISODE PRODUCTION
AUTOMATION, Phases 15-25** — automating the actual episode production
pipeline (story → scenes → images → videos → edit → publish). Each
phase is implemented and verified one at a time, same protocol as
Phases 1-14.

| # | Phase | Status |
|---|---|---|
| 15 | Episode Studio (per-episode local workspace) | ✅ Done (`app/core/episode_studio.py`; 8-folder workspace tree per episode, built on Phase 9's existing Episode record, no metadata duplication) |
| 16 | AI Story Engine | ✅ Done (`app/story/tools.py`; `AIStoryProvider`/`NullAIStoryProvider` provider boundary, wired to voice as LOW_RISK since it can never fake success) |
| 17 | Image Generation | ✅ Done (`app/image/tools.py` + `app/image/references.py`; real `ImageGenerator`/`NullImageGenerator` boundary, prompt built from the real Cyber Singh reference library + real scene data, plugs into Phase 25's existing "image_generation" stage with no Command Center redesign) |
| 18 | Image Quality Control | ✅ Done (`app/image/qc.py`; deterministic local checks on actual generated images — file exists, readable, valid format, dimensions without PIL, minimum size, path confinement, format integrity, not-placeholder; honest NOT_IMPLEMENTED for visual/AI checks; plugs into Command Center `image_qc` stage; accepts Punjabi/Hinglish and English phrases) |
| 19 | Video Generation | ✅ Done (`app/video/tools.py`; `VideoGenerator`/`NullVideoGenerator` boundary, QC image gating, Cyber Singh motion prompts, pure Python container sniffing and duration extraction, Episode Studio `videos/` output; plugs into Command Center `video_generation` stage) |
| 20 | Video Quality Control | ✅ Done (`app/video/qc.py`; deterministic local QC checks on actual scene videos — file exists, readable, non-zero size, min size, valid container signature [MP4/WEBM/AVI], stream verification, resolution [256-16384], duration > 0, fps where available, workspace confinement, source image relationship, script duration match; honest NOT_IMPLEMENTED for visual AI checks; Command Center `video_qc` stage; accepts Punjabi/Hinglish and English phrases) |
| 21 | DaVinci Resolve Pipeline & Edit Automation | ✅ Done (`app/davinci/adapter.py`, `app/davinci/tools.py`; safe non-destructive timeline integration, strict scene numerical ordering, video QC gating, audio track placement [narration/music/sfx], fail-closed honest reporting, EpisodeState.DAVINCI_EDIT_READY on success only) |
| 22 | Thumbnail + Metadata | ✅ Done (`app/thumbnail/tools.py` reuses Phase 17's exact image-generation provider boundary for thumbnails, with existing-thumbnail protection and a technical-vs-visual QC split; `app/metadata/tools.py` deterministically composes title/description/caption/hashtags from real story data, no AI provider needed; both plug into Phase 25's existing Command Center stage table with no redesign) |
| 23 | Publishing Center | ✅ Done (`app/publishing/tools.py` unifies YouTube + 4 social platforms behind Phase 9/10's existing provider boundaries, unchanged; `app/publishing/approval.py` implements a CRITICAL SECURITY AMENDMENT — "Approve Episode `<N>` `<platform>` publish" only ever resolves a REAL, exact-matching (episode + platform + action) pending confirmation through the existing, unmodified Phase 12 mechanism; never creates, infers, or bypasses one) |
| 24 | Approval + Safety System | ✅ Done (`app/approval/tools.py`; read-only approval preview, `Episode.visibility` [default "private", explicit-only], and a new cancel command, all reusing Phase 12's confirmation mechanism and Phase 23's exact-match `pending_matches_publish_request()` validator — widened in place to accept a platform-less bare "approve", never duplicated) |
| 25 | End-to-End Cyber Singh Automation (CYBER SINGH COMMAND CENTER) | ✅ Done — implemented ahead of Phases 17-24 as an orchestration shell, by explicit instruction (`app/command_center/`; natural-language English + Punjabi/Hinglish stage dispatch and full-pipeline orchestration over the existing `EpisodeState`; each of Phases 17-24 plugs into the existing stage table when built, no redesign needed) |

Phases 1-26 above are the complete, numbered roadmap. Below that is one
further, deliberately UN-numbered addition — a **Real-World JARVIS
Control Layer** built entirely on top of Phases 1-26's existing
architecture (not "Phase 27": the request that introduced it explicitly
said not to number it as one). It adds verified DaVinci Resolve
launching, a couple of safe folder/site "kholo" phrasings, and a real
"is `<app>` running" check — see its own write-up in
[CURRENT_STATE.md](./CURRENT_STATE.md)'s Verification Status section
for the full detail.

Detailed, continuously-updated verification write-ups for Phases 7-26
(all except 25, which is documented above the table since it was
implemented ahead of the others) — exact test counts, what was
live-verified vs. only unit-tested, and the full file-changed list for
each — live in [CURRENT_STATE.md](./CURRENT_STATE.md)'s Verification
Status section rather than being duplicated here as narrative "what was
built" entries
the way Phases 1-6 are below.

## Phase 1 — what was built

- Full modular folder structure under `app/` (14 independent modules,
  stubs for everything beyond Phase 1).
- `app/core/config.py` — `.env`-driven settings, safe defaults, redacted
  display for the dashboard.
- `app/core/logging_setup.py` — rotating file + console logging with
  automatic secret redaction.
- `app/core/database.py` — SQLite schema for activity log, audit log, and
  a key/value memory table (used from Phase 11 on).
- `app/core/system_status.py` — CPU/RAM/disk/battery/network via `psutil`
  (Level 0 / SAFE, read-only).
- `app/security/permissions.py` — the four-level permission model
  (`SAFE / LOW_RISK / CONFIRM_REQUIRED / HIGH_RISK`) every future tool
  will declare against.
- `app/dashboard/server.py` + `app/dashboard/static/index.html` — the
  local, token-authenticated FastAPI dashboard: AI status orb, mic/wake
  word indicators (currently OFF — nothing to turn on yet), live system
  stats, config overview, activity log with clear button, and a
  (currently inert) emergency-stop button wired up for real in Phase 12.
- `tests/test_phase1.py` — 7 tests covering config, database, system
  status, permission ordering, and dashboard auth (public health check
  vs. token-gated `/api/status`).
- `scripts/setup.ps1` — one-command Windows setup (venv, deps, `.env`).

## What Phase 1 deliberately does NOT do

- No microphone access, no wake word, no AI calls, no browser control, no
  file operations, no system commands. The dashboard is read-only status
  + activity log. This is intentional — Phase 1 is the skeleton the rest
  of the system hangs off, and there is nothing here that needs a
  confirmation dialog yet because nothing here can change anything.

## Phase 2 — patch: 30-second minimum listening window

The CLI recorded for only 5 seconds by default — too short for a real
spoken command. Changed:

- `app/core/config.py`: new `VOICE_LISTEN_SECONDS` setting (default 30,
  `MIN_VOICE_LISTEN_SECONDS = 30.0`). Any configured value below 30 is
  clamped up to 30 (not rejected/crashed on); values above 30 (60, 120,
  ...) are used as-is. The old `VOICE_RECORD_SECONDS` name still works
  as a fallback, also subject to the same 30s floor.
- `app/voice/microphone.py`: `record_audio()` still makes exactly **one**
  continuous `sd.rec()` call sized for the full configured duration —
  not several short recordings back to back. A new `on_progress`
  callback fires periodically (default every second) while that single
  recording is in flight, purely to report elapsed/remaining time; it
  never stops or restarts the recording itself.
- `app/voice/state.py` / `pipeline.py`: the shared voice state now
  always tracks `listen_elapsed` / `listen_remaining` / `listen_total`
  during a recording, regardless of whether the caller supplies its own
  `on_progress` — so the dashboard's countdown works automatically.
- `python -m app.voice.cli_test` prints a live `Listening... Ns
  remaining` countdown on one line; the dashboard's Test Voice panel
  shows the same countdown (polling every 700ms) while `ai_status` is
  `LISTENING`.
- Verified the "one continuous recording, not several short ones" claim
  directly: a fake `sounddevice.rec` records how many times it's called
  and with what frame count — confirmed exactly one call sized at
  `duration × samplerate`.
- 14 new tests: default-is-30, never-defaults-to-5, 60s and 120s configs
  accepted, sub-30 values clamped (including 0, negative, and garbage
  input), the legacy env var name, the pipeline picking up the
  configured default, the single-recording-call guarantee, and the
  progress callback's behavior (reports 0→total, is a no-op without a
  callback, and a broken callback can't crash a recording). 57/57 tests
  passing overall.

## Phase 2 — patch: device capability detection (fixes PaErrorCode -9996)

Recording from a real Windows microphone (device 22, a Realtek input)
failed with `Error opening InputStream: Invalid device [PaErrorCode
-9996]`, even though the device was correctly selected. Root cause:
`record_audio` hard-coded `samplerate=16000, channels=1` into
`sounddevice.rec()` and just assumed every device supports opening a
stream at that exact configuration — many Windows devices only expose
their native rate (commonly 44100Hz or 48000Hz) and refuse anything
else at the point the stream is *opened*, which is a capability
mismatch, not a wrong device index. Fixed in `app/voice/microphone.py`:

- `find_compatible_config(device_index)` — queries the device via
  `sounddevice.query_devices()` (max input channels, default
  samplerate), then probes an ordered list of (samplerate, channels)
  candidates with `sounddevice.check_input_settings()` — 16kHz/mono
  first (no resampling needed if it works), then the device's own
  default samplerate, then common rates (44100/48000/32000/8000), each
  at mono first and 2-channel as a fallback if mono itself is rejected.
  Returns the first combination that's actually accepted.
- `record_audio()` now records at whatever config
  `find_compatible_config` found, then calls `resample_audio()` to
  convert to 16kHz mono afterwards if needed — faster-whisper always
  receives consistent 16kHz mono audio regardless of what the device
  natively supports.
- `resample_audio()` uses `scipy.signal.resample_poly` (proper
  anti-aliased polyphase resampling) when available, with a plain
  linear-interpolation fallback if scipy isn't installed, so voice
  capture doesn't hard-fail over a missing optional dependency.
- A device with zero input channels (e.g. accidentally selecting an
  output device) is rejected immediately with a clear message rather
  than attempting to probe configs.
- Every failure path — no input channels, no compatible config found,
  or the actual `sd.rec()` call still failing — now names the selected
  device and lists the other detected input devices as suggestions,
  instead of a bare PortAudio error code.
- 9 new tests using a fake `sounddevice` module injected into
  `sys.modules` (this cloud sandbox has no real audio hardware/PortAudio
  at all, so tests can't rely on the real library): capability
  detection, an incompatible-16kHz-but-working-native-rate device (the
  exact reported scenario), mono-unsupported-falls-back-to-stereo,
  an output-only device, and no-compatible-config-found. 43/43 tests
  passing overall.

**I could not independently verify device 22 records successfully on
your actual Windows hardware** — this session has no shell access to
your laptop, only a file bridge and on-screen mouse/keyboard control
(and Terminal windows are click-only there, not typeable). The fix is
verified by unit tests simulating the exact failure and by re-running
the full suite, but the real hardware test still needs to run on your
machine; see the command below.

## Phase 2 — patch: interactive microphone selection

The CLI originally listed input devices then recorded immediately
without asking which one to use, so typing a device name into the
prompt-less terminal got interpreted as a PowerShell command. Fixed:

- `app/voice/microphone.py` gained `resolve_device_index(interactive)`
  and `_prompt_for_device()`. Order of precedence: `VOICE_INPUT_DEVICE`
  in `.env` (if it names a currently-detected device) → interactive
  "Enter microphone device number:" prompt (CLI only, re-prompts up to 3
  times on anything that isn't one of the listed numbers, including a
  device name) → system default microphone.
- `python -m app.voice.cli_test` now shows the device list, asks for a
  number, prints the selected microphone's name before recording, and
  passes that device straight into `sounddevice`.
- The dashboard's `POST /api/voice/test` resolves non-interactively
  (never prompts — a web request can't block on stdin): uses
  `VOICE_INPUT_DEVICE` if valid, otherwise the system default.
- `.env.example`: `VOICE_INPUT_DEVICE=` replaces `MIC_DEVICE_INDEX` as
  the documented setting (the old name still works as a fallback so
  nothing already configured breaks).
- Also fixed in passing: `python -m app.voice.cli_test` run on its own
  (without the dashboard ever having started) crashed with
  `sqlite3.OperationalError: no such table: activity_log`, because only
  the dashboard's startup created the database. The CLI now calls
  `init_db()` itself.
- `tests/test_phase2.py`: 12 new tests, including the exact reported
  scenario (typing the device's name instead of its number) and
  confirming an unattended `VOICE_INPUT_DEVICE` skips the prompt
  entirely. 34/34 tests passing.

## Phase 2 — patch: female TTS voice by default

The voice test worked end to end, but nothing about voice *selection*
existed — `LocalPyttsx3TTS` only applied a voice if `TTS_VOICE` was
explicitly set (it wasn't, by default), so pyttsx3 just used whatever
voice Windows SAPI happened to default to, and `EdgeTTS` hard-coded a
male voice (`en-US-GuyNeural`) as its fallback. Fixed:

- `app/core/config.py`: three new `.env`-backed settings —
  `VOICE_GENDER` (default `"female"`), `VOICE_LANGUAGE` (default
  `"en-IN"`), `VOICE_VOLUME` (default `1.0`, clamped to 0.0-1.0). Also:
  `TTS_RATE` now accepts `VOICE_RATE` as a fallback name (same
  legacy-fallback pattern used for `VOICE_LISTEN_SECONDS`/
  `VOICE_INPUT_DEVICE`), so either spelling works.
- `app/voice/tts.py`:
  - `list_local_voices()` enumerates every voice pyttsx3/Windows SAPI
    can see at runtime (`engine.getProperty("voices")`) — nothing is
    hard-coded to a specific voice ID.
  - Gender is detected per voice using SAPI's own `.gender` property
    first (when present), falling back to matching the voice's
    name/id against known Windows/SAPI voice names (`Zira`, `Hazel`,
    `Heera`, ... vs `David`, `Mark`, `Ravi`, ...), since SAPI's gender
    metadata is frequently blank in practice.
  - `_select_local_voice()` picks, in order: a voice matching both the
    requested gender AND `VOICE_LANGUAGE` (e.g. a female `en-IN`
    voice like "Heera") → any English voice matching the requested
    gender → any voice matching the requested gender at all. If
    `VOICE_GENDER=female` and truly no female voice exists on the
    system, `LocalPyttsx3TTS.speak()` raises `TextToSpeechError`
    listing every voice that *was* detected (name + our gender guess
    for each) instead of silently falling back to a male/random voice.
  - An explicit `TTS_VOICE` still always wins over auto-detection,
    unchanged from before this patch — set it only if you want to pin
    one specific voice yourself.
  - `EdgeTTS`'s default voice is now selected from a small curated
    table of known female neural voices keyed by locale
    (`en-IN` → `en-IN-NeerjaNeural`, `en-US` → `en-US-JennyNeural`,
    `en-GB` → `en-GB-SoniaNeural`, `en-AU` → `en-AU-NatashaNeural`),
    falling back to `en-US-JennyNeural` for any other/unknown locale.
    `VOICE_GENDER=male` restores the previous `en-US-GuyNeural`
    default for anyone who wants it back.
- `python -m app.voice.cli_test --list-voices` — new CLI mode that
  prints every detected local voice with its guessed gender and
  whether it matches `VOICE_LANGUAGE`, plus which one CYBER AI will
  actually speak with given the current `.env` settings (or the same
  "no female voice detected" report the real voice test would give).
- `.env.example`: documented `VOICE_GENDER`, `VOICE_LANGUAGE`,
  `VOICE_VOLUME`, and clarified `TTS_VOICE` as an explicit override
  rather than the primary way to pick a voice.
- 17 new tests: gender detection from the `.gender` property and from
  name heuristics, `list_local_voices()` reporting shape, selection
  preferring en-IN female → falling back to any English female →
  raising a clear listed error when no female voice exists at all,
  the `TTS_VOICE` override still taking priority, `VOICE_GENDER=any`
  never raising, `EdgeTTS`'s locale-keyed female defaults and its
  male-gender legacy fallback, and the new config settings/fallback
  parsing (`VOICE_RATE`, `VOICE_VOLUME` clamping, defaults). All
  tests use a fake `pyttsx3` module injected into `sys.modules` (the
  same technique used for `sounddevice`), since this sandbox has no
  real Windows SAPI. 74/74 tests passing overall.

Did not touch: `app/voice/microphone.py` (recording/device-capability/
resampling logic) or the 30-second minimum listening duration in
`app/voice/pipeline.py`/`app/core/config.py` — both are unchanged by
this patch, per explicit instruction.

**I could not listen to the actual selected voice myself** — this
session still has no audio output access to your Windows laptop, only
the file bridge and click-only computer-use. The voice-selection logic
itself is verified by the 17 new unit tests simulating exactly the
"multiple voices installed, pick the female en-IN one" and "only male
voices installed, report them clearly" scenarios; whether "Heera" (or
whichever female voice Windows has) actually sounds good to you still
needs your ears. See the commands below.

## Phase 2 — what was built

Pipeline: **microphone → speech-to-text → (fixed test response) →
text-to-speech**, plus dashboard/CLI ways to exercise it. No wake word
and no real command understanding yet — those are Phases 3 and 4.

- `app/voice/microphone.py` — records mono 16kHz audio via `sounddevice`
  (prebuilt Windows wheels, no compiler needed). Detects silence and
  raises a specific, honest error instead of pretending it heard speech.
- `app/voice/stt.py` — `LocalWhisperSTT` using `faster-whisper` (CPU,
  int8, model size configurable via `STT_MODEL_SIZE`). Fully offline, no
  API key. Language auto-detects per utterance by default, which is the
  practical choice for mixed Hinglish/English speech — a fixed language
  can be forced via `STT_LANGUAGE` if auto-detect proves inconsistent for
  your voice/accent.
- `app/voice/tts.py` — two providers, both keyless: `local` (`pyttsx3` /
  Windows SAPI, offline, standard robotic quality) and `edge` (Microsoft
  Edge neural voices via `edge-tts`, meaningfully better quality, free,
  no key, but needs internet per utterance). Default is `local`; switch
  `TTS_PROVIDER=edge` in `.env` once you've `pip install edge-tts
  playsound==1.2.2`.
- `app/voice/pipeline.py` — orchestrates one record→transcribe→speak
  cycle, logs every stage to the activity log, and turns every failure
  mode (no mic, silence, model load failure, playback failure) into a
  specific caught error rather than a crash or a false "success".
  Providers are injected as arguments specifically so this is unit
  testable without real hardware or models.
- `app/voice/state.py` — thread-safe `VoiceState` (`STANDBY / LISTENING /
  THINKING / SPEAKING / ERROR`) that the dashboard polls, matching the
  AI-core states from the master spec (Phase-4/12 will add the
  remaining ones like `EXECUTING`).
- Dashboard: `/api/status` now reports the real voice state and mic
  activity instead of hardcoded `OFF`; a new "TEST VOICE" button on the
  dashboard triggers a real record→transcribe→speak cycle through
  `POST /api/voice/test` (runs on the server's mic/speakers, not the
  browser's — no browser mic permission needed); `GET /api/voice/devices`
  lists input devices for troubleshooting.
- `app/voice/cli_test.py` — `python -m app.voice.cli_test`, a
  no-dashboard-needed manual test straight from the terminal.
- `tests/test_phase2.py` — 15 tests covering state transitions and every
  pipeline failure mode via injected fakes (no real mic/model required),
  plus the new dashboard endpoints.

No changes were made to any Phase 1 file's behavior — only additive
fields (`app/core/config.py` gained new `.env`-backed settings with safe
defaults) and the two `/api/status` fields that were explicitly marked
"wired up in Phase 2" already.

## Phase 3 — what was built

Goal: CYBER AI must not continuously process everything it hears as a
command. It now stays in **STANDBY**, listening only for the wake
phrase ("Hey Cyber" / "Hello Cyber"), and only opens the full Phase 2
command pipeline once that phrase is heard.

Architecture — inspected and reused rather than duplicated:
- **State**: reuses `app.voice.state.VoiceState` unchanged (STANDBY /
  LISTENING / THINKING="PROCESSING" / SPEAKING / ERROR — no new states
  needed, since a detected wake word simply drives the existing Phase 2
  state machine through one full cycle). A new, separate
  `app/voice/wake_state.py` (`WakeWordStateHolder` / `wake_word_state`)
  tracks whether the *listener itself* is on — a different question
  from what CYBER AI is doing right now — mirroring the existing
  `VoiceStateHolder` pattern exactly (thread-safe, one lock, a
  `snapshot()` dict for the dashboard to poll).
- **Microphone/STT**: the wake-word engine's default implementation
  (`app/voice/wakeword.py::WhisperWakeWordProvider`) calls
  `app.voice.microphone.record_audio()` and
  `app.voice.stt.get_stt_provider()` directly — the exact same
  functions Phase 2 uses for real commands — just with a short
  `WAKE_WORD_CHUNK_SECONDS` (default 3s) instead of the 30s minimum
  command window. Nothing in `microphone.py` was touched.
- **Pipeline**: `app/voice/wake_service.py::run_wake_loop_iteration`
  calls `app.voice.pipeline.run_voice_test()` completely unmodified
  once a wake word is heard — the same function the dashboard's TEST
  VOICE button and CLI already used. Phase 2's 30-second minimum
  listening window for the actual command is therefore untouched.
- **New files**:
  - `app/voice/wakeword.py` — `WakeWordProvider` ABC, `phrase_detected()`
    (case/punctuation-tolerant substring matching against the
    configured wake phrases), `WhisperWakeWordProvider` (default —
    reuses Phase 2's local faster-whisper STT to spot the phrase in
    short chunks, fully offline, no extra API key or trained model
    file), and `PorcupineWakeWordProvider` (optional — Picovoice
    Porcupine, needs a free `WAKE_WORD_ACCESS_KEY` *and* a custom
    "Hey Cyber" keyword file trained at console.picovoice.ai, since
    that phrase isn't one of Porcupine's built-ins; scaffolded and
    selectable but not the default for exactly that reason). Both
    `pvporcupine` and the STT stack are imported lazily inside methods,
    never at module load, so a missing optional dependency can't
    prevent the dashboard from booting.
  - `app/voice/wake_state.py` — `WakeWordStateHolder` / `wake_word_state`.
  - `app/voice/wake_service.py` — `run_wake_loop_iteration()` (the
    testable core: if not in STANDBY, do nothing; else listen once;
    if heard, run one full Phase 2 command cycle) and `WakeWordService`
    (owns the background thread; `start()`/`stop()` are idempotent and
    non-blocking, called from the dashboard's lifespan and its new
    `/api/wakeword/*` endpoints). A persistent failure (e.g. no
    microphone at all) backs off to a slower retry/log rate than a
    normal "didn't hear it this time" check, so a broken mic doesn't
    spin the loop or flood the logs.
  - `app/voice/wakeword_cli.py` — `python -m app.voice.wakeword_cli`,
    a no-dashboard-needed terminal test loop.
- **Dashboard** (`app/dashboard/server.py`): the wake-word listener
  starts automatically on boot if `WAKE_WORD_AUTOSTART=true` (default)
  — failures (no mic, missing optional dependency) are logged, never
  fatal to the dashboard itself, per requirement #10. New endpoints
  `POST /api/wakeword/start` / `POST /api/wakeword/stop` (both
  idempotent, token-gated, 422 with a clear message on a real failure
  like a missing Porcupine key). `GET /api/status`'s `wake_word` field
  is now real (`"ON"`/`"OFF"`, previously hardcoded `"OFF"`), plus a
  new `wake` object (`enabled`, `engine`, `last_detected_at`,
  `last_error`) and a `microphone` field that also reports `"ACTIVE"`
  while the wake-word listener is idly checking chunks in STANDBY
  (requirement #2 — the mic stays available/in-use for wake-word
  checking even when no command is being captured).
- **Dashboard UI** (`app/dashboard/static/index.html`): a new "WAKE
  WORD (PHASE 3)" panel with a START/STOP toggle button and live status
  text (engine, last detection time, last error); the existing WAKE
  WORD badge in the AI-core card now reflects the real `ON`/`OFF` state
  instead of always showing OFF.
- **Config** (`app/core/config.py`): `WAKE_WORD_ENGINE` default changed
  from the inert placeholder `"porcupine"` to the now-working
  `"whisper"`; `WAKE_PHRASE` default changed from the placeholder
  `"cyber wake up"` to `"hey cyber,hello cyber"` (comma-separated, so
  either phrase triggers). New settings: `WAKE_WORD_KEYWORD_PATH`
  (Porcupine's custom keyword file), `WAKE_WORD_CHUNK_SECONDS` (default
  3, floored at 1), `WAKE_WORD_AUTOSTART` (default true).
- 37 new tests in `tests/test_phase3.py`: wake-phrase matching
  (case/punctuation tolerance, non-matches), `WhisperWakeWordProvider`
  detecting/not-detecting/treating silence as normal/propagating a real
  mic failure/using the short chunk duration rather than the 30s
  command window, the provider factory and its config defaults, the
  Porcupine provider's clear missing-key/missing-keyword-file errors,
  `run_wake_loop_iteration`'s full state machine (skips when not in
  STANDBY -- the literal "must not continuously process commands"
  requirement -- runs the command cycle on detection, no-ops when not
  detected, survives a `VoiceError`), the background service's
  start/stop lifecycle, idempotent start, a failed start reporting a
  clear error, and the dashboard's `/api/wakeword/start`+`/stop`
  endpoints (auth, toggling `/api/status`'s `wake_word` field, 422 on a
  real provider failure). All use injected fakes (fake providers, fake
  record/STT functions) — no real microphone/models/hardware needed.
  **111/111 tests passing overall** (74 from Phase 1-2 + 37 new).

Did not start: Phase 4 command understanding — the wake word still
hands off to Phase 2's fixed test-response pipeline
(`_build_test_response` in `app/voice/pipeline.py`), unchanged.

**I could not verify on your real Windows hardware that the wake word
is detected reliably in practice** — same standing limitation as every
prior phase (no shell/audio access to your laptop from this session).
The state-machine logic (only listens in STANDBY, hands off correctly,
returns to STANDBY, never processes non-wake-word speech as a command)
is verified by the 37 unit tests above using fakes; whether "Hey Cyber"
is picked up reliably by the default whisper-chunk engine in your actual
room/mic setup — and whether 3-second chunks are long enough for how
you say the phrase — needs your ears and mic. If it's inconsistent,
try increasing `WAKE_WORD_CHUNK_SECONDS` in `.env`, or switch to the
Porcupine engine for a purpose-built (if more setup-heavy) alternative.

## Phase 2 — patch: 10-second minimum listening window (lowered from 30s)

After real-hardware verification of Phase 3, the command-capture window
was shortened: the 30-second floor from the earlier "30-second minimum
listening window" patch above is now a **10-second** floor. This
supersedes that patch's numbers — everywhere this file or the README
said "30 seconds" for `VOICE_LISTEN_SECONDS`, the current value is 10.

- `app/core/config.py`: `MIN_VOICE_LISTEN_SECONDS` changed from `30.0`
  to `10.0`. `_parse_listen_seconds()` (used by both
  `VOICE_LISTEN_SECONDS` and the legacy `VOICE_RECORD_SECONDS`
  fallback — the same function, so both are subject to the exact same
  floor) is unchanged otherwise: unset/blank still defaults to the
  floor, anything below it is clamped up (not rejected), anything at
  or above it passes through as-is.
- `.env.example`: `VOICE_LISTEN_SECONDS=30` → `VOICE_LISTEN_SECONDS=10`,
  with the comment updated to match.
- Comments referencing the old "30s"/"30-second" command-capture window
  in `app/core/config.py`, `app/voice/pipeline.py`,
  `app/voice/microphone.py`, and `README.md` updated to 10s for
  accuracy — no logic in any of those files changed (they only ever
  read `settings.voice_listen_seconds`, never hard-coded 30).
- **Untouched, exactly as required**: the recording is still ONE
  continuous `sd.rec()` call (unchanged in `microphone.py`); the
  wake-word listener's `WAKE_WORD_CHUNK_SECONDS` (still 3s) and the
  wake phrase (`WAKE_PHRASE`) are untouched; TTS/female-voice settings
  (`VOICE_GENDER`, `VOICE_LANGUAGE`, `VOICE_VOLUME`, `TTS_RATE`) are
  untouched; device selection/capability-detection/resampling logic is
  untouched; Phase 4 was not started.
- `tests/test_phase2.py`: every test that asserted the specific value
  `30.0` as the default/floor now asserts `10.0` instead (renamed
  accordingly, e.g. `test_voice_listen_seconds_defaults_to_10`), and
  `test_voice_listen_seconds_below_minimum_is_clamped_to_30` was
  rewritten as `..._clamped_to_10` (a configured value that used to be
  *below* the old 30s floor — like `10` itself — is no longer below
  the new 10s floor, so the clamped-from value had to change too, to
  something genuinely below 10, e.g. `5`). Added 3 new tests:
  configured `30` still works exactly like `60`/`120` did before
  (explicitly, since 30 used to be a special/default value and now
  isn't), the floor value itself (`10`) passes through unclamped
  (guards against an off-by-one on the `>=` vs `>` comparison), and
  the legacy `VOICE_RECORD_SECONDS` fallback is subject to the exact
  same 10s floor as the current name (not a separate, looser check).
  Tests that used an explicit/arbitrary duration unrelated to the
  config default (e.g. `record_audio(30.0, ...)`'s one-continuous-call
  test) were left as-is — they were never testing the 30s default in
  the first place, just generic single-recording behavior at whatever
  duration is passed in.
- **116/116 tests passing overall** (113 from before this patch + 3 new).

I could not verify on real hardware that 10 seconds is comfortable for
a real spoken command on your setup — you've already confirmed the
mic/STT/TTS pipeline itself works, so this change is a pure
configuration-floor adjustment with no new hardware-dependent behavior
to verify; if 10 seconds proves too short in practice, raise
`VOICE_LISTEN_SECONDS` in `.env` (e.g. back to 20 or 30) — no code
change needed, it's fully configurable.

## Phase 4 — what was built

Goal: replace Phase 2's fixed "Voice pipeline test successful. I heard:
..." acknowledgement with real command understanding — but strictly
allowlisted, so voice input can never reach a shell, PowerShell, or
`os.system` call.

Architecture — inspected Phase 1-3 first, reused rather than duplicated:
- The wake word → command capture → TTS flow is completely unchanged:
  `app/voice/wake_service.py` still hands off to
  `app.voice.pipeline.run_voice_test()` exactly as it did in Phase 3,
  still using the 10-second `VOICE_LISTEN_SECONDS` window, the
  "whisper" wake-word engine, and whatever `WAKE_PHRASE` is configured
  (untouched — still whatever you have set, e.g. "cyber wake up").
  Nothing in `app/voice/wakeword.py`, `wake_service.py`, or
  `microphone.py` changed.
- **The only change to `app/voice/pipeline.py`**: the private
  `_build_test_response(transcript)` (a fixed string) was replaced with
  `_build_response(transcript, command_context=None)`, which calls the
  new orchestrator instead. Same call site, same signature shape, same
  "always returns a plain string, never raises" contract — the empty-
  transcript message ("I didn't catch any words...") is byte-for-byte
  unchanged. `run_voice_test()` gained one new optional kwarg,
  `command_context`, purely for dependency injection in tests — the
  real (dashboard/CLI/wake-word) call sites don't pass it, so they get
  the real, production `CommandContext` automatically.
- **New: `app/ai/commands.py`** — the explicit, allowlisted command
  registry required by this phase. `Command` (name, `PermissionLevel`
  from the existing `app/security/permissions.py` model, a compiled
  regex pattern, a handler function) and `CommandContext` (a small
  dataclass of injectable callables: `open_application`, `open_url`,
  `open_folder`, `downloads_path`, `get_system_status`, `now` — mirrors
  the `record_fn`/`stt_provider`/`tts_provider` injection pattern
  already used everywhere in `app/voice/*`). `COMMAND_REGISTRY` is an
  ordered list — first match wins — currently covering exactly the six
  requested commands:
  1. **"open Chrome"** → `open_chrome` (SAFE)
  2. **"open YouTube"** → `open_youtube` (LOW_RISK) — opens
     youtube.com in the default browser
  3. **"open Downloads"** → `open_downloads` (LOW_RISK) — opens the
     user's Downloads folder in Explorer
  4. **"open `<website>`"** (e.g. "open wikipedia.org") → `open_url`
     (LOW_RISK) — generic URL opener, checked *after* the three named
     commands above so "open chrome" can never fall through to it
  5. **"what's the time" / "tell me the current time"** → `tell_time`
     (SAFE)
  6. **"system status"** → `system_status` (SAFE) — speaks CPU/RAM/
     disk/battery, reusing `app.core.system_status.get_system_status()`
     unchanged
  Unrecognized speech (and only unrecognized speech — nothing here ever
  falls back to executing raw text) gets a spoken
  `Sorry, I didn't understand that command: "..."` response.
  `app/security/permissions.py`'s `DEFAULT_TOOL_LEVELS` table gained
  two entries (`tell_time`, `open_downloads`) to stay the single source
  of truth for risk levels, as the module's own docstring intends.
- **New: `app/ai/orchestrator.py`** — `find_command()` (walks the
  registry, returns the first match) and `execute_command()` (matches,
  runs the handler, and converts every failure mode — no match, a
  `CommandError` from a handler, or a genuinely unexpected exception —
  into a `CommandResult(ok=False, error=<spoken-friendly message>)`;
  never raises out to the pipeline). `default_context()` builds the
  real, production `CommandContext` backed by the actual launcher
  functions, imported lazily so constructing it has no import-time
  side effects.
- **New: `app/windows/launcher.py`** — the *only* place in the entire
  codebase that actually opens an application, a URL, or a folder from
  a voice command, and the enforcement point for "no arbitrary shell/
  PowerShell execution from voice input":
  - `open_application(name)` looks `name` up in a fixed Python dict,
    `APP_ALLOWLIST` (currently just `"chrome"`), and calls
    `subprocess.Popen(argv, shell=False)` with a **fixed, hard-coded
    argv list** — an unrecognized name (including "powershell", "cmd",
    or an injection attempt like `"rm -rf /"`) is rejected outright by
    the dict lookup and never reaches `subprocess` at all.
  - `open_url(url)` only ever calls the standard library's
    `webbrowser.open()` — never `subprocess`, never a shell — and
    refuses anything that doesn't resolve to an `http://`/`https://`
    URL.
  - `open_folder(path)` uses `os.startfile()` on Windows (a fixed OS
    API call, not a shell command), with `open`/`xdg-open` equivalents
    for macOS/Linux so the module still runs (and is testable) off
    Windows; refuses a path that doesn't exist or isn't a folder.
  - `downloads_path()` returns `Path.home() / "Downloads"` as a plain
    function (fakeable in tests), not a hard-coded string baked into
    `commands.py`.
- 58 new tests in `tests/test_phase4.py` (several parametrized):
  phrase normalization; every command's matching (including that
  "open chrome" is matched by the specific `open_chrome` command, never
  the generic `open_url` one) and non-matching for unrelated/"dangerous
  sounding" speech like "run powershell get-process" (confirms it's
  simply unrecognized, not executed); each handler's behavior via a
  fake `CommandContext` (Chrome, YouTube, Downloads, generic URL, time
  formatting including the no-leading-zero case, system status with and
  without battery); the orchestrator's error handling (unrecognized
  transcript, empty transcript, a handler raising `CommandError`, a
  handler raising an unexpected exception, and a fuzz-style sweep of
  edge-case inputs — empty, whitespace, emoji, a 5000-character string,
  `None` — confirming `execute_command()` never raises); the launcher's
  allowlist rejecting non-allowlisted app names; a **regression test
  that patches `subprocess.Popen` and asserts every call it receives
  has `shell=False` and a list (never string) argv** — the literal "no
  shell execution" guarantee, checked directly rather than just implied
  by the code; `open_url` only ever calling `webbrowser.open`; folder
  validation (missing path, path is a file not a folder) using
  `tmp_path`; and pipeline-level integration tests proving the full
  wake word → 10s capture → command execution → TTS chain end to end
  with fakes (a recognized command reaches TTS with the real response,
  an unrecognized command still speaks a clear error rather than
  crashing, the empty-transcript message is unchanged from Phase 2, and
  a command that fails to execute still results in a spoken error, not
  a crash). Also updated one existing Phase 2 test
  (`test_pipeline_happy_path` in `tests/test_phase2.py`) that asserted
  on the old fixed-echo text — it now asserts on real "open chrome"
  dispatch through a fake `CommandContext`, since the fixed
  acknowledgement it was testing no longer exists by design.
  **174/174 tests passing overall** (116 from before this patch + 58 new).

Did not start: Phase 5 (real Windows control beyond `open_application`/
`open_folder`), Phase 6 (browser automation beyond a plain `open_url`),
or any confirmation-dialog enforcement for `CONFIRM_REQUIRED`/
`HIGH_RISK` tools (Phase 12) — every Phase 4 command is `SAFE` or
`LOW_RISK`, so nothing here needed a confirmation prompt yet, but the
`Command.permission` field is already there for Phase 12 to read.

**I could not verify on your real Windows hardware that saying "Hey
Cyber" (or whatever your configured wake phrase is) followed by "open
Chrome" (etc.) actually launches Chrome, opens the right URL, or reads
back a sensible system status** — same standing limitation as every
prior phase. The command-matching/dispatch/error-handling logic is
verified by the 58 unit tests above using fakes; the six commands'
real-world behavior (does `subprocess.Popen(["chrome"])` actually find
Chrome on your PATH, does `os.startfile()` open Explorer the way you
expect, does the spoken time/status sound right) needs your ears and
your machine. If "open Chrome" doesn't launch anything, check that
`chrome` is genuinely on your Windows PATH, or tell me the real
executable name/path and I'll adjust `_chrome_argv()` in
`app/windows/launcher.py` (still going through the same allowlist
mechanism, not a special case).

## Phase 5 — what was built

Goal: expand Windows app control and add read-only system-status voice
commands, strictly `SAFE`/`LOW_RISK` — no shutdown, restart, sleep, or
any destructive/confirm-required action yet (those wait for Phase 12's
confirmation system).

Architecture — inspected Phase 1-4 first, reused rather than duplicated:
- The wake word → 10s command capture → orchestrator → TTS flow is
  completely unchanged. Nothing in `app/voice/*` or
  `app/ai/orchestrator.py` changed.
- **`app/windows/launcher.py`**: `APP_ALLOWLIST` grew from one entry
  (`chrome`) to seven — `chrome`, `vscode`, `notepad`, `calculator`,
  `file_explorer`, `terminal`, `settings` — each its own small
  `_xxx_argv()` factory function returning a fixed argv list, exactly
  the same pattern `_chrome_argv()` already used. No new execution
  mechanism was introduced: every one of these still goes through the
  existing `open_application()` → `subprocess.Popen(argv, shell=False)`
  path, so the existing "no shell, fixed argv" guarantee (and its
  regression test) automatically covers all seven apps, not just
  Chrome.
  - `vscode` reuses the existing `VSCODE_PATH` setting (`settings.vscode_path`,
    already in `app/core/config.py` since Phase 1, default `"code"`) —
    same "config VALUE, never voice input" pattern as `_chrome_argv()`'s
    use of `settings.default_browser`.
  - `notepad` → `["notepad"]`, `calculator` → `["calc"]`,
    `file_explorer` → `["explorer.exe"]`, `terminal` → `["wt"]`
    (Windows Terminal's registered command). These are Windows system
    executables Windows resolves without an explicit `.exe`/path.
  - `settings` → `["explorer.exe", "ms-settings:"]` — a fixed,
    hard-coded URI handed to `explorer.exe` (which Windows resolves to
    the Settings app), not a shell command and not built from voice
    input in any way; still one `subprocess.Popen(shell=False, argv=list)`
    call like every other allowlist entry.
- **New: `app/ai/commands.py` additions** — six new `Command` entries,
  all `PermissionLevel.SAFE`, inserted before `open_url` in the
  registry (same "specific commands before the generic URL pattern"
  ordering used since Phase 4):
  1. **"open VS Code"** (also matches "open vscode" / "open visual
     studio code") → `open_vscode`
  2. **"open Notepad"** → `open_notepad`
  3. **"open Calculator"** → `open_calculator`
  4. **"open File Explorer"** (also "open explorer") → `open_file_explorer`
  5. **"open Terminal"** (also "open Windows Terminal") → `open_terminal`
  6. **"open Settings"** → `open_settings`
  Plus two new read-only status commands, inserted right after the
  existing `system_status` command:
  7. **"battery status"** (also "battery level"/"battery percentage") →
     `battery_status` — speaks battery percent + plugged-in state, or a
     clear "no battery was detected" on a desktop with no battery
     sensor, reusing `app.core.system_status.get_system_status()`
     unchanged (it already returns a `battery` dict).
  8. **"CPU status" / "RAM status" / "storage status"** (also "memory
     status", "disk status", "resource status") → `resource_status` —
     speaks CPU/RAM/storage usage only, deliberately omitting battery
     (that's what `battery_status` and the existing `system_status` are
     for), same `get_system_status()` call, no new data source.
  Every new handler follows the existing pattern exactly: takes
  `(match, CommandContext)`, calls only the injected callables
  (`ctx.open_application(...)` / `ctx.get_system_status()`), returns a
  plain string, never touches `subprocess`/OS APIs directly.
- **`app/security/permissions.py`**: `DEFAULT_TOOL_LEVELS` gained eight
  new entries (`open_vscode`, `open_notepad`, `open_calculator`,
  `open_file_explorer`, `open_terminal`, `open_settings`,
  `battery_status`, `resource_status`), all `SAFE` — staying the single
  source of truth for risk levels, per the module's own docstring.
- **Wake-phrase default drift fixed** (requested cleanup, not new
  functionality): `app/core/config.py`'s `wake_phrase` field and
  `.env.example`'s `WAKE_PHRASE` line both said `hey cyber,hello cyber`
  as their *fallback default* — stale leftover from Phase 3, before the
  project's actual wake phrase was set to "Cyber wake up" in the real
  `.env`. Your real `.env` was never wrong (`WAKE_PHRASE=cyber wake up`
  already matched spec) and was **not touched** — only the code
  fallback and the example file were corrected to match, so a fresh
  clone/`.env.example` copy now defaults to the right phrase too.
  `README.md`'s wake-word section text was updated to match.
- No changes to `app/voice/*`, `app/dashboard/*`, `app/core/database.py`,
  `app/core/system_status.py`, or any Phase 1-4 test file's assertions —
  Phase 4's 174 tests are expected to keep passing unmodified.
- **New: `tests/test_phase5.py`** — comprehensive tests using the exact
  same fake/injection pattern as `tests/test_phase4.py` (a `FakeContext`
  duck-typing `CommandContext`, `monkeypatch`-ed `subprocess.Popen` for
  the shell-safety regression test, `monkeypatch.setenv`/`delenv` +
  `Settings()` for the config default test): phrase matching for all
  eight new commands (including variants like "open vs code"/"open
  visual studio code"/"open vscode", and that "open settings" doesn't
  false-positive on "open the website settings.example.com"-style
  input); each new handler's behavior via `FakeContext` (correct
  allowlist key passed to `open_application`, correct spoken response
  text, `battery_status` handling both "battery present" and "no
  battery" cases, `resource_status` never mentioning battery even when
  the fake status includes one); permission-level assertions (every new
  command name in `DEFAULT_TOOL_LEVELS` is `SAFE`); `APP_ALLOWLIST`
  contains exactly the seven expected keys; a parametrized version of
  Phase 4's "never uses shell=True" regression test now loops over
  every allowlist key (not just `chrome`), asserting `shell=False` and
  a list argv for all seven; a specific assertion that `settings`'s
  argv is `["explorer.exe", "ms-settings:"]` (the fixed URI, never
  interpolated); the `wake_phrase` default-config test
  (`Settings().wake_phrase == "cyber wake up"` with `WAKE_PHRASE` unset,
  an explicit override still winning); and that none of the eight new
  commands is `CONFIRM_REQUIRED`/`HIGH_RISK` and none matches
  destructive-sounding phrases ("shut down", "restart", "delete",
  "format") — those still fall through to "didn't understand" exactly
  like Phase 4.

**I could not verify on your real Windows hardware that any of the six
new "open X" commands actually launch the right application** — same
standing limitation as every prior phase (no shell/audio access to your
laptop from this session; the file bridge lets me edit and read files,
not run `pytest` or launch apps there myself). In particular:
`terminal` → `["wt"]` assumes Windows Terminal's `wt.exe` app-execution
alias is on your `PATH` (true on a stock, up-to-date Windows 10/11 with
Windows Terminal installed — the modern default); `vscode` uses your
existing `VSCODE_PATH` setting (`"code"` by default) exactly as Phase 1
already documented needing VS Code's `code` CLI on `PATH`; `notepad`,
`calculator` (`calc`), and `file_explorer` (`explorer.exe`) are
core Windows executables that should resolve without any extra setup.
If any of these don't launch, tell me which one and the actual
executable name/path on your machine and I'll adjust that command's
`_xxx_argv()` in `app/windows/launcher.py` — still through the same
allowlist mechanism. The command-matching/dispatch/permission logic
itself is verified by the new unit tests using fakes.

Did not start: Phase 6 (browser automation beyond `open_url`), Phase 7
(file management), or any shutdown/restart/sleep/power command — those
need Phase 12's confirmation enforcement first, per explicit scope for
this phase.

## Phase 5 — patch: Chrome launcher WinError 2 (real-hardware fix)

Real-hardware verification of Phase 5 confirmed "open Chrome" reaches
`app/windows/launcher.py` correctly, but `subprocess.Popen(["chrome"],
shell=False)` failed with `[WinError 2] The system cannot find the file
specified` — "chrome" simply isn't on `PATH` on a stock Windows install
(unlike `notepad`/`calc`/`explorer.exe`, which are). Fixed:

- `app/windows/launcher.py`: new `_resolve_chrome_executable()`,
  deterministic and never voice-derived, checked in order: (1) an
  explicit `CHROME_PATH` from `.env`, if that file exists; (2)
  `DEFAULT_BROWSER` from `.env`, but only if it's an actual existing
  path (the bare word `"chrome"` — its own default — is deliberately
  not treated as a path, since that string is exactly what used to
  fail); (3) the standard system-wide install path under
  `C:\Program Files\Google\Chrome\Application\chrome.exe` (also checks
  the `(x86)` variant); (4) the standard per-user install path under
  the current user's `LOCALAPPDATA` (covers a Chrome install without
  admin rights); (5) falls back to the bare configured name as a last
  resort so non-Windows dev/test environments still get a best-effort
  attempt. `_chrome_argv()` now calls this resolver instead of using
  `settings.default_browser or "chrome"` directly. Every other
  `APP_ALLOWLIST` entry, `open_application()`'s dict-lookup allowlist
  gate, and the `subprocess.Popen(argv, shell=False)` call itself are
  unchanged — this is purely a smarter, still-fixed-argv way of
  choosing what goes into that one-element list.
- `app/core/config.py`: new optional setting `chrome_path` (from
  `.env`'s `CHROME_PATH`, default blank → auto-detect), added to
  `redacted()` for dashboard visibility (`"auto-detect"` when unset,
  not a secret so shown plainly rather than masked).
- `.env.example`: documented `CHROME_PATH` under the Paths section.
- **Untouched, exactly as required**: wake-word logic
  (`app/voice/wakeword*.py`, `wake_service.py`), the 10-second
  `VOICE_LISTEN_SECONDS` command-capture window, TTS
  (`app/voice/tts.py`), and every other command in
  `app/ai/commands.py` (Chrome's own command pattern/handler/response
  text — `"Opening Chrome."` — are also unchanged; only *how* the
  launcher resolves the executable path changed). No shell, `os.system`,
  PowerShell/cmd.exe, or voice-derived path is used anywhere in the fix.
- 10 new tests in `tests/test_phase5.py` (appended, using `tmp_path` +
  `monkeypatch` — no real Chrome install touched, no real subprocess
  call ever actually runs): each resolution tier in isolation (explicit
  `CHROME_PATH` used when the file exists / ignored and falls through
  when it doesn't; `DEFAULT_BROWSER` used only when it's a real
  existing path; the bare word `"chrome"` explicitly proven to NOT be
  treated as a path; the Program Files-style candidate; the
  `LOCALAPPDATA` per-user candidate; the final bare-name fallback);
  `_chrome_argv()` wrapping the resolved path in a single-element list;
  an end-to-end `open_application("chrome")` regression proving the
  resolved absolute path (not the bare string) reaches
  `subprocess.Popen` with `shell=False` and a list argv; and that a
  still-failing launch (simulating the original `WinError 2` even after
  resolution) is still caught and converted to a clean `LaunchError`,
  never an unhandled exception. **246/246 tests passing overall** (236
  from before this patch + 10 new).

I ran the complete suite in this cloud sandbox myself (Linux — no real
Chrome install, no real Windows paths, so `_resolve_chrome_executable()`
exercises its tmp_path-based fake candidates and its final bare-name
fallback, never a real system path, in that environment). **I could not
verify on your real Windows hardware that "open Chrome" now actually
launches Chrome** — that still needs your machine. If `CHROME_PATH` is
left blank and Chrome isn't installed at either standard location this
resolver checks, set `CHROME_PATH` in `.env` to your actual
`chrome.exe` path and it will be used directly, no further code change
needed.

Did not start Phase 6. Scope was strictly this one fix, per explicit
instruction.

## Phase 4/5 — patch: natural-language command matching reliability

Real usage showed CYBER often responded "I didn't understand that
command" for simple, natural phrasings — "Please open Chrome", "Launch
Chrome", "Start Chrome" — even though the equivalent literal "open
Chrome" worked. Root cause: every "open X" command pattern hard-coded
the single literal word "open" as the trigger verb, with no tolerance
for synonyms, and stray punctuation was being deleted outright rather
than replaced with a space, which could glue two words into one
unmatchable token. Fixed, strictly within `app/ai/commands.py` — no
change to `app/ai/orchestrator.py` (its dispatch/error-handling logic
already worked correctly; the transcript just wasn't matching anything
to dispatch), `app/windows/launcher.py`, `app/security/permissions.py`,
wake-word logic, the 10s capture window, or TTS:

- `normalize()`: stray punctuation (comma, exclamation mark, question
  mark, semicolon, ...) is now replaced with a single space instead of
  deleted, so e.g. a Whisper transcript like `"open,chrome"` becomes
  `"open chrome"` instead of the unmatchable `"openchrome"`. Apostrophes
  are the deliberate exception — still deleted with no space, so
  contractions collapse into one word exactly as before (`"what's"` →
  `"whats"`, matching the existing `tell_time` pattern's `"whats the
  time"` alternative unchanged). This does NOT collapse pre-existing
  whitespace runs — multi-space input is untouched, same as before.
- New `_FILLER_RE`: strips a small, fixed set of politeness phrases —
  "please", "kindly", "could you", "can you", "would you", "will you" —
  wherever they appear, so "Can you please launch Chrome" and "Open
  Chrome" normalize to command text that means the same thing. This is
  plain fixed-substring removal, not fuzzy matching.
- Every `open_*` command's pattern (`open_chrome`, `open_youtube`,
  `open_downloads`, `open_vscode`, `open_notepad`, `open_calculator`,
  `open_file_explorer`, `open_terminal`, `open_settings`, and the
  generic `open_url`) now accepts `open`, `launch`, or `start` as
  interchangeable trigger verbs, plus an optional "up" ("open up
  Chrome") and, where grammatically natural, an optional "the"/"my"
  article ("start the calculator", "open my downloads folder"). The
  target word itself (chrome, notepad, vscode, ...) is still matched
  exactly — none of this is fuzzy or typo-tolerant matching of the
  safety-relevant part of the command, per explicit instruction. An
  unrecognized or dangerous-sounding transcript, however politely
  phrased ("could you please shut down the computer", "can you delete
  all my files"), still matches nothing and still falls through to the
  existing "Sorry, I didn't understand that command" response — this
  patch only widens how a *recognized* target may be phrased, never
  what counts as recognized.
- No LLM, no unrestricted fuzzy matching, and no new execution path:
  every matched command still resolves through the exact same
  `Command.handle()` → `CommandContext` → `app/windows/launcher.py`
  allowlist chain as before.
- 43 new tests appended to `tests/test_phase5.py`: `normalize()`'s
  filler-stripping and punctuation-to-space behavior directly (plus a
  regression guard proving the pre-existing whitespace-preserving
  behavior and the apostrophe/contraction behavior are both intact); a
  parametrized sweep of ~27 natural-language variations across every
  affected command ("Please open Chrome", "Can you open Chrome",
  "Launch Chrome", "Start Chrome", "Open up Chrome", "start the
  calculator", "can you open my downloads folder", etc.) each asserted
  to resolve to the correct command name; an end-to-end
  `execute_command()` test proving a polite/synonym phrasing reaches
  the exact same allowlisted app key as the plain phrasing; a
  registry-order regression confirming "launch chrome" still resolves
  to `open_chrome` and never the now-also-launch/start-accepting
  generic `open_url`; and — the key safety check — a parametrized sweep
  proving politely-phrased unknown/dangerous requests ("could you
  please shut down the computer", "would you format the drive",
  "launch a virus") still match nothing. **289/289 tests passing
  overall** (246 from before this patch + 43 new).

I ran the complete suite myself in this cloud sandbox before writing
anything back to your machine. **I could not verify on your real
Windows hardware/microphone that these phrasings are now recognized
correctly from actual spoken audio** — this patch fixes the
text-matching stage only (transcript → command); it can't correct for
what Whisper itself mis-transcribes upstream of that (e.g. hearing
"chrome" as a completely different word). If a specific phrase you
actually say still doesn't match after this patch, tell me the exact
transcript CYBER logs (`logs/cyber-ai.log` records what STT returned)
and I'll extend the relevant pattern.

Did not start Phase 6. Scope was strictly this reliability fix, per
explicit instruction.

## Phase 4/5 — patch: Punjabi/Hinglish command matching

Real-hardware testing (wake word working correctly) found Whisper
sometimes transcribes Punjabi/Hinglish speech in ways the command
registry didn't recognize, giving "No command matched" for simple
requests like "Chrome kholo" or "Time dass". Fixed, strictly within
`app/ai/commands.py` — no change to wake-word detection, microphone
recording, the 10-second capture window, TTS, launcher security, or
`app/security/permissions.py`:

- New fixed constant `_HINGLISH_OPEN_SUFFIX` — a small, deterministic
  alternation (`kholo` / `khol de` / `khol` / `chalao` / `open karo`,
  with an optional leading Punjabi object marker `nu`) appended
  directly after each `open_*` command's own exact target word(s).
  Every `open_*` command's pattern (chrome, youtube, downloads, vscode,
  notepad, calculator, file_explorer, terminal, settings) now matches
  EITHER the existing English verb-first phrasing ("open/launch/start
  Chrome") OR this Punjabi/Hindi object-first phrasing ("Chrome
  kholo", "Chrome khol de", "Chrome chalao", "Chrome open karo",
  "Chrome nu open karo") — both resolve to the exact same command and
  the exact same allowlisted `open_application()` call. Deliberately
  requires the trigger word immediately adjacent to the target (only
  the optional `nu` may sit between them) — "Chrome de baare gal
  karo" ("talk about Chrome") or "Chrome karo" (bare "karo", no
  "open") do NOT match, keeping ordinary Punjabi speech that merely
  mentions an app name from being mistaken for a command.
- `tell_time`'s pattern gained two more fixed alternatives: `time
  dass` ("dass" = Punjabi "tell") and `time ki aa` ("what is the
  time").
- `system_status` and `battery_status` needed **no pattern change at
  all** — both already match as a substring via `.search()` regardless
  of trailing words (the trailing group in `battery_status`'s pattern
  was already optional), so "System status dass" and "Battery kinne
  percent aa" already worked before this patch. Left the regexes
  untouched and added a comment plus a dedicated regression test on
  each, so this stays true if either pattern is ever revisited.
- This is a small, fixed set of known transliterations — deterministic
  alias/normalization, exactly as instructed — not fuzzy or
  typo-tolerant matching, and there is no LLM anywhere in this path.
  The target word itself is always matched exactly.
- 36 new tests appended to `tests/test_phase5.py`: every listed
  Punjabi/Hinglish phrase and mixed phrase ("Please Chrome kholo",
  "Cyber, Chrome open karo", "Chrome nu open karo") resolving to the
  correct command; direct confirmation that `system_status`/
  `battery_status`'s patterns were unchanged and already worked;
  end-to-end execution tests proving a Hinglish phrasing reaches the
  exact same allowlisted app key as the English phrasing; and — the
  key safety requirement — a sweep of ordinary Punjabi/Hinglish
  sentences that merely mention "chrome" or a generic verb with no
  adjacent trigger ("main chrome use karda haan", "mainu chrome
  pasand hai", "karo kuch vi", "kal chrome kholna reminder karo")
  confirmed to still match nothing, plus an explicit test that bare
  "Chrome karo" (without "open") does not trigger anything. **325/325
  tests passing overall** (289 from before this patch + 36 new).

I ran the complete suite myself in this cloud sandbox before writing
anything back to your machine, and separately sanity-checked all 21
requested/mixed phrases plus 5 adversarial Punjabi sentences directly
against `find_command()` — every requested phrase matched the correct
command and every adversarial sentence matched nothing. **I could not
verify on your real Windows hardware/microphone that Whisper's actual
transcription of your spoken Punjabi/Hinglish lands on exactly these
transliterations** — this patch fixes the text-matching stage only
(transcript → command), same standing limitation as every prior patch.
If a phrase you actually say still doesn't match, check what Whisper
transcribed in `logs/cyber-ai.log` and tell me the exact text — if it's
a different spelling/transliteration of a phrase already on this list
(e.g. "khol do" instead of "khol de"), I can add it as another fixed
alternative in `_HINGLISH_OPEN_SUFFIX`.

Did not start Phase 6. Scope was strictly this reliability fix, per
explicit instruction.

## Phase 5 — patch: TTS voice output (en-US natural female neural voice)

**Scope:** voice OUTPUT only — the actual spoken locale/voice quality,
speaking pace, and volume. Per explicit instruction, this patch did
NOT touch wake-word detection, microphone recording, command
recognition, launcher security, permissions, or the 10-second command
window; `app/ai/commands.py`, `app/ai/orchestrator.py`,
`app/windows/launcher.py`, `app/security/permissions.py`, and every
`app/voice/wake*`/`microphone.py` file are untouched.

**What was changed and why:**

- `app/core/config.py`:
  - `voice_language` default changed from `en-IN` to **`en-US`**.
    CYBER AI must never default to an Indian-English voice — English
    (United States) only, per instruction. Explicitly setting
    `VOICE_LANGUAGE=en-IN` (or any other locale) in `.env` still works;
    only the *default* changed.
  - `tts_provider` default changed from `local` to **`edge`** (Microsoft
    Edge neural voices) — the only provider that sounds like a natural
    adult human rather than a robotic desktop voice. `TTS_PROVIDER=local`
    still works and stays fully offline.
  - `TTS_RATE` now accepts the word **`normal`** (also `default`, and
    blank/unset) in addition to a plain words-per-minute integer — all
    resolve to a new `DEFAULT_TTS_RATE = 175` constant. Garbage input
    also falls back to the default rather than crashing startup.
  - Added `TTS_VOLUME` as the current name for the existing 0.0–1.0
    volume setting; `VOICE_VOLUME` (the original spelling) is kept as a
    fallback, same pattern as the existing `TTS_RATE`/`VOICE_RATE` pair.
- `app/voice/tts.py`:
  - `EdgeTTS` now accepts `rate`/`volume` and actually passes them to
    `edge_tts.Communicate(..., rate=..., volume=...)` as percentage
    offsets relative to `DEFAULT_TTS_RATE`/full volume (new
    `edge_rate_percent()`/`edge_volume_percent()` helpers, clamped to a
    sane +/-50% rate range) — previously these were computed but never
    actually sent to Edge, so rate/volume config had no real effect.
  - Because `voice_language` now defaults to `en-US`, the existing
    `_default_edge_voice()`/`EDGE_FEMALE_VOICES` lookup (unchanged)
    naturally resolves the default edge voice to **`en-US-JennyNeural`**
    instead of `en-IN-NeerjaNeural` — no change needed to that table.
  - New `FallbackTTS` wrapper: if the primary provider's `speak()` fails
    (e.g. `edge` with no internet), it logs a warning and speaks the
    same text with the local pyttsx3 provider instead of going silent.
    `get_tts_provider()` now returns `FallbackTTS(EdgeTTS(), LocalPyttsx3TTS())`
    for `TTS_PROVIDER=edge`; `TTS_PROVIDER=local` is returned plain,
    with no wrapper (nothing to fall back to).
  - New `resolve_selected_voice_summary()`: a side-effect-free
    best-effort summary (`provider`, `voice`, `language`, `gender`,
    `fallback_provider`) of the voice CYBER AI will actually use right
    now — for `edge` this reports the resolved voice ID (e.g.
    `en-US-JennyNeural`); for `local` it runs the same auto-detection
    `speak()` would use and reports the detected voice name.
- `app/dashboard/server.py`: `/api/status` now includes a `"tts"` key
  with the output of `resolve_selected_voice_summary()`, so the
  dashboard reports the actual selected voice/provider, not just the
  raw `.env` config.
- `.env.example`: `TTS_PROVIDER=edge`, `TTS_VOICE=en-US-JennyNeural`,
  `TTS_RATE=normal`, `TTS_VOLUME=1.0`, `VOICE_LANGUAGE=en-US` — updated
  to the new recommended defaults, with comments explaining each and
  the automatic edge→local fallback.
- Two pre-existing tests in `tests/test_phase2.py` asserted behaviour
  tied to the *old* `en-IN` default (`voice_language == "en-IN"`, and
  local-voice auto-selection picking the Indian-English "Heera" voice
  by relying on that default). Updated the first to assert the new
  `en-US` default; pinned the other two to `voice_language="en-IN"`
  explicitly (via the existing `dataclasses.replace` + `monkeypatch`
  pattern) since they're specifically testing en-IN-locale detection
  logic, not CYBER AI's default — that logic (`_matches_language`,
  `EdgeTTS(language="en-IN")`, etc.) is untouched and still works
  correctly when en-IN is explicitly requested.

**Tests:** new `tests/test_tts_voice_output.py` (32 tests) covers: the
`en-US` default is never `en-IN` (settings default, `EdgeTTS()` with
default settings, and `resolve_selected_voice_summary()`); `en-IN` (and
other locales) still work when explicitly requested; the default `edge`
voice is `en-US-JennyNeural`/female; `TTS_RATE` accepts `normal`/
`default`/blank/numeric/garbage; `TTS_VOLUME` and the legacy
`VOICE_VOLUME` name both work; `edge_rate_percent()`/
`edge_volume_percent()` prosody math; `EdgeTTS.speak()` actually passes
`rate`/`volume` to a faked `edge_tts.Communicate()`; `FallbackTTS` uses
the primary when it succeeds, falls back to local on primary failure,
and still raises when both fail; `get_tts_provider()` wraps `edge` in
`FallbackTTS` but returns `local` plain; and the dashboard's
`/api/status` includes the new `"tts"` summary. **358/358 tests
passing overall** (325 from before this patch + 33 new: 32 in the new
file, 1 updated assertion in `test_phase2.py`).

I ran the complete suite myself in this cloud sandbox before writing
anything back to your machine. **I could not verify on your real
Windows hardware that the actual spoken audio sounds natural/non-robotic,
or that `edge-tts` successfully reaches Microsoft's service from your
machine** — this patch is fully covered by fakes (a fake `edge_tts`
module, a fake `pyttsx3`/SAPI engine) for the parts that need real
network access or real audio hardware; those two things need a real
run on your laptop with `TTS_PROVIDER=edge` and `python -m
app.voice.cli_test` (or the dashboard's Test Voice button) to confirm.
If Edge TTS can't reach the internet, CYBER AI now automatically
speaks with the local voice instead of staying silent — worth
verifying that fallback for real too (e.g. by briefly disconnecting
from the internet).

Did not start Phase 6. Scope was strictly this TTS voice-output fix,
per explicit instruction.

## Phase 6 — Browser Automation (Playwright)

**Scope:** a new, strictly allowlisted set of voice commands driving
CYBER AI's own automated (Playwright-backed) browser session — a
separate, headless-by-default Chromium instance, NOT the user's normal
visible browser. "open Chrome"/"open `<website>`" (Phase 4/5) are
completely unchanged and still just open the OS's default browser.

**Pre-existing partial scaffold found and replaced:** `app/browser/`
already existed (empty stub `__init__.py`s for `browser/`, `automation/`,
`files/`, `memory/`, `notifications/`, `social/`, `youtube/` — Phase
7-11 placeholders, left untouched) plus a `app/browser/manager.py`
written outside this conversation, dated after the last session's
work. It was broken in two ways that made it unsafe to build on
directly: (1) it referenced `settings.PLAYWRIGHT_BROWSER`/
`settings.PLAYWRIGHT_HEADLESS`, which don't exist anywhere in
`app/core/config.py`'s `Settings` dataclass — it would have raised
`AttributeError` the first time anything tried to start the browser;
(2) its singleton's `__init__` ran on *every* `PlaywrightManager()`
call (not just the first), silently resetting `_playwright`/
`_browser`/`_context` back to `None` on every subsequent call even
after a session was already running — the "keeps the context alive"
design goal it documented never actually worked. It also had no URL
allowlist at all — `get_context()` handed back a raw Playwright context
with no restriction on what could be navigated to. It was not imported
or wired into anything else (no commands, no tests, no config fields).
Given "keep browser actions strictly allowlisted and deterministic" is
an explicit Phase 6 requirement, this was rewritten rather than
extended — see below.

**New/changed files:**

- `app/core/config.py`: added `browser_engine` (`chromium` default,
  `BROWSER_ENGINE`), `browser_headless` (`true` default,
  `BROWSER_HEADLESS`), `browser_allowed_domains` (empty default,
  `BROWSER_ALLOWED_DOMAINS`) — added to `redacted()` too.
- `app/browser/errors.py` (new): `BrowserError`, same role as
  `app.windows.launcher.LaunchError`.
- `app/browser/tools.py` (new) — the POLICY layer, pure/deterministic,
  no Playwright needed to test it:
  - `BROWSER_SITE_ALLOWLIST`: a small fixed dict of named sites
    (google, youtube, wikipedia, github, gmail, maps, amazon) a voice
    command can navigate to by name.
  - `resolve_allowed_url(target)`: the ONLY way a spoken "go to X"/
    "navigate to X" can produce a URL — accepts an exact allowlist key,
    or a domain whose registrable domain is already allowlisted or in
    the user's `BROWSER_ALLOWED_DOMAINS`. Anything else (a made-up
    domain, `javascript:`, `file://`, an empty string) raises
    `BrowserError` instead of navigating — no fallback to "just try it
    anyway".
  - `build_search_url(query)`: always the same fixed
    `https://www.google.com/search?q=...` endpoint, query
    URL-encoded — never an arbitrary/spoken domain.
  - Thin action wrappers (`open_browser`, `close_browser`, `navigate`,
    `search`, `read_page`, `scroll`, `get_page_info`) that lazily
    import and drive `app/browser/manager.py`'s singleton — these are
    what `app/ai/orchestrator.py::default_context()` wires into
    `CommandContext`; tests inject fakes at that seam instead.
- `app/browser/manager.py` (rewritten) — the MECHANISM layer:
  `PlaywrightManager`, a lazy singleton (state now correctly
  initialized in `__new__`, not `__init__`, fixing the bug above) with
  `ensure_started()`/`goto()`/`read_text()`/`scroll()`/`page_info()`/
  `close()`. `settings.browser_engine` is checked against Playwright's
  own three engines (`SUPPORTED_ENGINES = (chromium, firefox, webkit)`)
  before anything launches. `playwright` is imported lazily inside
  `ensure_started()`, so the rest of CYBER AI still imports/runs fine
  without it installed — matching the existing lazy-heavy-import
  pattern already used for pyttsx3/edge_tts/faster-whisper. No
  `page.evaluate()`/`eval_on_selector()` anywhere — scrolling uses
  Playwright's synthetic `page.mouse.wheel()` input, reading uses
  `page.inner_text("body")` (a fixed, hard-coded selector, never
  voice-derived). No click/type/form-submit method exists on the
  manager at all.
- `app/ai/commands.py`: `CommandContext` gained 7 new fields
  (`browser_open`, `browser_close`, `browser_navigate`,
  `browser_search`, `browser_read_page`, `browser_scroll`,
  `browser_get_info`); 8 new `Command` entries appended AFTER every
  existing Phase 1-5 command (`open_browser`, `browser_close`,
  `browser_navigate`, `browser_search`, `browser_read_page`,
  `browser_scroll_down`, `browser_scroll_up`, `browser_get_info`) —
  appending, not inserting, so no existing command's match order
  changes. Trigger words ("go to"/"navigate to"/"search"/"scroll"/
  "page info"/"browser") don't overlap any existing Phase 1-5 pattern,
  confirmed by the full regression suite still passing unchanged.
- `app/ai/orchestrator.py`: `default_context()` now also lazily imports
  and wires the 7 new browser functions from `app/browser/tools.py`.
- `app/security/permissions.py`: 8 new `DEFAULT_TOOL_LEVELS` entries —
  `browser_open`/`browser_close`/`browser_read_page`/
  `browser_scroll_down`/`browser_scroll_up`/`browser_get_info` are
  `SAFE`; `browser_navigate`/`browser_search` are `LOW_RISK` (same
  class as the existing `open_url`) since they visit external content.
  Nothing browser-related is `CONFIRM_REQUIRED`/`HIGH_RISK`.
- `requirements.txt`: `playwright` added as an optional, commented-out
  dependency (same pattern as `edge-tts`/`playsound`) with a note to
  also run `playwright install chromium`.
- `.env.example`: documented `BROWSER_ENGINE`, `BROWSER_HEADLESS`,
  `BROWSER_ALLOWED_DOMAINS`.
- `tests/test_phase5.py`: `test_command_context_dataclass_shape_unchanged`
  asserted the *exact* field set of `CommandContext` never grows past
  Phase 4/5's 6 fields — Phase 6 legitimately needs the 7 new
  `browser_*` fields, so this was loosened to `phase4_5_fields <=
  field_names` (still asserts every original field is present and
  untouched) with a comment pointing at Phase 6's up-to-date check.

**Safety properties verified by tests, not just claimed:**

- Voice input can only ever navigate the automated browser to a site
  in the fixed allowlist or an explicitly user-configured extra domain
  — every other target (`evil-tracker.example`, `javascript:alert(1)`,
  `file:///etc/passwd`, an empty string, ...) raises `BrowserError` and
  never calls `goto()` (`test_navigation_to_unlisted_sites_never_actually_navigates`
  and the `resolve_allowed_url` rejection sweep).
- There is no click, type, fill, submit, shutdown, restart, or delete
  method/command anywhere in `app/browser/manager.py`,
  `app/browser/tools.py`, or `COMMAND_REGISTRY`
  (`test_manager_exposes_no_click_type_or_form_submit_methods` and
  siblings) — enforced structurally (introspecting the actual class/
  module), not just by convention.
- No `.evaluate()`/`.eval_on_selector()`, no `subprocess`, no
  `os.system(`, no `shell=True` anywhere in either browser module
  (source-inspection tests).
- Phrases like "shut down the browser", "delete my browsing history",
  "click the buy now button", "fill in my credit card" either match
  nothing or resolve only to the strictly-safe `browser_close` — never
  a destructive action.
- Every Phase 1-5 command still matches exactly as before (explicit
  regression tests for `open_chrome`/`open_youtube`/`open_url`/
  `tell_time`/`system_status`, plus a full-registry name-set check) —
  "open chrome"/"open youtube" still go through the Phase 4/5 launcher
  path, never the new automated browser.
- `PlaywrightManager`'s singleton bug from the pre-existing scaffold
  (state reset on every call) is covered by a named regression test,
  `test_singleton_state_survives_repeated_get_manager_calls`.

**Tests:** new `tests/test_phase6.py` (99 tests), using a fake
`playwright.sync_api` module (same technique already used for
pyttsx3/edge_tts in `tests/test_phase2.py`/`test_tts_voice_output.py`)
so `PlaywrightManager` itself is exercised without a real browser, plus
pure unit tests for the allowlist/URL-resolution logic, plus
end-to-end `find_command`/`execute_command` tests via the same
fake-`CommandContext` pattern as `tests/test_phase4.py`/
`test_phase5.py`. **457/457 tests passing overall** (358 from before
this patch + 99 new).

I ran the complete suite myself in this cloud sandbox before writing
anything back to your machine. **I could not verify on your real
Windows hardware that Playwright/Chromium actually launches, navigates,
or reads a real page** — this sandbox has no display and `playwright
install chromium` (downloading the actual browser binary) was not run
here. The security-critical logic (the allowlist, URL resolution, the
manager's state machine, and the total absence of click/type/eval
methods) is fully covered by tests using a faked Playwright module, but
an actual `pip install playwright && playwright install chromium`
followed by "Cyber wake up, open the browser" / "go to youtube" / "read
the page" on your machine is needed to confirm the real integration
end-to-end. If Playwright isn't installed at all, every browser command
now fails with a clear spoken error ("The 'playwright' package is not
installed...") instead of crashing anything else — the rest of CYBER
AI (wake word, mic, all Phase 1-5 commands, TTS) is completely
unaffected either way.

Did not start Phase 7. Scope was strictly Phase 6 (browser automation),
per explicit instruction — no click/type/form-submit/shutdown/restart/
delete actions were added anywhere.

---

## Phase 26 — CYBER SINGH Universal Knowledge + Control Center (COMPLETE)

Expanded existing CYBER AI and Command Center into a comprehensive Universal Knowledge + Control Center for the Cyber Singh universe:

1. **Cyber Singh Knowledge Base (`app/knowledge/base.py`)**:
   - Indexed, read-only layer over `E:\CYBER SINGH\CYBER SINGH` (scripts, story bibles, character lore, raw scene videos, trailers).
   - Embedded reference fallback when drive is unmounted.
   - Zero hallucination: clean "not found" when an asset or script does not exist.
2. **Episode Registry (`app/knowledge/registry.py`)**:
   - Searchable index unifying the source library, Episode Studio workspaces, and SQLite records.
   - Strictly reuses existing `EpisodeState` (no second state machine).
3. **Non-Secret Accounts & Metadata (`app/knowledge/accounts.py`)**:
   - Stores public non-secret project metadata (website URL, YouTube channel, social handles).
   - Strict pattern-based secret redaction (`redact_secrets()`).
4. **Universal Search Engine (`app/knowledge/search.py`)**:
   - 4-layer authoritative hierarchy: Workspace → Library → Registry → Browser.
   - Resolves "labh" search queries for scripts, scenes, images, videos, armor references, latest generated assets, and final MP4s.
5. **Session Context Tracking (`app/knowledge/session.py`)**:
   - Tracks `active_episode`, `active_scene`, `active_image`, `active_video`, `last_resolved_resource`.
   - Enables context-aware commands like "hun is ton video banao" without guessing.
6. **Command Integration (`app/ai/commands.py`)**:
   - Widened existing command patterns while preserving registry count (`len(COMMAND_REGISTRY) == 61`).
7. **Tests (`tests/test_phase20.py`, `tests/test_phase26.py`)**:
   - 62 tests in `test_phase20.py`, 33 tests in `test_phase26.py`. Full regression suite: **1518/1518 passed**.
   - Zero `.env` modification (`F386B14AB861E05AAA4A88C69F3565B6EE79CA47DC58D43B60BE68D9E6E2D54A`).

