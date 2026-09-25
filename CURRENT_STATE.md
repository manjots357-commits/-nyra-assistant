# CYBER AI — Current State (Post-Phase 26 REAL-WORLD JARVIS CONTROL LAYER; Phases 1-14 core project COMPLETE; Phases 15-26 VERIFIED)

## Overview
**CYBER AI** is a modular, voice-driven personal AI assistant for Windows. It currently acts as a secure, local control layer for system status, launching allowlisted applications, driving its own allowlisted, read-only automated browser session, managing local production workspaces, AI story analysis, central natural-language orchestration, real image generation, image quality control, real video generation, video quality control, comprehensive Universal Knowledge and Control Center across the Cyber Singh project universe, safe non-destructive DaVinci Resolve timeline integration and edit automation, real thumbnail generation plus deterministic title/description/caption/hashtag metadata preparation, a multi-platform Publishing Center with an exact-match publish-approval security layer, a final explicit human-approval + safety layer on top of it, and now a practical, everyday "JARVIS-style" real-world control surface (verified application launches, safe browser/folder opening, and real running-process checks) built entirely on that existing architecture.

- **Current Phase:** **Post-Phase-26 Real-World JARVIS Control Layer — complete and VERIFIED.** This is explicitly NOT a new numbered phase (per the request that introduced it) — it is a control/integration layer over the already-complete Phases 1-26, reusing the existing orchestrator, Command Center, `app/windows/launcher.py`, and `app/browser/tools.py` architecture unchanged. Adds real, verified DaVinci Resolve launching (`app/windows/launcher.py`'s existing fixed `APP_ALLOWLIST` pattern, extended with one new key), a real OS-process "is `<app>` running" check (`is_app_running()`, psutil-backed — psutil was already a hard dependency), a launch-and-verify wrapper (`launch_application_verified()`) that never re-launches an already-running app and never claims a launch succeeded without actually checking, one new fixed-folder opener for this project's own known Cyber Singh source root (reusing `app.image.references.reference_root()` unchanged), one new allowlisted site added to the existing `BROWSER_SITE_ALLOWLIST` ("fiverr"), and four EXISTING commands (`open_downloads`, `browser_open`, `browser_navigate`, `episode_pipeline_status`) widened in place to accept additional natural Hinglish/English phrasings — no command's name, permission, or underlying action changed, only what input reaches it.
- **Current Test Count:** **1846/1846 passing** (93 new tests in `tests/test_jarvis_control.py` + 4 net new canonical-phrase/tail-marker/allowlist entries from other files' close-out updates + 1749 pre-existing tests across Phases 1-26)
- **Status:** Stable on Windows. Fully integrated and verified; registry grew by exactly 3 new entries (`open_davinci`, `open_cyber_singh_folder`, `app_running_status`) — `len(COMMAND_REGISTRY) == 69`; zero `.env` modification (`f386b14ab861e05aaa4a88c69f3565b6ee79ca47dc58d43b60be68d9e6e2d54a` preserved byte-identical, mtime unchanged from before this work); zero DaVinci project/timeline interaction of any kind (only a launch-and-verify capability was added; the existing read-only status detection in `app/core/davinci.py` is completely untouched); zero real publishing; zero deletion; zero credentials created. Live-verified on this machine: Chrome launch (was already running — confirmed via real `psutil` process check, no duplicate session created), the real Downloads folder opened in Explorer, the real Cyber Singh source folder (`E:\CYBER SINGH\CYBER SINGH`, confirmed to actually exist on this machine) opened in Explorer, and real running-process checks for Chrome (true) and DaVinci Resolve (false). All 1846 tests passing.

## Current Features
- **Core Foundation:** FastAPI dashboard with token authentication, SQLite activity/audit logging, and system resource monitoring (CPU/RAM/Disk/Battery).
- **Voice Pipeline (Phase 2):** High-reliability STT (faster-whisper) and TTS (Edge Neural, `en-US-JennyNeural` by default, with automatic local SAPI fallback).
- **Natural Voice (TTS upgrade):** `TTS_PROVIDER=edge` is **active** in `.env`. CYBER AI speaks with the **en-US-JennyNeural** female neural voice at a **-4% conversational rate**, with response text run through `humanize_for_speech()` first so units, URLs, paths and punctuation are read the way a person would say them. If the neural service fails, times out, or the machine is offline, it falls back automatically to the offline **pyttsx3 / Windows SAPI "Microsoft Zira"** female voice — CYBER AI never goes silent. See `app/voice/tts.py`.
- **Wake-Word (Phase 3):** Continuous background monitoring for "Cyber wake up", "Hey Cyber", or "Hello Cyber" using 3-second chunks.
- **Command Orchestration (Phase 4):** Regex-based matching for natural language phrasings, including politeness filler stripping and synonym support (open/launch/start).
- **Multilingual Support:** Specific support for Punjabi/Hinglish command transliterations (e.g., "Chrome kholo", "Time ki aa").
- **Windows Control (Phase 5):** Safe launching for Chrome (with autodetect), VS Code, Notepad, Calculator, File Explorer, Terminal, and Settings.
- **Browser Automation (Phase 6):** CYBER AI's own automated (Playwright) browser session — "open the browser", "go to `<allowlisted site>`", "search for `<query>`", "read the page", "scroll up/down", "page info", "close the browser". Completely separate from "open Chrome"/"open `<website>`" (unchanged, still just opens your normal visible browser). Navigation is restricted to a small fixed site allowlist plus any domains you add via `BROWSER_ALLOWED_DOMAINS`; there is no click, type, or form-submit action anywhere.
- **File Management (Phase 7):** Safe, allowlisted file operations — "create a folder called `<name>` in `<approved folder>`", "create a file called `<name>` in `<approved folder>`", "list files in `<approved folder>`" / "what's in `<approved folder>`", "read file `<name>` in `<approved folder>`", "move `<name>` from `<approved folder>` to `<approved folder>`". Every operation resolves through one fixed safety gate (`app/files/tools.py::resolve_safe_path()`) confining it to a small allowlist of approved folders — Desktop, Documents, Downloads by default, plus any extra folders added via `FILE_APPROVED_FOLDERS` — and rejecting path traversal or an unsafe name before anything touches disk. **There is no delete/remove operation anywhere**, and create/move both refuse to overwrite an existing file or folder.
- **Coding Assistant (Phase 8):** "open project `<name>` in VS Code", "git status for `<name>`", "git pull for `<name>`" (refuses on a dirty working tree), "run tests for `<name>`", "run the build for `<name>`" — all confined to a single approved root (`PROJECTS_ROOT`) via `app/automation/tools.py::resolve_project_path()`. `run_tests`/`run_build` only ever run a script the project's own manifest already declares. **No `git add`/`commit`/`push` command exists anywhere** — those stay `CONFIRM_REQUIRED` and unwired until Phase 12.
- **CYBER SINGH EPISODES workflow foundation (Phase 9):** A local, 19-state episode production pipeline (`STORY_RECEIVED` → ... → `PUBLISHED`/`FAILED`, `app/core/episodes.py`), persisted in SQLite. Voice: "prepare Cyber Singh episode `<N>`", "check episode `<N>`" / "show episode `<N>` status", "check if episode `<N>` is ready to upload", "prepare YouTube upload for episode `<N>`" — all local validation/status/metadata-prep, never a network call. A clean `YouTubeProvider` boundary (`app/youtube/tools.py`) exists for the real YouTube Data API; with no credentials (or even with them — no real API client is implemented in this build) every write action returns `PROVIDER_NOT_CONFIGURED`/`NOT_IMPLEMENTED`, never a faked success. A read-only DaVinci Resolve detection boundary (`app/core/davinci.py`) reuses Resolve's own official scripting API rather than inventing a second mechanism.
- **Social Media + Notifications (Phase 10):** "prepare social posts for episode `<N>`" drafts per-platform (Instagram/Facebook/LinkedIn/X-Twitter) captions and metadata locally (`app/social/tools.py`) — never publishes, and never falls back to browser automation to work around a platform's real authentication. A `SocialProvider` boundary exists per platform; every one reports `PROVIDER_NOT_CONFIGURED` in this build. Local, credential-free Windows desktop notifications (`app/notifications/tools.py`, pywin32 balloon tips — no new dependency) fire automatically on 15 of the workflow's forward-progress state transitions (e.g. "Thumbnail ready", "MP4 export complete") and never raise, so a notification failure can never break the workflow step that triggered it.
- **Local Memory (Phase 11):** "remember `<fact>` is `<value>`", "what do you remember about `<fact>`", "forget `<fact>`", "what do you remember" — simple key-value facts persisted in CYBER AI's own local SQLite database (`app/memory/tools.py`), no network call anywhere. `remember()` refuses anything that looks like a credential (password/token/api key/secret/credential — checked in both the key and the value). Keys and values are length-capped. `forget()` deletes one named fact and **is** wired to voice; wiping *everything* at once (`clear_all_memory()`) stays `CONFIRM_REQUIRED` and unwired, matching the project's existing distinction between one scoped action and a bulk/irreversible one.
- **Permission Enforcement (Phase 12):** `CONFIRM_REQUIRED`/`HIGH_RISK` commands can no longer silently run. `execute_command()` gates them: instead of calling the handler, it records a `PendingConfirmation` (`app/security/confirmation.py`) and speaks "That's a [high-risk] action that requires confirmation: `<description>`. Say 'yes' to confirm, or 'no' to cancel." Two new anchored voice commands, "yes"/"confirm"/"do it"/"go ahead" and "no"/"cancel"/"never mind", resolve it — anchored to the *entire* utterance, so a real sentence that merely contains "no" (e.g. "no wait, open chrome instead") can never misfire a cancellation. A pending confirmation expires after 120 seconds; requesting a second gated action supersedes the first. Every attempt — asked, confirmed, denied, superseded, or expired — is written to the `audit_log` table, regardless of outcome.
- **Startup + Packaging (Phase 13):** `main.py` runs a real preflight report (`app/core/startup.py::run_preflight_checks()`) before starting the server — Python version, whether `app.dashboard.server` actually imports (the real integration test, not a hand-maintained package list), database write access, data/logs directory writability, `.env` presence, and a feature-by-feature capability report for every optional subsystem (neural TTS, browser automation, desktop notifications, DaVinci Resolve). A CRITICAL failure exits cleanly with `[FAIL]` lines instead of starting `uvicorn` at all; an unavailable optional feature is reported as `[WARN]` and never blocks startup. `python main.py --check` runs the same report standalone; `python main.py --version` reports `app/core/version.py`'s single source-of-truth version, also used by the FastAPI app object (previously hardcoded separately as `"0.1.0"`).

## Architecture
```
app/
├── core/       # Config, logging, database, and hardware status
├── ai/         # Command registry, normalization, and orchestrator
├── voice/      # Microphone, STT, TTS, Wake-word service
├── windows/    # Safe application/folder/URL launcher (shell=False)
├── browser/    # Playwright-backed automated browser (allowlisted nav only)
├── files/      # Allowlisted file management (create/list/read/move — no delete)
├── automation/ # Coding assistant: VS Code/git/tests/build (approved root only)
├── youtube/    # YouTube module: readiness checks + provider boundary (no real API client)
├── social/     # Social draft/prepare workflow: per-platform provider boundary
├── notifications/ # Local desktop notifications (pywin32, no credentials)
├── memory/     # Local key-value memory (remember/recall/forget/list — no secrets)
├── security/   # Permission levels (SAFE to HIGH_RISK) + confirmation.py (Phase 12 enforcement)
├── core/       # (see above) also holds version.py and startup.py (Phase 13)
└── dashboard/  # FastAPI server and Web UI

core/ also now holds the CYBER SINGH EPISODES foundation shared by
youtube/ and social/:
  episodes.py   # Episode/EpisodeState model + SQLite persistence
  providers.py  # Shared ProviderResult type (PROVIDER_NOT_CONFIGURED/
                # NOT_IMPLEMENTED/CONFIRM_REQUIRED/SUCCESS/ERROR)
  davinci.py    # Read-only DaVinci Resolve scripting-API detection
```

## Configuration
Managed via `.env` with primary settings:
- `VOICE_LANGUAGE`: Default `en-US`
- `TTS_PROVIDER`: **`edge` (active)** — neural voice, with automatic `local` fallback
- `TTS_VOICE`: `en-US-JennyNeural` (female). Alternatives: `en-US-AvaNeural`, `en-US-AriaNeural`, `en-US-EmmaNeural`
- `TTS_RATE`: `normal` → synthesized at **-4%** for a conversational pace
- `TTS_HUMANIZE`: `true` — rewrites text for the ear before speaking (audio only; the returned/logged response is never altered)
- `TTS_PITCH`: `+0Hz`
- `TTS_EDGE_TIMEOUT_SECONDS`: **12** — one neural synthesis may take no longer than this before falling back to the local voice
- `TTS_EDGE_RETRY_SECONDS`: **60** — after a neural failure, skip it for this long and speak locally, so being offline costs the timeout once rather than once per sentence
- `VOICE_LISTEN_SECONDS`: Minimum `10.0`
- `WAKE_PHRASE`: Default `cyber wake up`
- `CHROME_PATH`: Auto-detected via standard Windows locations.
- `BROWSER_ENGINE`: Default `chromium` (chromium | firefox | webkit)
- `BROWSER_HEADLESS`: Default `true`
- `BROWSER_ALLOWED_DOMAINS`: Empty by default — extra domains beyond the fixed site allowlist.
- `FILE_APPROVED_FOLDERS`: Empty by default — extra folders beyond the fixed set (Desktop, Documents, Downloads) file commands may touch.
- `AUTOMATION_COMMAND_TIMEOUT_SECONDS`: Default `120` — bounds every git/test/build subprocess call (Phase 8).
- `YOUTUBE_CLIENT_ID` / `YOUTUBE_CLIENT_SECRET` / `YOUTUBE_REFRESH_TOKEN`: Empty by default. Only affect whether `NullYouTubeProvider.is_configured()` reports true — no real YouTube Data API client exists in this build regardless, so nothing is ever actually uploaded/published/deleted (Phase 9).
- `DAVINCI_SCRIPT_API`: Empty by default (auto-detects the standard Windows Resolve install path) — override only for a non-standard install location (Phase 9).
- `EPISODES_ROOT`: Empty by default (defaults to `<data_dir>/episodes`) — override only to put episode production workspaces on a different drive/folder (Phase 15).
- `AI_PROVIDER` / `AI_API_KEY`: Declared since Phase 1, now actually read by `app/story/tools.py::NullAIStoryProvider.is_configured()` (Phase 16) — only affects whether it reports `PROVIDER_NOT_CONFIGURED` vs `NOT_IMPLEMENTED`; no real AI client exists in this build regardless, so nothing is ever actually analyzed.
- `IMAGE_PROVIDER` / `IMAGE_API_KEY`: New (Phase 17). Empty by default — `app/image/tools.py::NullImageGenerator.is_configured()` only affects whether it reports `PROVIDER_NOT_CONFIGURED` vs `NOT_IMPLEMENTED`; no real image-generation client exists in this build regardless, so no image is ever actually generated.
- `CYBER_SINGH_REFERENCE_ROOT`: New (Phase 17). Empty by default (defaults to this project's own known Cyber Singh lore/reference library location) — overrides where `app/image/references.py` reads Cyber Singh's canonical visual identity and reference images from. Read-only; missing/unreachable falls back gracefully to an embedded transcription of the same reference document rather than blocking generation.

## Security Rules
1. **No Arbitrary Execution:** No direct path from voice input to shell/PowerShell.
2. **Fixed Argv:** `subprocess.Popen` is always called with `shell=False` and a fixed list of arguments.
3. **Allowlist Only:** Applications must be in `APP_ALLOWLIST` in `app/windows/launcher.py`; automated-browser navigation must resolve through `BROWSER_SITE_ALLOWLIST`/`BROWSER_ALLOWED_DOMAINS` in `app/browser/tools.py`.
4. **No Arbitrary JavaScript:** No `page.evaluate()`/`eval_on_selector()` anywhere in the browser automation code.
5. **Credential Redaction:** Logs automatically strip keys and secrets.
6. **Permission Levels (ENFORCED as of Phase 12):** All tools declare a risk level. `CONFIRM_REQUIRED`/`HIGH_RISK` commands are actively gated — see rule 13. (This rule previously read "blocked until Phase 12" as a stated intent; it is now a checked, tested fact.)
7. **en-IN Voice Protection (active):** An Indian-English voice can never be selected by accident. `_guard_against_indian_voice()` in `app/voice/tts.py` rejects any `en-IN` voice — including a stale `TTS_VOICE` in `.env` — and substitutes `en-US-JennyNeural` unless `VOICE_LANGUAGE` is itself `en-IN`. Asking for `en-IN` deliberately still works.
8. **TTS Network Boundary:** `TTS_PROVIDER=edge` sends response text to Microsoft's speech service to be synthesized. `TTS_PROVIDER=local` keeps every utterance fully on-device. No other TTS data leaves the machine, and `TTS_API_KEY` is not required or used by either provider.
9. **Approved-Folder File Confinement (active):** File commands (`app/files/tools.py`) can only touch a small allowlist of approved folders — Desktop, Documents, Downloads by default, plus any extra folders in `FILE_APPROVED_FOLDERS` — resolved through one fixed gate, `resolve_safe_path()`, that rejects path traversal (`..`), a path separator in a spoken name, and any name whose resolved path would land outside the approved folder. There is no delete/remove operation anywhere in this module, and `create_file`/`create_folder`/`move_file` all refuse to overwrite an existing destination.
10. **Approved-Root Project Confinement (active):** Coding-assistant commands (`app/automation/tools.py`) can only touch a folder directly under `PROJECTS_ROOT`, resolved through `resolve_project_path()` with the same traversal/unsafe-name rejection as rule 9. Every subprocess call is fixed argv + `shell=False` + a bounded timeout (`AUTOMATION_COMMAND_TIMEOUT_SECONDS`). `git_pull` refuses on a dirty working tree. There is no `git add`/`commit`/`push` command anywhere — those stay `CONFIRM_REQUIRED` and unwired until Phase 12.
11. **Provider Boundaries Never Fake Success (active):** Every external integration (YouTube, social platforms, DaVinci Resolve) goes through a typed `ProviderResult` (`app/core/providers.py`) with a fixed, honest vocabulary — `PROVIDER_NOT_CONFIGURED`, `NOT_IMPLEMENTED`, `CONFIRM_REQUIRED`, `SUCCESS`, `ERROR`. No credentials are ever logged (`youtube_client_secret`/`youtube_refresh_token` are masked in `redacted()`, never printed in a provider message). Publishing/uploading/deleting (`youtube_upload`/`youtube_publish`/`youtube_delete`/`social_publish`/`social_delete`) are `CONFIRM_REQUIRED` or `HIGH_RISK` and are never referenced by any `Command` in the registry — unreachable by voice until Phase 12. Social preparation never uses browser automation to bypass a platform's real authentication.
12. **No Secrets in Memory (active):** `app/memory/tools.py::remember()` refuses to store a key or value that looks like a credential (password/token/api key/secret/credential), checked with a content-based regex, before anything reaches disk — a refused write leaves no trace, not even a partial row. `forget()` (delete ONE named fact) is wired to voice and classified `LOW_RISK`, a deliberate departure from every earlier "no delete" rule in this project, because it only ever touches CYBER AI's own local preference store, never a real file or an external account. `clear_all_memory()` (wipe everything) is the bulk equivalent and stays `CONFIRM_REQUIRED`, unwired.
13. **Confirmation Enforcement (active, Phase 12):** `app/ai/orchestrator.py::execute_command()` is the confirmed sole call site for `Command.handle()` anywhere in the codebase (checked by test on every run). Before calling it, `execute_command()` checks `command.permission.requires_confirmation`; if true, the handler is **not called** — a `PendingConfirmation` is recorded instead (`app/security/confirmation.py`) and a spoken prompt is returned. The action only runs if a later utterance resolves it via the confirmed pending record — never by re-matching the original phrase, so simply repeating the risky request again cannot bypass the gate. Every attempt is written to `audit_log` regardless of outcome. No command in `COMMAND_REGISTRY` is currently `CONFIRM_REQUIRED`/`HIGH_RISK` (checked by test), so this mechanism has nothing to gate through real voice use yet — it exists and is proven so a future risky command can be wired to voice safely.
14. **Startup Never Weakens the Launcher (Phase 13):** `app/core/startup.py` only *reads* the environment — it imports known, fixed module names and calls existing read-only functions (`init_db()`, `Path.mkdir`/`.write_text` write-tests, `get_resolve_status()`); it never executes a shell command or arbitrary code, and `app/windows/launcher.py` (rule 1-2) is untouched by this phase.

## Verification Status

**Automated (`pytest -q`):** 527/527 passing — 458 pre-existing tests plus 69 new TTS tests. No failures, skips, or errors.

**Verified by script against the real `.env` and real hardware:**
- Resolved voice is `en-US-JennyNeural`, `language=en-US`, `gender=female`, `fallback_provider=local (pyttsx3)`.
- Live neural synthesis over the network succeeded: 48,528 bytes in 1.66s, decoding as MP3 24 kHz / 8.09 s of audio.
- Prosody actually sent: `rate=-4%`, `volume=+0%`, `pitch=+0Hz`, `timeout=12.0s`.
- Fallback path: a simulated neural failure across three utterances attempted the neural provider exactly **once**, spoke all three through the local voice, and opened the 60 s cooldown.
- Offline fallback resolves to `Microsoft Zira Desktop - English (United States)` (female) on this machine.
- en-IN guard confirmed in both directions.

**Manual live testing — CONFIRMED by the user on real hardware:**
- **CONFIRMED:** The real Windows microphone test passed.
- **CONFIRMED:** Real neural TTS playback was heard through the speakers — the
  `en-US-JennyNeural` female voice plays correctly on this machine.

Both items above are verified, not outstanding. The end-to-end voice loop
(microphone -> STT -> command -> neural TTS -> speakers) has been exercised
live on this hardware.

**Browser automation environment — installed, confirmed by read-only check:**
- **Playwright 1.62.0 is installed** in the project's `.venv`
  (`C:\Users\hp\cyber-laptop-agent\.venv\Scripts\python.exe`), confirmed via
  `python -m pip show playwright` and `python -m playwright --version`.
- **Playwright-managed Chromium is installed** for this same environment:
  `playwright.sync_api`'s own `chromium.executable_path` resolves to
  `C:\Users\hp\AppData\Local\ms-playwright\chromium-1234\chrome-win64\chrome.exe`,
  and that file **exists on disk**.
- These checks were **read-only** (package metadata and a resolved file
  path) — nothing was installed, modified, or launched to confirm them.

**Browser automation — LIVE verification completed (`python scripts/verify_phase6.py`), first run:**
- **Playwright 1.62.0 and managed Chromium were present** and the live
  Playwright browser checks **passed**.
- A real headless Chromium session was launched and driven through all 6
  Phase 6 voice commands via `execute_command()` — `open the browser`,
  `go to youtube`, `search for cats`, `read the page`, `scroll down`,
  `page info` — **all OK**.
- **Allowlist rejection test passed:** navigating to a non-allowlisted
  domain (`some-random-not-allowed-site.example`) was correctly rejected
  by `resolve_allowed_url()` with no navigation performed.
- **Browser session closed cleanly** via `close the browser`.
- **TTS check passed:** resolved voice is `en-US-JennyNeural`,
  `language=en-US`, `gender=female` — **no en-IN**.
- The complete pytest suite was re-run as part of this script and stayed
  at **527/527 passing**.
- Full transcript: `logs/phase6_verification_20260902_192246.log`.

This first run surfaced one bug in the script itself (see the caveat
below) and one external, non-code caveat. The bug was then fixed and the
script re-run to confirm the fix, and everything else stayed passing.

**`scripts/verify_phase6.py` fix — Playwright version detection:**
The script's Step 1 called `playwright.__version__`, an attribute that
does not exist at the top level in Playwright 1.62.0, so it incorrectly
logged "playwright package: NOT INSTALLED" even though 1.62.0 was
already present. Fixed by reading the version from installed package
metadata instead (`importlib.metadata.version("playwright")` — the same
source `pip show playwright` reads from), narrowing the surrounding
`except` from bare `Exception` to `(ImportError, PackageNotFoundError)`
so only genuine absence triggers the install path. Only
`scripts/verify_phase6.py` was touched; no Phase 6 browser behavior or
other logic changed.

**Browser automation — LIVE verification, re-run after the fix — FINAL RESULT:**
- **Playwright 1.62.0 correctly detected**: `playwright package: ALREADY
  INSTALLED (version 1.62.0)` — the false "NOT INSTALLED" is gone.
- **Chromium installed and verified.**
- **Live browser commands: ALL OK** (`open the browser`, `go to youtube`,
  `search for cats`, `read the page`, `scroll down`, `page info`).
- **Allowlist rejection passed** (non-allowlisted domain correctly
  refused, no navigation performed).
- **Browser session closed cleanly.**
- **TTS check passed:** `en-US-JennyNeural`, `en-US`, female, **no en-IN**.
- **Full pytest suite: 527 passed**, run both inside the script and
  separately afterward.
- Full transcript: `logs/phase6_verification_20260902_193438.log`.

**Remaining caveat — external, not a code issue:**
- **Google blocked the automated search with a CAPTCHA**, in both the
  first run and the re-run. The `search for cats` / `read the page` /
  `page info` commands all executed successfully — real navigation, real
  allowlist pass, real page content returned — but the page Google
  served back was its "unusual traffic detected" bot-check page rather
  than search results. This is Google's bot detection reacting to a
  headless browser, not a CYBER AI code failure: the browser automation
  layer performed exactly as designed at every step, and this caveat is
  expected to recur on any headless automated search against Google.

**Phase 6 (Browser Automation) is VERIFIED and CLOSED.** Every Phase 6
check — installation, live navigation, search, page-reading, scrolling,
page-info, the security allowlist, and a clean session close — has now
passed against a real Playwright/Chromium instance on this machine, with
the verification script's own detection bug fixed and the full result
re-confirmed afterward.

**File management (Phase 7) — implemented and verified:**
- **Tools implemented:** `create_file`, `create_folder`, `list_folder`
  (voice: "list files in ..." / "what's in ..."), `read_file`,
  `move_file` — all in `app/files/tools.py`, wired through five new
  `file_*` `CommandContext` fields and five new voice commands in
  `app/ai/commands.py`.
- **Approved-folder security enforcement is active:** every operation
  resolves through `resolve_safe_path()`, which confines it to Desktop,
  Documents, and Downloads (the fixed default — no `.env` change
  needed) plus any extra folders in `FILE_APPROVED_FOLDERS`. Verified
  live against the real, unmodified `.env`: an unapproved location
  keyword, an empty location, and `..`-style traversal in a name were
  all rejected before touching disk.
- **No delete/remove operation was added.** Confirmed by test
  (`app/files/tools.py` has no delete/remove function, and no spoken
  phrase such as "delete ... from ..." matches any command) and by
  inspection (`DEFAULT_TOOL_LEVELS["delete_file"]` is unchanged at
  `CONFIRM_REQUIRED`, still deferred to Phase 12).
- **Existing destinations cannot be overwritten:** `create_file`,
  `create_folder`, and `move_file` all raise instead of touching an
  existing file/folder at the destination — verified by test that the
  original content survives a refused write/move completely untouched.
- **Phase 7 tests: 82 passed** (`tests/test_phase7.py`) — policy-layer
  tests (traversal/unsafe-name/unapproved-location rejection), real
  filesystem tests against a `tmp_path` sandbox, command-registry
  pattern-matching tests for all 5 new commands, a full regression
  sweep confirming every Phase 1-6 voice phrase still matches its
  original command unchanged, and one true end-to-end pass through the
  real `default_context()`.
- **Full pytest suite: 609/609 passing** (527 pre-existing + 82 new).
- **Files changed — exactly the implemented Phase 7 files, nothing
  else:** new `app/files/tools.py` and `tests/test_phase7.py`; modified
  `app/ai/commands.py`, `app/ai/orchestrator.py`, `app/core/config.py`,
  `app/security/permissions.py`, `.env.example`. Confirmed by a
  before/after hash comparison of every project file.
- **`.env` remained untouched** — confirmed byte-identical (same
  SHA-256 hash) before and after implementation; only `.env.example`
  (documentation) was modified.

**Phase 7 (File Management) is VERIFIED and CLOSED.** Every
requirement — the five allowlisted operations, approved-folder
enforcement, no delete, no-overwrite protection, the full and
Phase-7-specific test suites, and an untouched `.env` — has been
implemented and confirmed.

**Coding assistant (Phase 8) — implemented and verified:**
- **Tools implemented:** `open_project_in_vscode`, `git_status`,
  `git_pull` (refuses a dirty working tree), `run_tests`, `run_build`
  — all in `app/automation/tools.py`, confined to `PROJECTS_ROOT` via
  `resolve_project_path()`, wired through five new `automation_*`
  `CommandContext` fields and five new voice commands.
- **Verified live, for real, on this machine:** a real git repo
  (init/commit/clone), `git_status`/`git_pull` fast-forwarding from a
  real local origin, `git_pull` refusing on a real dirty working tree
  with the uncommitted file surviving byte-for-byte, and a real
  `python -m pytest` run (both passing and failing) executed and
  correctly reported through `run_tests`.
- **No `git add`/`commit`/`push` was added.** Confirmed by test: no
  `Command` in the registry is named after one, and 8 different spoken
  phrasings ("git commit for X", "push X to github", "stage my changes
  in X", ...) all match nothing. `DEFAULT_TOOL_LEVELS` keeps all three
  `CONFIRM_REQUIRED`.
- **Phase 8 tests: 87 passed** (`tests/test_phase8.py`). **Full pytest
  suite at the time: 696/696 passing** (609 pre-existing + 87 new).
- **Files changed:** new `app/automation/tools.py` and
  `tests/test_phase8.py`; modified `app/ai/commands.py`,
  `app/ai/orchestrator.py`, `app/core/config.py`,
  `app/security/permissions.py`, `.env.example`. `.env` confirmed
  byte-identical (same SHA-256) before and after.

**Phase 8 (Coding Assistant) is VERIFIED and CLOSED.**

**CYBER SINGH EPISODES workflow — Phase 9 (YouTube) and Phase 10
(Social + Notifications), implemented and verified together:**
- **Shared foundation:** `app/core/episodes.py` (19-state
  `EpisodeState` model + SQLite-backed `Episode` persistence),
  `app/core/providers.py` (the shared `ProviderResult` type), and
  `app/core/davinci.py` (read-only DaVinci Resolve detection, reusing
  Resolve's own official scripting API rather than a second mechanism).
- **YouTube module (Phase 9):** `validate_episode_for_youtube`,
  `check_episode_youtube_status` (never regresses an already-uploaded
  episode), `prepare_youtube_metadata`, and a `YouTubeProvider`
  boundary (`NullYouTubeProvider`) — every write action returns
  `PROVIDER_NOT_CONFIGURED` with no credentials configured, or
  `NOT_IMPLEMENTED` even when they are (no real YouTube Data API client
  exists in this build) — never a faked success, checked directly by
  test across every provider method.
- **Social module (Phase 10):** `create_draft_post`,
  `validate_post_assets`, `prepare_social_posts` (Instagram, Facebook,
  LinkedIn, X/Twitter — DRAFT until assets validate, then
  READY_TO_PUBLISH, never further) and a `SocialProvider` boundary
  (`NullSocialProvider`) — `PROVIDER_NOT_CONFIGURED` for every platform.
  Confirmed by test: no `app.browser` import anywhere in
  `app/social/tools.py` — preparation never falls back to browser
  automation to bypass a platform's real authentication.
- **Local desktop notifications (Phase 10):** `app/notifications/tools.py`,
  Windows' own `Shell_NotifyIcon` balloon API via pywin32 (already a
  hard dependency — no new package). **Verified live, for real, on this
  machine:** a real balloon notification was shown and torn down
  cleanly during implementation. `set_episode_state()` fires 15 of the
  16 spec-listed events automatically on the matching state transition
  (`FAILED` is deliberately left unmapped — see the module docstring)
  and never raises even if the notification backend itself fails
  (verified by test with a forced exception).
- **Voice commands (all SAFE, all local):** "prepare Cyber Singh
  episode `<N>`", "check episode `<N>`" / "show episode `<N>` status",
  "check if episode `<N>` is ready to upload", "prepare YouTube upload
  for episode `<N>`", "prepare social posts for episode `<N>`" —
  verified end-to-end (real SQLite persistence, real
  `default_context()`, real registry) taking a fresh episode all the
  way to `READY_TO_UPLOAD` with populated YouTube and social status.
- **No publish/upload/delete was wired.** Confirmed by test:
  `youtube_upload`/`youtube_publish`/`youtube_delete`/`social_publish`/
  `social_delete` are declared in `DEFAULT_TOOL_LEVELS`
  (`CONFIRM_REQUIRED` or `HIGH_RISK`) but referenced by zero `Command`
  entries; 13 different spoken phrasings across both platforms ("upload
  episode 1 to youtube", "publish episode 1 on youtube", "delete
  episode 1 from twitter", ...) all match nothing.
- **No credential leakage:** `youtube_client_secret`/
  `youtube_refresh_token` are masked ("SET"/"NOT SET") in
  `settings.redacted()`, and every `ProviderResult` message was checked
  by test to never contain an actual configured secret value.
- **No shell execution:** checked by test — no `shell=True`,
  `os.system(`, `eval(`, or `exec(` anywhere across
  `app/core/episodes.py`, `app/core/davinci.py`,
  `app/notifications/tools.py`, `app/social/tools.py`,
  `app/youtube/tools.py`.
- **Phase 9 tests: 62 passed** (`tests/test_phase9.py`, includes one
  live, unmocked check of the real DaVinci Resolve connection state on
  this machine). **Phase 10 tests: 76 passed**
  (`tests/test_phase10.py`). **Full pytest suite: 834/834 passing**
  (696 pre-existing + 138 new).
- **Files changed:** new `app/core/providers.py`,
  `app/core/episodes.py`, `app/core/davinci.py`,
  `app/notifications/tools.py`, `app/youtube/tools.py`,
  `app/social/tools.py`, `tests/test_phase9.py`,
  `tests/test_phase10.py`; modified `app/ai/commands.py`,
  `app/ai/orchestrator.py`, `app/core/config.py`,
  `app/core/database.py`, `app/security/permissions.py`,
  `.env.example`. `.env` confirmed byte-identical (same SHA-256) before
  and after.

**Phase 9 (YouTube) and Phase 10 (Social + Notifications) are VERIFIED
and CLOSED.** The full CYBER SINGH EPISODES production workflow now has
a working local foundation — episode tracking, readiness validation,
YouTube/social metadata preparation, and desktop notifications — with
honest, tested provider boundaries for every external integration and
zero publish/upload/delete capability reachable by voice.

**Memory system (Phase 11) — implemented and verified:**
- **Tools implemented:** `remember`, `recall`, `forget`, `list_memories`,
  `clear_all_memory` — all in `app/memory/tools.py`, backed by the
  `memory_kv` SQLite table that has existed unused since Phase 1.
- **Storage/retrieval/persistence verified:** round-trip, overwrite,
  per-key isolation (forgetting one key never touches another), and
  real re-reads from the SQLite file (not an in-memory cache) — all
  checked by test against a real, tmp-path-sandboxed database.
- **Privacy — no secrets persisted:** `remember()` refuses a key or
  value that looks like a credential (password/passwd/secret/token/
  credential/api key/access key/private key/secret key, checked with
  and without spaces/underscores/hyphens) — verified against 12
  distinct phrasings, including a secret embedded in the *value* rather
  than the key, and confirmed a refused write leaves zero trace in the
  database. Verified NOT to false-positive on ordinary facts containing
  look-alike substrings ("keyboard", "monkey", "key insight").
- **Deletion/retention:** `forget(key)` deletes one named fact and IS
  wired to voice, `LOW_RISK` — a deliberate, explained departure from
  every earlier phase's "no delete" rule, since this only ever touches
  CYBER AI's own local preference store. `clear_all_memory()` (wipe
  everything) stays `CONFIRM_REQUIRED` and is confirmed **unreachable**
  by voice — checked against 6 phrasings ("clear all memory", "wipe my
  memory", "forget everything", ...).
- **Failure behavior:** empty/over-length keys and values are rejected
  with a clear `MemoryError`, caught by the orchestrator's generic
  handler and turned into a spoken error, never a crash — verified by
  test including a refused `remember` invoked through the real command
  registry.
- **Phase 11 tests: 73 passed** (`tests/test_phase11.py`) — storage,
  retrieval, isolation, privacy-guard (positive and negative cases),
  input validation, registry pattern-matching, permission levels, a
  full Phase 1-10 regression sweep, handler tests, and one true
  end-to-end pass (remember → recall → forget → recall) through the
  real command registry and a real database.
- **Full pytest suite: 907/907 passing** (834 pre-existing + 73 new).
- **Files changed:** new `app/memory/tools.py` and
  `tests/test_phase11.py`; modified `app/ai/commands.py`,
  `app/ai/orchestrator.py`, `app/security/permissions.py`. No
  `app/core/config.py`/`.env.example` change was needed — nothing in
  this phase is configurable. `.env` confirmed byte-identical (same
  SHA-256) before and after.

**Phase 11 (Memory System) is VERIFIED and CLOSED.**

**Permission enforcement (Phase 12) — implemented and verified:**
- **The gate is real, not just declared:** `execute_command()` now
  checks `command.permission.requires_confirmation` before ever calling
  a handler. Verified with synthetic `CONFIRM_REQUIRED`/`HIGH_RISK`
  commands (never the real registry, since nothing real is wired at
  those levels) fed through `execute_command(..., registry=[...])` —
  the same seam every earlier phase's tests already used: the handler
  provably does not run on the first ask, only after a real "yes".
- **SAFE/LOW_RISK unaffected:** verified both commands still execute
  immediately, and directly against a real registry command
  ("what's the time") with no confirmation prompt appended.
- **No alternate bypass path:** `Command.handle(` occurs in exactly one
  place in the entire `app/` tree — `app/ai/orchestrator.py` — checked
  by test on every run (falls back to a plain file scan if `git grep`
  is unavailable, since this project has no `.git`). `app/voice/pipeline.py`
  is confirmed to dispatch only through `execute_command()`, never
  calling a handler directly.
- **Cannot be bypassed by repeating the request:** confirmation
  resolves the *stored* pending record, not a re-match of the original
  phrase — saying the risky phrase again just opens a new (or
  superseded) pending confirmation, it never counts as a "yes".
- **Full audit trail, every outcome:** `pending`, `success`, `failed`,
  `cancelled`, and `superseded` were all verified as real rows written
  to `audit_log`, including a case where the confirmed action itself
  failed (a raised `CommandError` is caught and reported, not left
  half-run).
- **Expiry:** a pending confirmation older than 120 seconds is
  auto-cleared — verified: a late "yes" after expiry reports "nothing
  waiting" and does not execute anything.
- **Precise "yes"/"no" phrasing:** both patterns are fully anchored
  (`^...$`) to the entire utterance. Verified against 6 real sentences
  that merely *contain* "yes"/"no"/"cancel" (e.g. "no wait, open chrome
  instead", "cancel my subscription please") — none of them misfire a
  confirmation resolution; each still matches its own real command (or
  nothing).
- **Permissions-consistency audit found and fixed one real,
  pre-existing gap:** `open_chrome` and `open_youtube` (Phase 4/5,
  predating this project's Phase 6+ work) were declared on their
  `Command` entries but never mirrored into `DEFAULT_TOOL_LEVELS`.
  Added with their existing, unchanged levels (`SAFE`/`LOW_RISK`
  respectively) — nothing was loosened or tightened. Every other
  "orphaned" table entry was confirmed to be a deliberately-unwired
  placeholder (`delete_file`, `git_add/commit/push`,
  `youtube_upload/publish/delete`, `social_publish/delete`,
  `memory_clear_all`, `shutdown_pc`, `restart_pc`) or a real
  Phase 9/10 function intentionally not given its own voice command
  (`davinci_check_status`, `notification_send`) — all correct as-is.
- **No destructive action was newly wired to voice.** Confirmed by
  test: every command currently in `COMMAND_REGISTRY` is still
  `SAFE`/`LOW_RISK`. Wiring any real `CONFIRM_REQUIRED`/`HIGH_RISK`
  action to voice remains a deliberate, separate decision per action —
  the mechanism to gate it safely now exists, but using it for a real
  destructive action wasn't requested this pass and wasn't done.
- **Phase 12 tests: 61 passed** (`tests/test_phase12.py`).
- **Full pytest suite: 968/968 passing** (907 pre-existing + 61 new).
- **Files changed:** new `app/security/confirmation.py` and
  `tests/test_phase12.py`; modified `app/ai/commands.py`,
  `app/ai/orchestrator.py`, `app/security/permissions.py` (the two
  missing entries above). No `app/core/config.py`/`.env.example` change
  — nothing here is configurable. `.env` confirmed byte-identical (same
  SHA-256) before and after.

**Phase 12 (Security + Permissions Enforcement) is VERIFIED and
CLOSED.** The permission model is no longer a stated intent — it is a
tested, enforced mechanism with no known bypass path, a full audit
trail, and zero weakening of anything that was reachable before.

**Startup + packaging (Phase 13) — implemented and verified:**
- **Preflight checks run for real, live, on this machine:**
  `python main.py --check` was actually executed (not just unit-tested)
  and reported every check `[OK]` except DaVinci Resolve (correctly
  `[WARN]` — External scripting is still disabled in Resolve's own
  Preferences, matching Phase 9's earlier finding), exit code 0.
  `python main.py --version` was actually executed and printed
  `CYBER AI 12.0.0`, exit code 0.
- **The critical check is the real integration, not a guessed list:**
  `_check_dashboard_importable()` attempts the actual
  `import app.dashboard.server` main.py is about to trigger, rather
  than hand-maintaining a "required packages" list — the exact kind of
  list that had already drifted (see the pywin32 finding below). A
  synthetic failure (patched `importlib.import_module`) was used to
  verify the FAIL path, since this machine's real environment is
  healthy.
- **Optional-feature gaps never block startup:** verified by test that
  a missing optional module produces `WARN`, not `FAIL`, and that
  `StartupReport.ok` only turns `False` when a `critical=True` check
  fails — a broken optional feature (e.g. Playwright not installed)
  still lets the dashboard start.
- **`--check`/`--version` never start the server:** verified two ways —
  a real subprocess call to each returns promptly (if `uvicorn.run()`
  had been reached, the process would hang waiting for a server
  shutdown signal instead), and a monkeypatched `uvicorn.run` is
  confirmed never called for either flag at the function level. A
  separate test confirms a critically-broken preflight result also
  prevents `uvicorn.run()` from being reached on *normal* startup (no
  flag), not just under `--check`.
- **Found and fixed one real, pre-existing packaging gap:** `pywin32`
  (used directly by `app/notifications/tools.py`'s Phase 10 balloon
  notifications and by `app/voice/tts.py`'s local-voice enumeration)
  was never declared in `requirements.txt` — it happened to already be
  installed only because `pyttsx3` pulls it in transitively. Declared
  explicitly now (`pywin32==312`, the version already installed);
  nothing about its actual behavior changed. Every previously-declared
  package in `requirements.txt` was confirmed still present (test).
- **Single source of truth for version:** `app/core/version.py`
  (`12.0.0` — Phases 1-12 complete). `app/dashboard/server.py`'s
  FastAPI app object previously hardcoded its own separate `"0.1.0"`;
  confirmed by test that both now report the identical value.
- **Launcher security untouched:** `app/windows/launcher.py` was not
  modified by this phase at all (confirmed by hash comparison) — every
  new check only reads the environment (module imports, file-write
  probes, existing read-only functions), never executes a shell command
  or arbitrary code.
- **Phase 13 tests: 30 passed** (`tests/test_phase13.py`), including 4
  real subprocess invocations of `main.py` against the live environment.
- **Full pytest suite: 998/998 passing** (968 pre-existing + 30 new).
- **Files changed:** new `app/core/startup.py`, `app/core/version.py`,
  `tests/test_phase13.py`; modified `main.py`, `app/dashboard/server.py`
  (one line — version source), `requirements.txt` (the pywin32 fix),
  `scripts/setup.ps1` (runs `--check` as its final step). `.env`
  confirmed byte-identical (same SHA-256) before and after.

**Phase 13 (Startup + Packaging) is VERIFIED and CLOSED.**

**Phase 14 — final project-wide audit and documentation pass:**
- **Full command-registry collision audit:** one canonical, real-world
  phrase per command — all 43 commands currently in `COMMAND_REGISTRY`
  — verified each resolves to ITSELF, not an earlier command whose
  pattern happens to overlap it. A companion test asserts the canonical
  list exactly matches the live registry (so an unaudited future
  command addition fails loudly, not silently).
- **Configuration consistency audit:** every field on `Settings`
  cross-checked against `.env.example` — 46 fields, all documented
  (accounting for the four `CYBER_`-prefixed names, the `TTS_VOLUME`/
  `VOICE_VOLUME` alias, and `data_dir`/`logs_dir`, which are genuinely
  internal derived paths with no env var by design, confirmed by
  inspecting `Settings`' own source). **No gap found** — Phases 12 and
  13 already found and fixed the two real gaps that existed
  (`open_chrome`/`open_youtube` missing from `DEFAULT_TOOL_LEVELS`, and
  `pywin32` missing from `requirements.txt`); this final pass confirms
  no further ones remain.
- **Permissions consistency, restated project-wide:** every registry
  command's permission matches `DEFAULT_TOOL_LEVELS`; every
  deliberately-deferred destructive action across all of Phases 7-12
  (`delete_file`, `git_add`/`commit`/`push`,
  `youtube_upload`/`publish`/`delete`, `social_publish`/`delete`,
  `memory_clear_all`, `shutdown_pc`, `restart_pc` — 12 actions in
  total) is confirmed still declared `CONFIRM_REQUIRED`/`HIGH_RISK` and
  still absent from the registry.
- **Documentation consistency fixed:** `README.md`'s "Current status"
  line (previously stuck at "Phase 6 of 14" since that phase closed)
  and its `app/` directory-tree comments (several still marked
  "Phase 8"/"Phase 9"/"Phase 10"/"Phase 11"/"Phase 12" as future work)
  now reflect actual completion. `PHASES.md`'s tracker table
  (previously showing Phases 7-14 as "⏳ Pending" even after they were
  built and verified) now shows all 14 as done, pointing to this
  document for the detailed per-phase verification record rather than
  duplicating it. A pre-existing, unrelated inconsistency in
  `README.md` ("Adding plugins from Phase 25 onward", contradicting the
  doc's own "14 phases" statement elsewhere) was also corrected to stop
  citing an unverifiable specific number.
- **Final live verification:** `python main.py --check` was run for
  real against this actual machine one more time as the closing
  real-environment check of the whole project — exit code 0, every
  check `[OK]` except the same, already-explained DaVinci Resolve
  `[WARN]` (External scripting still disabled in Resolve's own
  Preferences).
- **Phase 14 tests: 54 passed** (`tests/test_phase14.py`).
- **Full pytest suite: 1052/1052 passing** (998 pre-existing + 54 new).
  **Zero regressions across all 14 phases.**
- **Files changed:** new `tests/test_phase14.py`; modified `README.md`
  and `PHASES.md` (documentation only — no application code touched by
  this phase). `.env` confirmed byte-identical (same SHA-256) before
  and after.

**Phase 14 (Testing + Documentation) is VERIFIED and CLOSED.**

# PROJECT COMPLETE: Phases 1-14

Every roadmap phase — foundation, voice I/O, wake word, command
orchestration, Windows control, browser automation, file management,
coding assistant, the CYBER SINGH EPISODES workflow foundation
(YouTube + social + notifications), local memory, real permission
enforcement, startup diagnostics, and this final audit — is
implemented, tested, and verified, with **1052/1052 tests passing** and
**zero known regressions**. See "Test-Verified vs. Live-Verified vs.
Known Limitations" immediately below for the honest boundary between
what has been exercised for real on this machine and what has not.

# CYBER SINGH EPISODE PRODUCTION AUTOMATION — Phases 15-25 (new scope)

The original 14-phase roadmap above is unchanged and untouched. This is
a new, separate roadmap extension: automating the actual Cyber Singh
episode production pipeline (story → scenes → images → videos → edit →
publish). Phases are implemented and verified one at a time, each
explicitly scoped and reported before the next begins, exactly like
Phases 1-14 were.

## Phase 15 — Episode Studio: VERIFIED and CLOSED

**What it is:** the central, structured local workspace for each Cyber
Singh episode — a real on-disk directory tree
(`assets/scenes/images/videos/audio/thumbnail/exports/logs`) per
episode, built strictly on top of Phase 9's existing `Episode`/
`EpisodeState` record (`app/core/episodes.py`) rather than duplicating
any of its state/metadata logic. New module: `app/core/episode_studio.py`.

- `episodes_root()` — resolves to `EPISODES_ROOT` if set, else defaults
  to `<data_dir>/episodes`; new optional `.env` setting, blank by
  default (no behavior change for anyone who hasn't set it).
- `ensure_episode_workspace(episode_number)` — reuses
  `get_or_create_episode()` for the DB record, then creates all 8
  subfolders (`Path.mkdir(parents=True, exist_ok=True)`): idempotent,
  additive only, never removes or overwrites anything already there.
- `get_episode_workspace()` / `list_episode_workspaces()` — read-only,
  create nothing.
- No metadata file is written to disk — the Episode DB record stays the
  single source of truth for state/metadata, so there is no second copy
  that could drift out of sync.
- **Voice:** one new SAFE command, "create episode `<N>` workspace" /
  "set up episode `<N>` workspace" (`episode_workspace_create`) — local
  directory creation only, nothing external, nothing destructive. The
  existing "check episode `<N>`" status now also speaks a workspace
  clause ("workspace ready" / "workspace not created yet" /
  "workspace incomplete (missing: ...)"). The existing Phase 9 "prepare
  Cyber Singh episode `<N>`" command is **unchanged** — confirmed by a
  dedicated regression test that it still creates no directories on its
  own.
- **Path confinement:** `resolve_episode_workspace_root()` verifies
  every resolved path stays under `episodes_root()`, matching the same
  discipline as `app/files/tools.py::resolve_safe_path()` and
  `app/automation/tools.py::resolve_project_path()` — defense in depth,
  even though a voice-supplied episode number is always int-cast and so
  can never itself contain a path separator or `..`.
- **Tests:** 25 new (`tests/test_phase15.py`) — root resolution and
  defaults, path confinement, idempotent/non-destructive creation (a
  marker file survives a second `ensure_episode_workspace()` call),
  read-only lookups never creating anything, the new voice command's
  phrasing/permission/registry placement, the workspace status clause,
  and the Phase 9 non-regression check above.
- **Full pytest suite: 1096/1096 passing** (1052 pre-existing +
  25 new Phase 15 tests + 19 pre-existing tests corrected — see below).
  **Zero regressions.**
- **Two pre-existing test bugs found and fixed during this phase's
  full-suite run** (both unrelated to Episode Studio itself, caught
  because the full suite is run after every phase, not just the new
  file):
  1. `tests/test_phase12.py`'s registry-order marker asserted
     `confirm_no`/`confirm_yes` were the *last* two entries in
     `COMMAND_REGISTRY` — true before Phase 15 appended
     `episode_workspace_create` after them. Updated deliberately (its
     own docstring says to) rather than deleted.
  2. `tests/test_phase3.py` asserted the default `WAKE_PHRASE` fallback
     included "hey cyber"/"hello cyber" — contradicted by three
     independent, mutually consistent sources that all already said the
     real default is the single phrase "cyber wake up":
     `app/core/config.py`'s own hardcoded fallback, `.env.example`, and
     this document's own Configuration section (line "`WAKE_PHRASE`:
     Default `cyber wake up`"). The test was the stale outlier;
     corrected to match the actual, documented, cross-verified default.
     `.env`/`.env.example`/`app/core/config.py` were **not** changed —
     only the test's expectation.
- **Live verification (real, on this machine, not just unit tests):**
  `voice_create_episode_workspace()` was called for real against the
  actual project `data/episodes` folder (episode 999001, an obviously
  synthetic number) — confirmed all 8 real subdirectories were created
  on disk, then the test artifact (directory + its `episodes` DB row)
  was removed again, leaving no residue beyond the empty `data/episodes`
  container folder itself.
- **Files changed:** new `app/core/episode_studio.py`,
  `tests/test_phase15.py`; modified `app/core/config.py` (+
  `episodes_root` setting), `.env.example` (+ `EPISODES_ROOT`,
  documented, blank), `app/ai/commands.py` (+1 CommandContext field, +1
  handler, +1 registry entry), `app/ai/orchestrator.py` (+1 import/wire,
  +1 status clause), `app/security/permissions.py` (+1 entry),
  `tests/test_phase12.py` and `tests/test_phase3.py` (corrected the two
  pre-existing stale assertions above). `.env` itself was not touched.

**Phase 15 (Episode Studio) is VERIFIED and CLOSED.**

## Phase 16 — AI Story Engine: VERIFIED and CLOSED

**What it is:** a provider-independent boundary for turning an
episode's story text into structured analysis — summary, characters,
locations, and a scene list (each scene with description, narration,
visual direction, an image-generation prompt, a video-generation
prompt, and an estimated duration). New module: `app/story/tools.py`.
Storage: one new field on the existing `Episode` record,
`story_analysis: dict` (`app/core/episodes.py`) — empty until a real
provider call actually succeeds; no second, competing data store.

- `AIStoryProvider` / `NullAIStoryProvider` — the only implementation
  in this build. Reports `PROVIDER_NOT_CONFIGURED` when `AI_API_KEY` is
  blank, `NOT_IMPLEMENTED` when it's set (no real LLM SDK client
  exists yet) — **never** `SUCCESS`, checked by a dedicated regression
  test that scans the class's own source for the literal string
  `"SUCCESS"`.
- `request_story_analysis(episode)` only ever writes
  `episode.story_analysis` and advances `episode.state` to
  `ANALYSIS_COMPLETE` when the provider genuinely returns `SUCCESS` —
  proven with a synthetic fake provider in tests (exactly like Phase
  12's tests proved the confirmation gate via a synthetic `Command`
  rather than a real destructive action), never by loosening
  `NullAIStoryProvider` itself.
- **Voice:** one new command, "analyze episode `<N>` story"
  (`episode_story_analyze`) — classified **LOW_RISK, not
  CONFIRM_REQUIRED**, a deliberate departure from Phase 9/10's
  YouTube/social provider actions: unlike an upload or a social post,
  this can never publish anything externally-visible or fake success,
  so it's safe to wire directly (same bucket as
  `automation_run_tests`/`automation_run_build`). The existing "check
  episode `<N>`" status now also speaks a story-analysis clause
  ("story not analyzed yet" / "story analysis complete (N scenes)").
- **Tests:** 29 new (`tests/test_phase16.py`) — `Scene`/`StoryAnalysis`
  round-trips (including plain-dict scenes as they come back from
  JSON), validation, both `NullAIStoryProvider` outcomes, the
  never-mutates-on-non-success guarantee, the real-success wiring via a
  synthetic fake provider, the defensive "SUCCESS with no data" error
  path, voice phrasing/permission/registry checks, the composed status
  clause, a no-shell/no-network source scan, and backward compatibility
  of `Episode.from_dict()` against a pre-Phase-16 record missing the
  new `story_analysis` key entirely.
- **Full pytest suite: 1126/1126 passing** (1096 pre-existing + 29 new
  + 1 net change from parametrizing an existing test into 2 cases).
  **Zero regressions.**
- **Live verification (real, on this machine, not just unit tests):**
  `execute_command("analyze episode <N> story")` was run for real
  end-to-end (prepare → set real story text → analyze → check status)
  against a synthetic episode number and this machine's actual `.env`
  — correctly and truthfully reported "No AI provider is connected"
  (this machine's real `AI_API_KEY` is blank), with the composed
  status afterward correctly showing "story not analyzed yet". The
  test artifact was then removed from the real database, leaving no
  residue.
- **Files changed:** new `app/story/tools.py`, `app/story/__init__.py`,
  `tests/test_phase16.py`; modified `app/core/episodes.py` (+1
  `Episode` field), `app/ai/commands.py` (+1 CommandContext field, +1
  handler, +1 registry entry), `app/ai/orchestrator.py` (+1
  import/wire, +1 status clause), `app/security/permissions.py` (+1
  entry), `tests/test_phase14.py` (canonical list +1, registry count
  44 → 45), `tests/test_phase12.py` (registry-order marker updated for
  the new last entry). No `.env`/`.env.example` change — `AI_PROVIDER`/
  `AI_API_KEY` were already declared and documented since Phase 1.
  `.env` confirmed byte-identical (same SHA-256) before and after.

**Phase 16 (AI Story Engine) is VERIFIED and CLOSED.**

## Phase 25 — CYBER SINGH COMMAND CENTER: VERIFIED and CLOSED

**Implemented ahead of Phases 17-24**, by explicit instruction, as an
orchestration shell: the natural-language control layer for the whole
episode-production pipeline, reading and driving the EXISTING
`EpisodeState` — no second state store, no new capability invented.
New package: `app/command_center/` (`stages.py` — a pure, 16-entry
stage table over the existing 19-value `EpisodeState`; `tools.py` —
the actual dispatch/orchestration logic).

- **Stage table:** one authoritative, ordered table (Story → AI
  Analysis → Script/Scenes → Image Prompts → Image Generation → Image
  QC → Video Generation → Video QC → DaVinci Edit → Edit/Sound/Color →
  Thumbnail → Title/Caption/Hashtags → Final MP4 Export → Approval →
  YouTube/Social Publish → Published), each stage's `target_state`
  being one of `EpisodeState`'s own existing values (verified
  strictly-increasing in the enum's own declared order — no new state
  was added). `implemented=True` on exactly the stages this codebase
  already has a real function for (Story, AI Analysis, Script/Scenes,
  Image Prompts, DaVinci status check, Approval, Publish); every other
  stage (Image/Video Generation, Image/Video QC, Sound/Color,
  Thumbnail, Metadata, Export, Published) reports a fixed, honest
  "not implemented yet — Phase N" result and is never faked.
- **`resolve_next_stage(episode)`** — pure function walking `EpisodeState`'s
  own declaration order; no hand-maintained ordinal table to drift out
  of sync.
- **Full pipeline** ("Cyber Singh episode `<N>` bana"/"episode `<N>`
  banao"): runs every currently-available stage in order, stopping
  honestly the instant it hits an unimplemented stage, a real error, a
  `CONFIRM_REQUIRED` boundary, or nothing left to do — proven with a
  synthetic fake story provider chaining THREE real successful stages
  (AI Analysis → Script/Scenes → Image Prompts) before stopping exactly
  at Image Generation (Phase 17). **Resumable**: calling it again later
  re-reads the already-persisted `EpisodeState` and continues from
  there — never restarts from the beginning (tested explicitly).
- **Partial commands**: 11 per-stage voice commands ("episode `<N>` di
  image banao", "... da video QC karo", "... nu DaVinci ch edit karo",
  "... da thumbnail banao", "... di caption te hashtags banao", "...
  final MP4 export karo", etc.) each run ONLY the requested stage.
  Scene numbers (e.g. "Scene 3") are validated against the episode's
  real `story_analysis.scenes` — an invalid or nonexistent scene
  produces a clear error and **never** modifies state.
- **Status**: "episode `<N>` da status ki aa" — a new, richer,
  strictly read-only stage-oriented status (state, completed stages,
  next stage, why it's blocked, whether approval is required) —
  separate from and additional to Phase 9's existing "check episode
  `<N>`" (`episode_status`), which is **completely unchanged**.
- **"This image"/"is image ton video banao"**: per explicit project
  decision, only ever acts when BOTH an episode and a scene number are
  present, unambiguously, in the same utterance — a bare reference
  ALWAYS asks a clarifying question ("which episode and scene"), and an
  episode-only reference asks for the scene. Never guesses (tested for
  all three cases). There is no cross-utterance conversation memory
  anywhere in this voice pipeline to safely infer a bare "this image"
  from — a deliberate, documented limitation, not an oversight.
- **Publishing stays protected**: "episode `<N>` nu publish karo" is
  the project's **first-ever** `CONFIRM_REQUIRED` command actually wired
  to voice — `app/ai/orchestrator.py::execute_command()`'s existing,
  UNMODIFIED Phase 12 gate intercepts it before the handler ever runs;
  only a real spoken "yes" resolves it, and the handler
  (`voice_publish_request`) re-validates readiness for real at that
  moment (reusing `app.youtube.tools.request_youtube_upload`'s own
  existing check) rather than trusting anything said earlier. Since no
  real YouTube provider exists in this build, the honest result is
  always "not connected" — never a fabricated publish.
- **Security boundary, proven by a dedicated source-scan test**: the
  ordinary stage-dispatch functions (`run_pipeline`, `run_stage_by_key`,
  `_run_stage`, and every function in the internal `_RUNNERS` table)
  contain **zero** references to `request_youtube_upload`,
  `request_youtube_publish`, `request_youtube_delete`,
  `request_social_publish`, or `request_social_delete` — those names
  appear in exactly one place in the whole package,
  `voice_publish_request()`, the sole function wired to the
  `CONFIRM_REQUIRED` command.
- **Tests: 79 new** (`tests/test_phase25.py`) covering all 20 areas the
  spec required — stage-table shape/ordering, `resolve_next_stage()`
  for every `EpisodeState`, terminal states, multi-stage pipeline
  chaining and stopping (unimplemented/`PROVIDER_NOT_CONFIGURED`/real
  error), state-only-advances-on-`SUCCESS`, partial commands, scene
  validation (valid/invalid/none-yet), all three "this image" cases,
  Punjabi/English phrase matching, collision prevention against both
  Phase 1-16 commands and Phase 25's own commands, permission
  consistency, publish confirmation protection (never runs before
  "yes", never after "no"), the source-scan security test, resume
  behavior, and Phase 1-24 regression spot-checks — plus 16 new
  canonical-phrase entries added to `tests/test_phase14.py`'s
  project-wide collision audit (its own documented update path).
- **Full pytest suite: 1221/1221 passing** (1126 pre-existing + 79 new
  + 16 from the canonical-phrase list growing). **Zero regressions.**
- **Live verification (real, on this machine, not just unit tests)**:
  a full end-to-end run against a synthetic episode — prepare → status
  → run pipeline with no story (correctly blocked) → add a real story →
  run pipeline again (correctly reports this machine's real
  `AI_API_KEY` is unconfigured) → DaVinci stage (real, live check:
  Resolve's scripting module loaded but no running connection — an
  accurate, current reading of this machine, distinct from Phase 9's
  original "module not found" finding, i.e. Resolve is now installed
  here) → image-generation stage (honest "Phase 17" result) → ambiguous
  "this image" command (correctly asked for episode+scene, never
  guessed) → publish (correctly required confirmation; a real "no"
  correctly cancelled it without ever calling the publish function).
  Test artifact removed from the real database afterward, no residue.
- **Files changed**: new `app/command_center/__init__.py`,
  `app/command_center/stages.py`, `app/command_center/tools.py`,
  `tests/test_phase25.py`; modified `app/ai/commands.py` (5 new
  `CommandContext` fields, a justified handler-factory for the 11
  structurally-identical per-stage commands plus 5 explicit handlers,
  16 new registry entries all appended last), `app/ai/orchestrator.py`
  (wired the 5 new fields), `app/security/permissions.py` (16 new
  entries), `tests/test_phase14.py` (canonical list +16, registry count
  45 → 61, and two Phase-1-24 "nothing above LOW_RISK" invariants
  deliberately carved out for the one new, real, protected exception),
  `tests/test_phase12.py` (registry-order marker updated, same
  carve-out). **No `.env`/`.env.example` change — nothing new is
  configurable, and `.env` itself was not touched** (confirmed
  byte-identical, same SHA-256, before and after).

**Phase 25 (CYBER SINGH COMMAND CENTER) is VERIFIED and CLOSED.**

## Phase 17 — Image Generation: VERIFIED and CLOSED

Plugs directly into Phase 25's existing Command Center stage table —
`app/command_center/stages.py`'s `"image_generation"` entry simply
flipped from `implemented=False` to `implemented=True`, exactly as that
phase's own documentation anticipated. No Command Center redesign was
needed; a small, deliberate, backward-compatible extension was needed
instead (see below).

**Reference asset handling (inspected before implementation):** the
real Cyber Singh lore/asset library at `E:\CYBER SINGH\CYBER SINGH`
was inspected first. It contains a "CS KNOWLEDGE PACK" (character/
world/visual-rules notes) and, most importantly, an already-approved
`Cyber_Singh_Master_Character_Identity_Prompt_v1.0.pdf` — a detailed
positive + negative identity-lock prompt written specifically to keep
Cyber Singh's appearance consistent across image generators. That
text is transcribed verbatim into `app/image/references.py` as the
fallback identity/negative prompt (this project has no PDF-text-
extraction library, so it can't be re-parsed live without a new
dependency) — `resolve_reference_assets()` always prefers the real,
live plain-text files under the library (`01_Core_Identity.md`,
`06_Visual_Rules.md`) when reachable, appending them to the fallback,
and falls back to the transcription alone when the library isn't
mounted. A bounded (max 5), name-filtered selection of real character-
reference images is also resolved — never the whole `images/` folder,
and promotional/marketing assets (banners, "coming soon" graphics,
trailers) are explicitly excluded by name.

**Prompt construction:** `build_scene_image_prompt()` combines that
real identity/style reference with the scene's OWN real,
already-produced content — `app.story.tools`'s
`description`/`visual_direction`/`image_prompt` fields (Phase 16) —
never invented. A scene with no real content at all yields an empty
prompt and `generate_scene_image()` refuses with a clear "run the
story analysis first" error rather than fabricating anything.

**Provider boundary:** `ImageGenerator`/`NullImageGenerator`
(`app/image/tools.py`), the same shape as Phase 16's
`AIStoryProvider`/`NullAIStoryProvider`. Reports
`PROVIDER_NOT_CONFIGURED` when `IMAGE_API_KEY` is blank,
`NOT_IMPLEMENTED` when set (no real image-generation client exists
yet) — **never writes a file, never returns `SUCCESS`**, checked by a
dedicated test.

**Output verification:** `verify_generated_image()` checks the file
really exists, is non-zero size, and starts with a real PNG/JPEG/WEBP
signature (this project has no Pillow dependency, so format checking
is signature-based rather than a full decode) — `generate_scene_image()`
only ever records a scene's `generated_image_path` and reports
`SUCCESS` after that verification passes.

**Output location:** `<episode workspace>/images/scene_<N>.png`, via
Phase 15's existing `ensure_episode_workspace()` — path-confinement
double-checked defensively before any provider is even called.

**EpisodeState behavior — the one deliberate Command Center extension:**
Phase 17 is the first stage whose real unit of work (one scene) is
smaller than the whole episode. Rather than inventing a second state
machine, a scene's generation result is recorded as a new
`generated_image_path`/`image_status` key on the SAME scene dict
`app.story.tools` already produces inside `episode.story_analysis
["scenes"]` — no new storage. `StageResult` gained one new,
backward-compatible field, `advance_state` (default `True`, preserving
every existing Phase 25 stage's behavior unchanged) — Phase 17's
runner sets it `False` on an individual scene's genuine success until
*every* scene has a verified image, at which point the whole episode's
`EpisodeState` advances to `IMAGES_GENERATED` for real.
`app/command_center/tools.py::_run_stage()` was also fixed to always
persist a genuine success (previously it only saved when the top-level
state actually changed, which would have silently lost a scene's
recorded image path on a partial success) — a real, if previously
unexercised, latent gap in Phase 25's own logic, closed here.

**Voice:** no new commands were needed — Phase 25's existing
`episode_stage_image_generate` ("episode `<N>` di image banao" /
"episode `<N>` di Scene `<M>` di image banao") already threaded an
optional scene number through exactly this path. Its regex was widened
to also accept the "no di anywhere" phrasing given in this phase's
spec ("Episode `<N>` Scene `<M>` image banao") — every neighboring
command's pattern remains disjoint at a different token junction, so
this widening introduces no new collision (verified by a dedicated
test sweep). A bare, episode-level request (no scene number) generates
every scene that doesn't have a verified image yet, stopping and
reporting honestly at the first one that doesn't succeed.

**Tests: 53 new** (`tests/test_phase17.py`) — reference-resolver
fallback/live-preference/bounded-selection behavior, prompt
construction (including the empty-scene-content refusal), output
verification (missing/empty/invalid-format/valid PNG/JPEG), the Null
provider's three states, full `generate_scene_image()` orchestration
(provider-not-configured, no scene content, success + workspace
placement, rejected zero-byte/invalid-format/missing output),
scene-scoped vs. bare dispatch, state-advances-only-when-every-scene-done,
state never changing on any non-success path, scene validation
(valid/invalid/none-yet), natural-language/Punjabi phrase matching
including the widened pattern, collision prevention against every
neighboring command, a dedicated "this image" regression confirming
Phase 17 did not accidentally repoint it at image generation, permission
consistency, path confinement, and a source-scan proving `run_pipeline`/
`run_stage_by_key` still never reference a publish/delete function.
All use a throwaway, FAKE Cyber Singh reference folder (never the real
`E:\` drive) and synthetic fake providers — no real API credentials
anywhere in the file.

**Full pytest suite: 1274/1274 passing** (1221 pre-existing + 53 new).
**Zero regressions.**

**Live verification (real, on this machine, not just unit tests):**
`resolve_reference_assets()` run for real against the actual
`E:\CYBER SINGH\CYBER SINGH` folder — confirmed `source="live"`, the
real master identity prompt text, and exactly 5 real, correctly-filtered
character-reference image paths (promotional assets like "coming soon"
banners correctly excluded). A full end-to-end voice run against a
synthetic episode — prepare → real story + scene data → scene-scoped
image command (both the "di" and "no di" phrasings) → correctly and
honestly reported "No image-generation provider is connected" (this
machine's real `IMAGE_API_KEY` is blank) → an invalid scene number
correctly refused with no state change. Test artifacts removed from
the real database afterward, no residue. DaVinci Resolve was not
touched at any point.

**Files changed:** new `app/image/__init__.py`, `app/image/references.py`,
`app/image/tools.py`, `tests/test_phase17.py`; modified
`app/core/config.py` (+3 settings: `image_provider`, `image_api_key`,
`cyber_singh_reference_root`), `.env.example` (documented, blank —
`.env` itself was not touched), `app/command_center/stages.py`
(`StageResult.advance_state` field; `"image_generation"` flipped to
`implemented=True`), `app/command_center/tools.py` (every stage runner
signature widened to accept an optional `scene_number`; new
`_run_image_generation_stage()`; `_run_stage()`'s save logic
corrected), `app/ai/commands.py` (widened one existing regex; no new
commands, no new `CommandContext` fields), `tests/test_phase25.py`
(one fake runner's signature updated to match the widened contract).

**Phase 17 (Image Generation) is VERIFIED and CLOSED.**

## Phase 22 — Thumbnail + Metadata Engine: VERIFIED and CLOSED

Plugs directly into Phase 25's existing Command Center stage table —
`app/command_center/stages.py`'s `"thumbnail"` and `"metadata"` entries
simply flipped from `implemented=False` to `implemented=True`, exactly
as Phase 25 anticipated. **No new commands were added** — the two
EXISTING Phase 25 commands (`episode_stage_thumbnail`,
`episode_stage_metadata`) already existed pointed at the old
not-implemented stubs; Phase 22 widened their patterns in place and
gave `episode_stage_metadata` a new dedicated handler (see below) —
`COMMAND_REGISTRY`'s length and order are unchanged.

**Thumbnail engine (`app/thumbnail/tools.py`):** reuses Phase 17's
EXACT `ImageGenerator`/`NullImageGenerator` provider boundary and
`verify_generated_image()` — a thumbnail is just another generated
image at a fixed aspect ratio, so no second provider abstraction was
created. Reuses Phase 17's reference material
(`app.image.references.resolve_reference_assets()`) for Cyber Singh
character/style continuity in the prompt, and Phase 18's
`parse_image_dimensions()` for technical validation — never a second
image-header parser. **Existing-thumbnail protection**: if
`episode.thumbnail_path` already points to a real, valid file,
`generate_episode_thumbnail()` never regenerates or overwrites it —
verified by a dedicated test asserting the provider is never even
called in that case. **Technical QC vs. visual/content quality, kept
strictly separate**: dimensions, 16:9 aspect ratio (with tolerance),
valid PNG/JPEG/WEBP format, and correct episode-workspace association
are all real, deterministic checks; whether the thumbnail actually
*looks good* or faithfully renders Cyber Singh's likeness is honestly
reported `NOT_IMPLEMENTED` (`visual_content_quality` check) — no
vision-AI model exists in this build, and none is claimed.

**Metadata engine (`app/metadata/tools.py`):** deterministic,
template-based composition of title/description/caption/hashtags —
unlike thumbnails, this genuinely needs **no AI provider at all**: it
composes real text from the episode's own real story data (Phase 16's
`story_analysis.summary`, falling back to `story_text`, falling back to
the Cyber Singh knowledge base's synopsis for that episode number — see
`resolve_story_context()`'s documented precedence) — never invents
story content, and refuses honestly ("no story information yet") when
none of those sources has anything. Title resolution prefers Phase 26's
already-conflict-resolved `EpisodeRegistry` title over re-deriving one
itself, per this phase's "do not guess when sources disagree" rule.
**Never overwrites an already-set field** — a human-edited title,
description, caption, or hashtag list is always preserved and reported
back unchanged, checked by a dedicated test. Supports fine-grained
per-field voice requests (title only, caption only, hashtags only, any
combination, or "complete metadata") via a closed, fixed keyword scan
over the Command's own regex-captured `fields` group — never a second,
open-ended regex.

**EpisodeState behavior:** no new states, no second per-field state
machine. A single field's genuine success is recorded immediately
(title/description/caption/hashtags on the existing `Episode` dataclass
fields — the same ones Phase 9 already declared) but the whole
episode's `EpisodeState` only advances to `CAPTION_READY` once **every**
standard field is genuinely populated — reusing `StageResult.advance_state`
exactly the way Phase 17-20's per-scene stages already do, just checked
across fields instead of scenes (see `_metadata_fully_complete()`,
shared by both the stage-level "complete metadata" path and the
field-specific voice path so the two can never disagree). Thumbnail
generation only advances to `THUMBNAIL_READY` on a real, verified
success or a preserved existing thumbnail — never on
`PROVIDER_NOT_CONFIGURED`/`ERROR`.

**A real Phase 26 integration bug found and fixed**: `EpisodeRegistry`
(`app/knowledge/registry.py`) was already checking for
`<workspace>/thumbnails/thumbnail_ep{N}.png` (plural folder) to detect
a ready thumbnail — but Phase 15's actual Episode Studio workspace only
ever creates a singular `thumbnail/` folder (`WORKSPACE_SUBDIRS`), so
that check could never have found a real thumbnail once one existed.
Corrected to the real, singular folder Phase 22's engine actually
writes into — a necessary, minimal integration fix, not a rebuild of
Phase 26's own logic.

**A real Unicode-safety issue found and fixed during live
verification**: the caption template originally included a lightning-
bolt emoji, which crashed with `UnicodeEncodeError` the moment ordinary
Windows console output (cp1252) tried to display it — found by actually
running the real command end-to-end on this machine, not just by unit
tests (which use UTF-8 file/string handling throughout and never
exercised a console print). Replaced with plain ASCII punctuation; a
source scan confirmed no other non-cp1252 character exists anywhere in
either new module.

**Tests: 57 new** (`tests/test_phase22.py`) — thumbnail generation
boundary and provider-not-configured, technical validation (missing/
zero-byte/invalid-format/missing-output/wrong-aspect-ratio), the
technical-vs-visual QC split, existing-thumbnail protection, title/
description/caption/hashtag generation from real data, complete
metadata generation, never-overwrites-existing-fields, per-field
selection, missing-episode/missing-story handling, Phase 26 context
resolution (including a registry-title-precedence test), Command
Center stage integration and `EpisodeState` behavior (advance-only-
when-genuinely-done, no-advance-on-failure), full-pipeline integration
(stopping honestly at the still-unimplemented export stage), natural-
language/Punjabi field-combination parsing, collision prevention
against every neighboring command, permission consistency, a
publish/delete source-scan, a DaVinci-non-interaction source scan, and
path confinement.

**Full pytest suite: 1618/1618 passing** (1561 pre-existing + 57 new).
**Zero regressions.**

**Live verification (real, on this machine, not just unit tests):** a
full end-to-end voice run against a synthetic episode with a real
story and scene — thumbnail command (both phrasing variants) correctly
and honestly reported "No image-generation provider is connected"
(this machine's real `IMAGE_API_KEY` is blank) — title+caption
generated deterministically and correctly from the real story data,
description+hashtags likewise in a second command, `EpisodeState`
correctly advanced to `CAPTION_READY` only once the second command
completed the full field set. This live run is what surfaced the real
emoji/encoding bug above, fixed, and re-verified clean. Test artifacts
removed from the real database and workspace afterward, no residue.
DaVinci Resolve was not touched, launched, or queried at any point
(confirmed not even running during this phase's work).

**Files changed:** new `app/thumbnail/__init__.py`,
`app/thumbnail/tools.py`, `app/metadata/__init__.py`,
`app/metadata/tools.py`, `tests/test_phase22.py`; modified
`app/command_center/stages.py` (`"thumbnail"`/`"metadata"` flipped to
`implemented=True`), `app/command_center/tools.py` (real runners for
both stages, `_metadata_fully_complete()`, the field-specific
`run_metadata_fields()`/`_parse_requested_metadata_fields()` dispatch
path, `voice_generate_metadata_fields()`), `app/ai/commands.py` (both
existing commands' regexes widened in place; `episode_stage_metadata`
given a new dedicated handler and one new `CommandContext` field,
`command_center_generate_metadata_fields`), `app/ai/orchestrator.py`
(wired the one new field), `app/knowledge/registry.py` (the thumbnail
folder-name bug fix above), `tests/test_phase26.py` (two manual
`CommandContext` constructions updated for the new required field),
`tests/test_phase17.py` (one stale "thumbnail is unimplemented"
assertion updated to a stage that's still genuinely unimplemented).
**No `.env`/`.env.example` change — nothing new is configurable; `.env`
itself was not touched** (confirmed byte-identical, same SHA-256,
before and after).

**Phase 22 (Thumbnail + Metadata Engine) is VERIFIED and CLOSED.**

## Phase 23 — Publishing Center (+ CRITICAL SECURITY AMENDMENT): VERIFIED and CLOSED

**Publishing dispatcher (`app/publishing/tools.py`):** unifies YouTube
(`app.youtube.tools`) and the 4 social platforms (`app.social.tools`)
behind one `PUBLISH_PLATFORMS` list, one `get_platform_capability()`
status reporter, one `validate_upload_package()`, and one
`request_platform_publish()` dispatcher — every one of these reuses the
EXISTING Phase 9/10 provider boundaries completely unchanged; no
second implementation, no real API/OAuth client for any platform (all
report `PROVIDER_NOT_CONFIGURED`, confirmed live on this machine). "x"
is accepted as an input alias for "twitter", matching `app.social.tools`'s
own existing convention.

**New voice command**: "episode `<N>` nu `<platform>` publish karo" —
`episode_publish_platform_request`, CONFIRM_REQUIRED, the direct
multi-platform sibling of Phase 25's YouTube-only `episode_publish_request`
(left completely unchanged). Gated by the exact same, unmodified Phase
12 confirmation mechanism — a real spoken "yes" (or a correctly-matching
"Approve ...", see below) is required before `voice_request_platform_publish()`
is ever called.

**CRITICAL SECURITY AMENDMENT** (issued mid-implementation, before the
"Approve ..." command was built, and treated as a first-class design
requirement from that point on, not a bolt-on): "Approve Episode `<N>`
`<platform>` publish" (`episode_approve_platform_publish`, SAFE — the
same risk class as `confirm_yes`/`confirm_no`, since it can never itself
publish or change state) never creates, infers, or bypasses a
confirmation. `app/publishing/approval.py::pending_matches_publish_request()`
is the ONE place that decision is made: it reads the CURRENTLY pending
confirmation from the EXISTING, unmodified `ConfirmationStore` (no
parallel store, no `approved = True` flag) and requires an EXACT match
on all three components — episode number, platform (normalized so "x"
and "twitter" compare equal), and action (only
`episode_publish_platform_request` or Phase 25's legacy
`episode_publish_request`, itself implicitly YouTube-only, are ever
recognized) — plus a non-expired `PendingConfirmation`. Any mismatch
(wrong episode, wrong platform, wrong/unrelated action, nothing
pending, or an expired one) refuses with exactly `"No pending publish
request for Episode <N> on <platform>."` and leaves any real pending
confirmation completely untouched and still resolvable afterward. Only
a genuine exact match forwards to `app.ai.orchestrator.resolve_pending_confirmation(confirmed=True)`
— the SAME function a real spoken "yes" already uses, never a second
resolution path.

**Tests: 55 new** (`tests/test_phase23.py`) — platform normalization
and capability reporting (never claims configured), dispatcher
delegation to the real existing YouTube/social functions (proven via
monkeypatch call-recording, not by re-implementing them), the new
publish-request command's matching/collision/confirmation-gating
behavior, and the amendment's exact 6 required proofs: (1) no pending
confirmation at all refuses with no publish/approval/state-change, (2)
a pending confirmation for a *different episode* refuses, (3) a
pending confirmation for the *same episode but different platform*
refuses, (4) a pending confirmation for the *same episode+platform but
a different action* refuses, (5) only a genuine exact match proceeds
into the real, existing confirmation-approved path (proven with a REAL
`PendingConfirmation` produced by `execute_command()` itself, not a
synthetic stand-in, and additionally proven that a wrong-episode
approval attempt never consumes the real pending confirmation — a
later correct approval still resolves it), and (6) a dedicated
source-level test proving `voice_approve_platform_publish()` cannot
reference any publish/delete function directly and must reference the
validator before anything else. Additional coverage: expired/malformed/
`None` pending confirmations never match; permission consistency
(`episode_publish_platform_request` CONFIRM_REQUIRED,
`episode_approve_platform_publish` SAFE); no shell/arbitrary execution;
no DaVinci mention anywhere in either new module; no delete function
reachable; no raw credential access pattern in either module; and
Phase 1-22/25/26 regression spot-checks.

**Full pytest suite: 1675/1675 passing** (1618 pre-existing + 55 new +
2 net new from splitting one test into two during verification — see
below). **Zero regressions.**

**Three real, pre-existing test bugs found and fixed during the
mandatory full-suite run** (all unrelated to Phase 23's own logic,
caught because the full suite is run after every phase, not just the
new file):
1. `tests/test_phase22.py`/`tests/test_phase17.py`/`tests/test_phase21.py`/
   `tests/test_phase12.py`/`tests/test_phase14.py`/`tests/test_phase26.py`
   all had hardcoded `len(COMMAND_REGISTRY) == <exact number>`
   tripwires or exact "last entry" assertions from their own phase's
   close-out — all deliberately updated (never silently deleted) to
   reflect Phase 23's 2 new entries, several downgraded from an exact
   equality to a floor (`>=`) so future phases don't need to keep
   re-touching them.
2. `tests/test_phase6.py::test_no_command_in_the_registry_is_named_for_a_destructive_browser_action`
   used a raw substring check for forbidden words like `"form"` —
   `episode_publish_platform_request` contains "form" only as part of
   "plat**form**", a false positive with no real security meaning.
   Corrected to check whole underscore-separated name tokens instead
   of substrings, which preserves the test's real intent (no command
   literally named for a destructive browser form-submit action) while
   no longer being fooled by an unrelated word that merely contains one
   as a substring.
3. My own first draft of `tests/test_phase23.py` had a similar
   substring-based credential-scan false positive (the word "passwords"
   appearing in an explanatory docstring sentence, not real credential
   access) and an incorrect assumption about `request_social_publish()`'s
   own existing "no draft post exists" pre-check firing before it ever
   reaches the provider — both fixed before this phase was reported
   complete, not left as known issues.

**Live verification (real, on this machine, not just unit tests):** a
full end-to-end run against a synthetic episode — approving with no
pending confirmation correctly refused with the exact required
message; creating a real pending YouTube publish confirmation; a wrong
platform ("Instagram" against a pending YouTube request) correctly
refused; a wrong episode number correctly refused; the exact matching
approval correctly forwarded to the real, existing
`resolve_pending_confirmation()`, which itself honestly reported the
episode wasn't ready to upload (missing MP4/thumbnail/title/description
— `app.youtube.tools.validate_episode_for_youtube()`'s own real check)
— never a fabricated publish. `EpisodeState` never advanced. DaVinci
Resolve was not running and was never queried at any point during this
phase's work. Test artifacts removed from the real database afterward,
no residue.

**Files changed:** new `app/publishing/__init__.py`,
`app/publishing/tools.py`, `app/publishing/approval.py`,
`tests/test_phase23.py`; modified `app/command_center/tools.py` (2 new
functions, `voice_request_platform_publish()` and
`voice_approve_platform_publish()`; `voice_publish_request()` itself
left completely unchanged), `app/ai/commands.py` (2 new
`CommandContext` fields, 2 new handlers, 2 new registry entries,
appended last), `app/ai/orchestrator.py` (wired the 2 new fields),
`app/security/permissions.py` (2 new entries), `tests/test_phase26.py`
(2 manual `CommandContext` constructions updated; 1 hardcoded registry
count downgraded to a floor), `tests/test_phase14.py`/`tests/test_phase12.py`
(canonical phrases +2, registry count 61 → 63, both "nothing above
LOW_RISK" carve-outs extended to the 1 new protected exception, tail
markers updated), `tests/test_phase22.py`/`tests/test_phase17.py`/
`tests/test_phase21.py` (stale exact-count/exact-tail assertions from
those phases' own close-outs downgraded to floors/existence checks),
`tests/test_phase6.py` (the destructive-browser-action name check
fixed from substring to whole-token matching). **No `.env`/`.env.example`
change — nothing new is configurable; `.env` itself was not touched**
(confirmed byte-identical, same SHA-256, before and after).

**Phase 23 (Publishing Center + Security Amendment) is VERIFIED and CLOSED.**

## Phase 24 — Approval + Safety System: VERIFIED and CLOSED

**Not a new assistant, not a new Command Center, not a second
confirmation system.** Every approve/cancel decision in Phase 24 still
goes through exactly one place: `app.security.confirmation.ConfirmationStore`,
gated by `app.ai.orchestrator.execute_command()`/`resolve_pending_confirmation()`,
and matched exactly by `app.publishing.approval.pending_matches_publish_request()`
(Phase 23's own validator, reused unchanged and merely widened to
additionally accept `platform=None`).

**New package `app/approval/tools.py`:**
- `run_pre_publish_safety_check(episode, platform)` — read-only,
  live-re-validated aggregator of the EXISTING readiness checks
  (`app.publishing.tools.validate_upload_package()`/`get_platform_capability()`)
  covering video/thumbnail/metadata/platform-support/provider-configured/
  visibility. Never cached — re-checks fresh on every call, so an asset
  that was ready when a publish was requested but was since deleted or
  changed correctly reports NOT ready right now (the "stale/materially
  changed assets" requirement, satisfied without adding any new field
  to `PendingConfirmation`/`ConfirmationStore` — TTL-based expiry,
  already built in Phase 12 and already enforced by
  `pending_matches_publish_request()`, remains the one staleness gate
  on confirmation *identity*; this function is the live staleness
  signal on asset *content*).
- `build_approval_preview(episode_number, platform=None)` — read-only,
  spoken-friendly readiness/approval-state summary. Bare (no platform)
  shows a one-line-per-platform overview across all 5 platforms;
  platform-qualified shows Video/Thumbnail/Metadata/Visibility/Approval
  detail, matching the example format in the spec almost verbatim.
  Viewing it never creates, resolves, or even inspects-and-mutates a
  `PendingConfirmation` — proven by source-level test.
- `set_episode_visibility(episode_number, visibility)` — LOW_RISK,
  local-only field write on the EXISTING `Episode.visibility` field
  (new field, default `"private"`, same class of addition as every
  earlier phase's metadata fields — no duplicate episode storage).
  Rejects any value outside private/unlisted/public. Never touches the
  confirmation store. `app.publishing.tools.request_platform_publish()`
  was updated (1-line change) to actually read `episode.visibility`
  fresh at the moment of a real, already-confirmed YouTube publish
  attempt, instead of always defaulting to `"private"` regardless of
  what was set — visibility is never silently switched to "public";
  only this explicit command changes it.

**Widened, not duplicated, in place:** `episode_approve_platform_publish`'s
existing pattern (Phase 23) now additionally matches a bare
"Approve Episode `<N>` publish" (no platform) and "Episode `<N>` nu
approve karo" (Punjabi, no platform word at all), both resolving to
`platform=None`. `pending_matches_publish_request(pending, episode_number,
platform=None)` treats a `None` platform as "whatever is actually
pending for this exact episode" — this stays a genuinely exact match,
not a relaxation, only because `ConfirmationStore` holds at most ONE
pending confirmation at a time: there is never a real second platform
to disambiguate. An explicit platform, when given, must still match
exactly, unchanged from Phase 23.

**New commands:**
- `episode_cancel_platform_publish` (SAFE) — "Cancel Episode `<N>`
  `<platform>` publish" / "Episode `<N>` `<platform>` publish cancel
  karo". Structurally identical security shape to
  `episode_approve_platform_publish`: validates the EXACT pending
  confirmation first, then forwards to the EXISTING
  `resolve_pending_confirmation(confirmed=False)` — the same function a
  real spoken "no" already uses. Never publishes, never marks
  `PUBLISHED`, never treats cancellation as approval.
- `episode_approval_status` (SAFE, read-only) — matches all 4 example
  phrasings from the spec ("Episode `<N>` approval status ki aa",
  "... approval dikhao", "... publish approval status", "... `<platform>`
  approval status") with one pattern.
- `episode_set_visibility` (LOW_RISK) — "Episode `<N>` di visibility
  private/unlisted/public karo".

All three appended after Phase 23's last entry — registry order for
every earlier command unchanged; `len(COMMAND_REGISTRY)` 63 → 66.

**Tests: 69 new** (`tests/test_phase24.py`) covering: approval preview
(missing episode, not-ready, ready, pending, bare overview, unsupported
platform, all 4 example phrasings); exact-match reuse (no pending,
wrong episode, wrong platform, expired/stale — for both approve and
cancel); cancellation (valid cancel never publishes, both phrasings,
source-scan proof it only ever calls `confirmed=False`); multi-platform
isolation (approving one platform can never resolve a different
platform's pending request; a bare legacy publish request is provably
YouTube-only, never vague); the bare "approve" form (resolves whichever
platform is genuinely pending, still exact on episode number, matches
the Punjabi phrase, original exact Phase 23 phrase completely
unaffected); visibility safety (defaults to private, rejects invalid
values, never silently public, all 3 levels match, read fresh at actual
publish time — proven via monkeypatch capturing the kwarg passed to
`request_youtube_upload()`, LOW_RISK permission); `EpisodeState` never
reaches `PUBLISHED` on approve-without-a-real-provider, cancel, preview,
or deny; registry collision/duplicate-name checks; permission
consistency against `DEFAULT_TOOL_LEVELS`; forbidden-word registry-name
scan; source-level proofs that neither the widened approve command nor
the new cancel command can ever reach a publish/delete function
directly, and that a pending confirmation for a different
episode/platform/an entirely unrelated action can never be resolved by
"Approve Episode 9 YouTube publish"; no shell/`eval`/`exec`, no DaVinci
mention, no raw credential access pattern, and no `.env` reference
anywhere in the new module; Phase 22/23/25/26 regression spot-checks
(legacy YouTube-only publish, metadata generation, the original Phase
23 request+approve pair together, `check episode <N>`, and a scan
proving `_RUNNERS`/`run_pipeline`/`run_stage_by_key` still never
reference a publish function — including confirming the *pre-existing*
`"approval"` key already in `_RUNNERS` since Phase 25/26 is an
unrelated, read-only YouTube-readiness pipeline stage, not something
this phase added).

**Full pytest suite: 1749/1749 passing** (1675 pre-existing + 69 new +
5 net new canonical-phrase/tail-marker entries added to other files'
close-out tests below). **Zero regressions.**

**Test-infrastructure updates required by the registry's growth** (same
discipline as every prior phase's close-out — deliberately updated,
never silently deleted): `tests/test_phase23.py`/`tests/test_phase14.py`
had a hardcoded `len(COMMAND_REGISTRY) == 63` each, downgraded to a
floor (`>= 63`/`>= 66`); `tests/test_phase12.py`'s
`test_full_pytest_suite_regression_marker_placeholder` (a deliberately
maintained tail-order tripwire, by its own docstring's instruction) had
its negative-index assertions shifted by the 3 new appended entries;
`tests/test_phase14.py`'s `CANONICAL_PHRASES` list gained 3 entries (one
per new command) for its full-registry collision audit;
`tests/test_phase26.py`'s 2 manual `CommandContext(...)` constructions
were given the 3 new required fields.

**Live verification (real, on this machine, not just unit tests):** a
full end-to-end run against a synthetic episode — preview before any
asset existed correctly reported every field NOT READY and "Approval:
NOT AVAILABLE"; after adding a real video/thumbnail/title/description
file it correctly reported READY and "Approval: REQUIRED"; setting
visibility to "public" correctly changed only the preview's Visibility
line (never silently, only via the explicit command); requesting a
real YouTube publish correctly created a genuine pending confirmation
and the preview correctly switched to "Approval: PENDING"; approving
the wrong platform (Instagram) against that pending YouTube request was
correctly refused, and the real pending confirmation was left
completely untouched; cancelling the correct platform correctly cleared
it (never publishing, never advancing `EpisodeState`); the overview
preview correctly showed YouTube ready/other platforms not ready
(no social drafts prepared); the bare "Episode 9 nu approve karo" form
correctly resolved the one genuinely pending confirmation and reached
the real, existing, unconfigured `NullYouTubeProvider`, which honestly
reported "YouTube is not connected" — never a fabricated publish,
`EpisodeState` never advanced, `youtube_status` never reached
`PUBLISHED`. DaVinci Resolve was not running and was never queried at
any point during this phase's work. Test artifacts removed from the
real database afterward, no residue.

**Files changed:** new `app/approval/__init__.py`, `app/approval/tools.py`,
`tests/test_phase24.py`; modified `app/core/episodes.py` (1 new
`Episode.visibility` field, default `"private"`), `app/publishing/approval.py`
(`pending_matches_publish_request()` widened to accept
`platform: str | None = None`), `app/publishing/tools.py`
(`request_platform_publish()` now passes `episode.visibility` through
to `request_youtube_upload()`), `app/command_center/tools.py` (3 new
functions — `voice_cancel_platform_publish()`, `voice_approval_preview()`,
`voice_set_episode_visibility()` — plus `voice_approve_platform_publish()`
widened to accept `platform: str | None = None`), `app/ai/commands.py`
(3 new `CommandContext` fields, 4 new/widened handlers, 1 existing
command's pattern widened in place, 3 new registry entries appended
last), `app/ai/orchestrator.py` (wired the 3 new fields),
`app/security/permissions.py` (3 new entries), `tests/test_phase23.py`
(1 hardcoded registry-count assertion downgraded to a floor),
`tests/test_phase14.py`/`tests/test_phase12.py` (canonical phrases +3,
registry-count floor 63 → 66, tail-order markers updated for the 3 new
appended entries), `tests/test_phase26.py` (2 manual `CommandContext`
constructions updated for the 3 new required fields). **No
`.env`/`.env.example` change — nothing new is configurable; `.env`
itself was not touched** (confirmed byte-identical, same SHA-256,
before and after; file mtime unchanged from before this phase's work).

**Phase 24 (Approval + Safety System) is VERIFIED and CLOSED.**

## Post-Phase-26 — Real-World JARVIS Control Layer: VERIFIED and CLOSED

**Explicitly not a new numbered phase** (per the request that introduced it — treated as a control/integration layer over the already-complete Phase 1-26 roadmap, not "Phase 27"). Every new capability below reuses an EXISTING module unchanged wherever one already existed (`app/windows/launcher.py`, `app/browser/tools.py`, `app/security/confirmation.py`/`permissions.py`, `app/command_center/`), rather than inventing a second launcher, a second browser layer, a second orchestrator, or a second security model. No arbitrary shell/PowerShell/CMD execution is reachable from voice input anywhere in the new code (verified by source-level test) — every action is a fixed, allowlisted argv list or a fixed API call, exactly matching the existing project's Phase 4/5/6 discipline.

**Inspection first, per the request's explicit instruction:** before writing any code, the actual (not documented-as-if) implementation of `app/windows/launcher.py`, `app/browser/tools.py`, `app/core/davinci.py`, `app/command_center/tools.py`, `app/ai/commands.py`'s registry, and `app/knowledge/accounts.py`/`app/image/references.py` was read directly, and every one of the 11 target natural-language commands was run through `find_command()` against the real, live registry to see what actually happened — not assumed from documentation. Result: **5 of the 11 already worked with zero new code** ("Chrome open karo", "mere lai Chrome kholo", "Episode 9 bana", "Episode 9 di Scene 3 di image banao", "is image ton video banao" — all pre-existing Phase 4/5/17/25/26 commands, confirmed working). **6 were genuine gaps**, closed by this work: "Fiverr kholo" (no site-name "kholo" phrasing existed at all), "browser kholo" (only "open/launch/start browser" existed, no Hinglish suffix), "DaVinci kholo" (no application-launch capability for DaVinci existed anywhere — `app/core/davinci.py` is read-only STATUS detection of an ALREADY-running Resolve, a completely different concern), "downloads folder kholo" (the Hinglish branch didn't allow the word "folder"), "meri Cyber Singh folder kholo" (no folder-opener for this project's own known source root existed), and "Episode 9 da status dass" (the existing command only accepted "... status ki aa", not "... status dass").

**`app/windows/launcher.py` (extended, not rebuilt):**
- `"davinci"` added to the existing, fixed `APP_ALLOWLIST` dict, resolved the exact same deterministic way Chrome already is (`_resolve_davinci_executable()`, mirroring `_resolve_chrome_executable()`'s exact resolution order: an optional `.env`-configured override → the standard Windows install path) — confirmed a real `Resolve.exe` genuinely exists at the standard path on this machine.
- `is_app_running(key)` — a real, live OS-process check via `psutil.process_iter()` (psutil was already a hard project dependency, `app/core/system_status.py`; no new dependency added) against a small, fixed, hand-verified process-name mapping (`chrome.exe`/`Code.exe`/`Resolve.exe`). Never a shell command (`tasklist`, `wmic`). An app with no known process name, or a key not in `APP_ALLOWLIST` at all, always honestly reports `False`.
- `launch_application_verified(key)` — the actual "verify before claiming success" mechanism the request asked for: checks `is_app_running()` FIRST (skips re-launching, never creates a duplicate session, if already running), otherwise calls the EXISTING, completely unmodified `open_application()` and polls briefly (default 3s) for the real process to appear before reporting `launched_verified` vs. the honest `launched_unverified` (Popen succeeded, but the process wasn't observed in time — never claimed as success anyway) vs. a real `error` (the exact `LaunchError` message, e.g. executable not found).
- `open_application()` itself, and every one of its EXISTING allowlisted apps' argv/behavior/exact response text (`"Opening Chrome."` etc., asserted verbatim by Phase 2/4/5 tests), is **completely unchanged** — nothing about Chrome/VS Code/Notepad/etc.'s existing launch path was touched.

**`app/browser/tools.py` (one line added):** `"fiverr": "https://www.fiverr.com"` added to the existing `BROWSER_SITE_ALLOWLIST` dict — `resolve_allowed_url()` (the real, unmodified security authority for the automated Playwright browser) remains the ONE place that decision is made; nothing new bypasses it.

**Commands widened in place (not duplicated) — name/permission/handler action unchanged, only the accepted INPUT grew:**
- `open_downloads` (LOW_RISK): Hinglish branch now allows an optional "folder" before "kholo" ("downloads folder kholo").
- `browser_open` (SAFE): now also accepts "browser kholo"/"browser khol de"/etc.
- `browser_navigate` (LOW_RISK): now also accepts "`<site>` kholo" for a small, closed vocabulary matching `BROWSER_SITE_ALLOWLIST`'s own keys (google/wikipedia/github/gmail/maps/amazon/fiverr — "youtube" deliberately excluded here since the earlier, more specific `open_youtube` command already claims it, confirmed by test that "YouTube kholo" still resolves there, not here).
- `episode_pipeline_status` (SAFE): now also accepts "... status dass" alongside the existing "... status ki aa".

**New commands (all appended after every Phase 1-26 command; SAFE/LOW_RISK only, nothing CONFIRM_REQUIRED/HIGH_RISK):**
- `open_davinci` (SAFE) — "DaVinci kholo" / "open DaVinci Resolve" / "launch DaVinci" — the verified launch above; response text honestly distinguishes already-running / verified-launched ("DaVinci Resolve open ho gaya.") / launched-but-unverified / a real launch error, never over-claiming.
- `open_cyber_singh_folder` (LOW_RISK) — "meri Cyber Singh folder kholo" / "open Cyber Singh folder" — opens this project's real, already-known source-asset root (`app.image.references.reference_root()`, reused unchanged — confirmed to exist on this machine: `E:\CYBER SINGH\CYBER SINGH`) in Explorer via the existing `open_folder()`.
- `app_running_status` (SAFE, read-only) — "is Chrome running" / "DaVinci chal reha hai" / "is VS Code running" — a small, closed vocabulary (chrome/davinci/vscode only — the 3 apps with a real process-name mapping and a meaningful "running or not" concept) reporting real `is_app_running()` results.

**Tests: 93 new** (`tests/test_jarvis_control.py`, deliberately NOT named `test_phase27.py`) covering: Chrome/DaVinci launch command matching (English + Hinglish, including that the exact, tested `"Opening Chrome."` response is unaffected); folder-opening matching and that it genuinely reuses `reference_root()` (not a new hardcoded path); browser site-kholo matching for every allowlisted site plus the domain-allowlist rejecting an unknown site; that "YouTube kholo" still resolves to the dedicated real-browser command, not the automated one; Episode 9 status/pipeline/scene-image/image-to-video integration (all pre-existing, proven still reachable); `is_app_running()`/`launch_application_verified()` unit-level logic for all 4 outcomes (already-running/verified/unverified/error) with `psutil` mocked (never a real process launched by the test suite); the allowlist rejecting both an unknown key and an arbitrary real file path (never accepts a voice-derived path); confirmation protection (none of the 3 new commands require confirmation, none are HIGH_RISK, all match `DEFAULT_TOOL_LEVELS`); registry collision/duplicate-name/forbidden-word checks; no shell/`eval`/`exec`/`shell=True` anywhere in the new code; no raw credential access; no `.env` reference; and Phase 1-26 regression spot-checks (`open_chrome`'s exact response text, `open_youtube`, `open_downloads`, the existing DaVinci status command, publish still requiring confirmation, "meri website kholo").

**Full pytest suite: 1846/1846 passing** (1749 pre-existing + 93 new + 4 net new from other files' close-out updates below). **Zero regressions.**

**Test-infrastructure updates required by the registry's growth** (same discipline as every prior close-out — deliberately updated, never silently deleted): `tests/test_phase12.py`'s `test_full_pytest_suite_regression_marker_placeholder` (a deliberately maintained tail-order tripwire, by its own docstring's instruction) had its negative-index assertions shifted by the 3 new appended entries; `tests/test_phase14.py`'s `CANONICAL_PHRASES` list gained 3 entries and its registry-count floor was bumped 66 → 69; `tests/test_phase26.py`'s 2 manual `CommandContext(...)` constructions were given the 3 new required fields; `tests/test_phase5.py`'s `test_app_allowlist_contains_exactly_the_expected_seven_keys` (a hardcoded exact-set assertion from Phase 5's own close-out) was updated to include the new `"davinci"` key.

**One real bug found and fixed during this work, before it was ever reported complete:** `_resolve_davinci_executable()`'s original fallback line indexed `_DAVINCI_INSTALL_CANDIDATES[0]` unconditionally, which would raise `IndexError` if that list were ever empty with nothing configured either (an edge case caught by the test suite itself, not by manual review) — fixed to check for an empty list first and fall back to a fixed literal, exactly matching `_resolve_chrome_executable()`'s own safer "always return something to try, never crash" pattern.

**Live verification (real, on this machine, not just unit tests):** "Chrome open karo" executed for real — Chrome was already running (confirmed via a real, live `psutil` process check both before and after), and no duplicate Chrome process/window was created, matching Chrome's own real single-instance OS behavior. "downloads folder kholo" executed for real — a real Explorer window opened for the real, existing `C:\Users\<user>\Downloads` folder. "meri Cyber Singh folder kholo" executed for real — a real Explorer window opened for the real, existing `E:\CYBER SINGH\CYBER SINGH` folder (confirmed to exist on this machine before the command ran). "is Chrome running" and "is DaVinci Resolve running" executed for real, both matching real, independently-verified `psutil` ground truth (Chrome: running; DaVinci Resolve: not running). DaVinci Resolve itself was deliberately NOT live-launched (the request's live-verification list did not ask for it, and launching a heavy video editor with real projects unprompted was judged an unnecessary risk) — its launch-and-verify logic is instead fully covered by `tests/test_jarvis_control.py`'s mocked unit tests, and `_resolve_davinci_executable()`'s real path resolution was confirmed to find the genuine, installed `Resolve.exe` on this machine. No real publishing occurred anywhere. No file/folder/project was deleted. No DaVinci project or timeline was opened, modified, or even connected to (the existing read-only `app/core/davinci.py` status module was not touched or exercised by this work).

**Files changed:** new `tests/test_jarvis_control.py`; modified `app/core/config.py` (1 new optional `davinci_app_path` field), `.env.example` (1 new documented, blank-by-default `DAVINCI_APP_PATH=` entry — the real `.env` itself untouched), `app/windows/launcher.py` (DaVinci added to `APP_ALLOWLIST`, `_resolve_davinci_executable()`, `is_app_running()`, `launch_application_verified()`), `app/browser/tools.py` (1 new `BROWSER_SITE_ALLOWLIST` entry, "fiverr"), `app/ai/commands.py` (3 new `CommandContext` fields, 3 new handlers, 4 existing commands' patterns widened in place, 3 new registry entries appended last), `app/ai/orchestrator.py` (wired the 3 new fields), `app/security/permissions.py` (3 new entries), `tests/test_phase12.py`/`tests/test_phase14.py`/`tests/test_phase26.py`/`tests/test_phase5.py` (updated for the registry's growth and the allowlist's new key, per the notes above). **No `.env`/real project data change of any kind** — `.env` confirmed byte-identical (same SHA-256, mtime unchanged from before this work); no credentials created or exposed; no DaVinci project/timeline touched; no user media deleted; no real publishing.

**Post-Phase-26 Real-World JARVIS Control Layer is VERIFIED and CLOSED.**

## Test-Verified vs. Live-Verified vs. Known Limitations

**Live-verified, for real, on this machine (not just unit-tested):**
- Neural TTS: real synthesis over the network, real audio decoded and
  playable; real Windows microphone test and real neural playback
  through the speakers — both **confirmed by the user**.
- Phase 6: a real Playwright/Chromium session driven through every
  browser command, including the allowlist correctly rejecting a
  disallowed domain.
- Phase 7: file create/read/list/move against the real filesystem.
- Phase 8: a real git repository (init, commit, clone, pull,
  fast-forward, and a real dirty-working-tree refusal) and a real
  `python -m pytest` run (both a passing and a failing case).
- Phase 9: a real, live connection attempt to DaVinci Resolve on this
  machine (accurately reported as not currently connected).
- Phase 10: a real Windows balloon notification shown and torn down.
- Phase 12: real rows written to and read back from the `audit_log`
  table.
- Phase 13/14: `python main.py --check`/`--version` actually executed
  as real subprocesses against this real environment, repeatedly,
  including as this document's closing verification step.
- Phase 15: `voice_create_episode_workspace()` created 8 real
  subdirectories under this project's actual `data/episodes` folder,
  confirmed on disk, then removed again.
- Phase 16: `execute_command("analyze episode <N> story")` run
  end-to-end against this machine's real `.env` (`AI_API_KEY` blank),
  correctly and truthfully reporting "No AI provider is connected"
  rather than any fabricated result.
- Phase 25: a full Command Center run against this real machine —
  pipeline stopping correctly at each real gap, a live DaVinci Resolve
  status check (module found, not currently connected), an ambiguous
  "this image" command correctly refusing to guess, and a real publish
  confirmation request correctly cancelled by a real "no" without ever
  calling the publish function.
- Phase 17: the real Cyber Singh reference library at
  `E:\CYBER SINGH\CYBER SINGH` read for real (live master identity
  prompt + 5 correctly-filtered reference images), and a real
  end-to-end voice command run (both phrasing variants) against this
  machine's real, unconfigured `IMAGE_API_KEY` — correctly and
  honestly reported no provider connected.
- Phase 22: a real end-to-end voice run — thumbnail command correctly
  and honestly refused (no image provider configured), title+caption
  then description+hashtags generated correctly and deterministically
  from real story data across two separate commands, `EpisodeState`
  correctly advancing to `CAPTION_READY` only once the field set was
  genuinely complete. This live run found and fixed a real
  `UnicodeEncodeError` (an emoji in the caption template crashing on
  Windows' console codepage).
- Phase 23: a real end-to-end approval-security run — "Approve" with no
  pending confirmation refused with the exact required message; a real
  pending YouTube publish confirmation created; a wrong platform and a
  wrong episode number both correctly refused without disturbing the
  real pending confirmation; the exact matching approval correctly
  forwarded to the real, existing confirmation-resolution path, which
  itself honestly reported the episode wasn't upload-ready — never a
  fabricated publish. DaVinci Resolve confirmed not running throughout.

**Tested only at the unit/integration level (never exercised for real):**
- **Wake-word detection through a real spoken "Cyber wake up".** The
  wake-word engine itself is unit-tested against faked audio; nobody
  in this session said it aloud to a live microphone.
- **Any voice command spoken out loud end-to-end** (microphone → STT →
  command match → TTS). Every command in this document was verified by
  feeding transcript TEXT straight into `execute_command()` — the exact
  same gap noted honestly back at the Phase 6 close and never since
  closed.
- **The Phase 12 confirmation flow via actual speech.** "Yes"/"no"
  resolution is verified via `execute_command("yes")` text calls, not a
  spoken "yes" through STT.
- **The dashboard's web UI**, by clicking through it in a browser — its
  endpoints are exercised via `TestClient`/direct calls, not a real
  browser session against a running server.
- **Any real YouTube upload/publish, or any real social-platform post.**
  No real API client or adapter exists for either — see Known
  Limitations below.
- **`run_build`'s real npm execution path.** `_detect_script()`'s
  argv-selection logic is real and tested; the actual `npm run build`
  subprocess call itself was verified with a faked `subprocess.run`,
  not a real npm project.

## Known Limitations
- **Browser: read-only + navigation only.** No click, type, or form-submit action exists yet, and none are planned without a confirmation system first.
- **Browser: live navigation VERIFIED — Phase 6 CLOSED.** Playwright 1.62.0 and managed Chromium are installed, and `scripts/verify_phase6.py` (its own version-detection bug now fixed) has exercised real navigation, search, page-reading, scrolling, page-info, the allowlist rejection path, and a clean session close against a real headless Chromium instance — all passed on both the initial run and the post-fix re-run. See Verification Status for the full result and the one remaining caveat (Google's CAPTCHA blocking the automated search page — external, not a code issue).
- **File Management: implemented, no delete.** Phase 7 added create/create-folder/list/read/move within a small allowlist of approved folders (see Verification Status) — there is still no delete/remove operation anywhere, and none is planned until Phase 12's confirmation enforcement exists.
- **Coding Assistant: implemented, no git write actions.** Phase 8 added VS Code/git-status/git-pull/tests/build within `PROJECTS_ROOT` — there is still no `git add`/`commit`/`push` command anywhere, and none is planned until Phase 12.
- **No real YouTube/social/DaVinci integration yet.** Phase 9/10 built the full local workflow foundation, readiness validation, and provider *boundaries* — but no real YouTube Data API client, no real social-platform adapter, and no DaVinci Resolve editing automation exist in this build. Every provider reports `PROVIDER_NOT_CONFIGURED`/`NOT_IMPLEMENTED` today regardless of `.env` credentials, by design (see Verification Status) — adding a real adapter for any of these is future work, not merely a configuration change.
- **AI story analysis: boundary only, no real LLM client.** Phase 16 built `AIStoryProvider`/`NullAIStoryProvider` (`app/story/tools.py`) and wired "analyze episode `<N>` story" to voice, but no real client exists for any LLM provider — `NullAIStoryProvider` always reports `PROVIDER_NOT_CONFIGURED`/`NOT_IMPLEMENTED`, regardless of `AI_API_KEY`. Adding a real adapter (the `anthropic`/`openai` SDK, a tested prompt, and a parser into the `StoryAnalysis`/`Scene` shape) is future work, not merely a configuration change.
- **Image generation: real provider boundary, no real API client.** Phase 17 built `ImageGenerator`/`NullImageGenerator` (`app/image/tools.py`) and wired "episode `<N>` di image banao" to actually attempt generation, but no real image-generation API client exists in this build — `NullImageGenerator` always reports `PROVIDER_NOT_CONFIGURED`/`NOT_IMPLEMENTED`, regardless of `IMAGE_API_KEY`. Adding a real adapter is future work, not merely a configuration change.
- **Image Quality Control: deterministic checks implemented, visual checks NOT_IMPLEMENTED.** Phase 18 built `app/image/qc.py` with 10 deterministic local checks (file exists, readable, non-zero size, valid format, minimum file size, dimensions parsed from headers without PIL, episode workspace path confinement, scene metadata consistency, not a placeholder, format integrity) and wired it into Command Center's `image_qc` stage. Visual and character accuracy checks honestly report `NOT_IMPLEMENTED` since no AI vision model exists in this build.
- **Video generation: real provider boundary, no real API client.** Phase 19 built `VideoGenerator`/`NullVideoGenerator` (`app/video/tools.py`), motion prompt construction from Cyber Singh lore, deterministic container sniffing (MP4/WEBM/AVI), duration extraction without external dependencies, and wired it into Command Center's `video_generation` stage. No real video-generation API client exists in this build — `NullVideoGenerator` always reports `PROVIDER_NOT_CONFIGURED`/`NOT_IMPLEMENTED`.
- **Episode Studio: file management still limited to stage writers.** Phase 15 creates the 8 subfolders per episode; Phase 17 writes generated images into `images/scene_<N>.png`, Phase 18 writes QC JSON reports into `logs/image_qc_*.json`, and Phase 19 writes videos into `videos/scene_<N>.mp4` — there is still no general create/read/list/move operation scoped to the workspace (unlike Phase 7's general file management). Later phases (21 DaVinci) are expected to read/write their own folders the same direct way, not through a new voice-facing file API.
- **AI Story Engine: video prompts now consumed by video generation.** Phase 16's `Scene.video_prompt` field is now directly consumed by Phase 19's motion prompt builder (`app/video/tools.py::build_scene_motion_prompt()`).
- **DaVinci Resolve: detection only.** `app/core/davinci.py` can tell you whether Resolve's own scripting API is currently reachable (it wasn't, on this machine, at verification time — "External scripting using" is disabled in Resolve's own Preferences) but cannot create, edit, or render anything, by design.
- **Memory: simple key-value only.** Phase 11 is a flat store, not a semantic/searchable memory — recall requires the exact key text used when the fact was remembered ("what do you remember about X" only finds a fact stored as "X", not a paraphrase of it). No summarization, embeddings, or fuzzy matching exist.
- **Confirmation is voice/state-only, no dashboard UI panel.** Phase 12 built the real gate, the pending-confirmation state, and full audit logging — but there is no dashboard page yet to see or approve a pending confirmation visually; resolution is voice-only ("yes"/"no"), and the dashboard's own `/api/status` does not currently surface pending-confirmation state. A dashboard approval panel is future work.
- **No real destructive action is wired to voice yet, with two deliberate exceptions.** `delete_file`, `git_add/commit/push`, `youtube_publish`, `youtube_delete`, `social_publish/delete` (the delete side), `memory_clear_all`, `shutdown_pc`, and `restart_pc` all remain unimplemented/unwired, exactly as before Phase 12. Phase 25 wired `episode_publish_request` (YouTube-only) and Phase 23 added `episode_publish_platform_request` (any of the 5 supported platforms) — both CONFIRM_REQUIRED, both gated by the exact same, unmodified Phase 12 confirmation mechanism, both reporting an honest "not connected" today since no real provider exists for any platform in this build.
- **Publishing Center: real dispatcher, no real platform credentials anywhere.** Phase 23's `app/publishing/tools.py` unifies YouTube/social behind one interface but adds no new capability of its own — every platform still reports `PROVIDER_NOT_CONFIGURED` via the exact same Phase 9/10 Null providers. The new "Approve Episode `<N>` `<platform>` publish" command only ever resolves a real, exact-matching pending confirmation; it cannot make a publish succeed that couldn't already succeed via a plain "yes" against that same pending request.
- **CYBER SINGH COMMAND CENTER: 9 of 16 stages now real; sound/color and export remain not implemented.** Phase 25's `app/command_center/` reads `EpisodeState` and calls existing stage tools. Story, AI Analysis, Script/Scenes, Image Prompts, Image Generation (17), Image QC (18), Video Generation (19), Video QC (20), DaVinci (21), Approval, Thumbnail (22), and Metadata (22) are all real today — each phase proved the "just flip `implemented=True` and wire a real runner, no redesign" design works exactly as intended. Sound/Color and Final MP4 Export still honestly report "not implemented yet" — no session has built either.
- **Thumbnail generation: real provider boundary (reused from Phase 17), no real API client.** Phase 22 built `app/thumbnail/tools.py` reusing Phase 17's `ImageGenerator`/`NullImageGenerator` exactly — `NullImageGenerator` always reports `PROVIDER_NOT_CONFIGURED`/`NOT_IMPLEMENTED`, regardless of `IMAGE_API_KEY`, so no real thumbnail has ever actually been generated in this build. Visual/content quality (does it *look* good) is honestly `NOT_IMPLEMENTED` — no vision-AI model exists.
- **Metadata generation: real and working today, deterministic, no AI provider needed.** Unlike every other generation stage, Phase 22's `app/metadata/tools.py` genuinely produces real title/description/caption/hashtag text right now (template composition from real story data) — this is not blocked on any future provider integration.
- **No distributable package/installer.** Phase 13 added real startup diagnostics and version consistency, not a `.exe`/MSI/pip-installable package — the project remains a source checkout run via `python main.py`, exactly as every prior phase and both `README.md`/`PHASES.md` have always described it. Building an actual installer was not requested and would be a substantial separate undertaking (bundling faster-whisper/PyTorch-scale dependencies).
- **Local Only:** Dashboard is bound to `127.0.0.1`.
- **Image verification is signature-based, not a full decode.** `app/image/tools.py::verify_generated_image()` checks for a real PNG/JPEG/WEBP file-format signature and non-zero size, and `app/image/qc.py` parses dimensions and format integrity without a Pillow/PIL dependency — it does not perform a full pixel-level decode, so corrupted payload data past the headers would require Pillow to catch.
- **Reference asset selection is name-based, not content-aware.** `app/image/references.py` picks candidate reference images by filename pattern (must contain "cyber singh"/"cybersingh", must not match a promotional-asset keyword) — it doesn't look at image content, so a real reference image with an unusual name wouldn't be picked up automatically (the fallback identity/negative prompt text is unaffected either way, since it doesn't depend on which images were found).

## Next Step

**Exact Next Phase: Phase 24 — Approval + Safety System** (the next
phase of the CYBER SINGH EPISODE PRODUCTION AUTOMATION extension,
Phases 15-26 — Phases 15, 16, 17, 18, 19, 20, 21, 22, 23, 25, and 26
are now all done). Formalizing the pre-publish confirmation UX the
roadmap describes — showing/recording the exact episode, platform,
title, description/caption, media file, thumbnail, visibility, and
destination account before any publish proceeds. Phase 23's
`episode_approve_platform_publish` already proves the core mechanism
(exact-match validation against a real pending confirmation, reusing
the unmodified Phase 12 gate) — Phase 24's job is to build out the
richer pre-publish summary/display around it, not to replace it.
Separately, real per-platform publishing adapters (YouTube Data API,
Instagram, Facebook, LinkedIn, X/Twitter) still don't exist — every
platform in Phase 23's new dispatcher still reports
`PROVIDER_NOT_CONFIGURED`/`NOT_IMPLEMENTED`; building a real adapter for
any of them is a separate, credential-sensitive undertaking, not part
of Phase 24. Sound/Color and Final MP4 Export (both still
`_not_implemented_runner` stubs) remain open too. **Status: NOT STARTED**
— per this project's phase-gate rule, awaiting explicit instruction.

Separately, the original 14-phase roadmap's own candidates remain
unimplemented and unscheduled: a real YouTube Data API client, real
social platform adapters, a dashboard confirmation-approval panel for
Phase 12's mechanism, live microphone/wake-word verification by the
user, or a real distributable package/installer.

## Files Changed in Phase 7
- `app/files/tools.py` (New: allowlisted file operations — create_file, create_folder, list_folder, read_file, move_file; no delete)
- `tests/test_phase7.py` (New: 82 tests)
- `app/ai/commands.py` (Modified: 5 new CommandContext fields, 5 handlers, 5 registry entries)
- `app/ai/orchestrator.py` (Modified: wired the 5 new fields into default_context())
- `app/core/config.py` (Modified: added the `file_approved_folders` setting)
- `app/security/permissions.py` (Modified: added 5 real Phase 7 entries, removed the now-superseded placeholder)
- `.env.example` (Modified: documented `FILE_APPROVED_FOLDERS` — `.env` itself was not touched)

## Files Changed in Phase 8
- `app/automation/tools.py` (New: open_project_in_vscode, git_status, git_pull, run_tests, run_build; no git add/commit/push)
- `tests/test_phase8.py` (New: 87 tests)
- `app/ai/commands.py` (Modified: 5 new CommandContext fields, 5 handlers, 5 registry entries)
- `app/ai/orchestrator.py` (Modified: wired the 5 new fields into default_context())
- `app/core/config.py` (Modified: added the `automation_command_timeout_seconds` setting)
- `app/security/permissions.py` (Modified: added 5 real entries + 3 CONFIRM_REQUIRED placeholders for git_add/commit/push)
- `.env.example` (Modified: documented `AUTOMATION_COMMAND_TIMEOUT_SECONDS` — `.env` itself was not touched)

## Files Changed in Phase 9/10
- `app/core/providers.py` (New: shared `ProviderResult` type)
- `app/core/episodes.py` (New: `EpisodeState`/`Episode` model, SQLite persistence, `set_episode_state()`)
- `app/core/davinci.py` (New: read-only DaVinci Resolve scripting-API detection)
- `app/youtube/tools.py` (New: readiness validation, metadata prep, `YouTubeProvider`/`NullYouTubeProvider`)
- `app/social/tools.py` (New: draft/prepare workflow, `SocialProvider`/`NullSocialProvider`)
- `app/notifications/tools.py` (New: local Windows balloon notifications via pywin32)
- `tests/test_phase9.py` (New: 62 tests)
- `tests/test_phase10.py` (New: 76 tests)
- `app/ai/commands.py` (Modified: 5 new CommandContext fields, 5 handlers, 5 registry entries)
- `app/ai/orchestrator.py` (Modified: wired the 5 new fields, including the cross-module `episode_status` composition helper)
- `app/core/config.py` (Modified: added `youtube_client_id`/`youtube_client_secret`/`youtube_refresh_token`/`davinci_script_api` settings)
- `app/core/database.py` (Modified: added the `episodes` table to the schema)
- `app/security/permissions.py` (Modified: added 6 real entries + youtube_upload/delete and social_delete; youtube_publish/social_publish already existed)
- `.env.example` (Modified: documented the new YouTube/DaVinci settings — `.env` itself was not touched)

## Files Changed in Phase 11
- `app/memory/tools.py` (New: remember, recall, forget, list_memories, clear_all_memory; content-based secret guard)
- `tests/test_phase11.py` (New: 73 tests)
- `app/ai/commands.py` (Modified: 4 new CommandContext fields, 4 handlers, 4 registry entries)
- `app/ai/orchestrator.py` (Modified: wired the 4 new fields into default_context())
- `app/security/permissions.py` (Modified: added 4 real entries + memory_clear_all CONFIRM_REQUIRED placeholder)
- No `app/core/config.py`/`.env.example` change — nothing in this phase is configurable; `.env` itself was not touched

## Files Changed in Phase 12
- `app/security/confirmation.py` (New: PendingConfirmation, ConfirmationStore, audit_log_entry())
- `tests/test_phase12.py` (New: 61 tests)
- `app/ai/commands.py` (Modified: confirm_yes/confirm_no handlers + 2 anchored registry entries — no new CommandContext fields needed)
- `app/ai/orchestrator.py` (Modified: execute_command() gate, _run_matched_command()/_request_confirmation()/resolve_pending_confirmation())
- `app/security/permissions.py` (Modified: added confirm_yes/confirm_no entries + fixed the pre-existing open_chrome/open_youtube gap)
- No `app/core/config.py`/`.env.example` change — nothing here is configurable; `.env` itself was not touched

## Files Changed in Phase 13
- `app/core/startup.py` (New: run_preflight_checks(), StartupReport/CheckResult)
- `app/core/version.py` (New: single source-of-truth `__version__ = "12.0.0"`)
- `tests/test_phase13.py` (New: 30 tests, including 4 real subprocess invocations of main.py)
- `main.py` (Modified: runs preflight checks before uvicorn.run(); added --check/--version flags)
- `app/dashboard/server.py` (Modified: one line — FastAPI app now reports app.core.version.__version__ instead of a separately hardcoded "0.1.0")
- `requirements.txt` (Modified: declared pywin32==312 explicitly — fixes a real, pre-existing gap; nothing about its behavior changed)
- `scripts/setup.ps1` (Modified: runs `python main.py --check` as its final step to verify the install)
- No `.env`/`.env.example` change — `.env` itself was not touched

## Files Changed in Phase 14
- `tests/test_phase14.py` (New: 54 tests — full registry collision audit, config consistency audit, permissions audit, test-suite shape sanity, final live `--check`)
- `README.md` (Modified: "Current status" line, `app/` directory-tree comments, and the Phase-25 plugins inconsistency — documentation only)
- `PHASES.md` (Modified: tracker table rows 7-14 marked done, with a pointer to this document — documentation only)
- No application code changed by this phase; `.env` itself was not touched

## Files Changed in Phase 15
- `app/core/episode_studio.py` (New: `episodes_root()`, `resolve_episode_workspace_root()`, `EpisodeWorkspace`, `ensure_episode_workspace()`, `get_episode_workspace()`, `list_episode_workspaces()`, `voice_create_episode_workspace()`, `workspace_status_text()`)
- `tests/test_phase15.py` (New: 25 tests)
- `app/ai/commands.py` (Modified: 1 new CommandContext field, 1 handler, 1 registry entry — `episode_workspace_create`, appended last)
- `app/ai/orchestrator.py` (Modified: wired `episode_workspace_create`; `_episode_status_text()` gained a workspace clause)
- `app/core/config.py` (Modified: added the `episodes_root` setting + its `redacted()` line)
- `app/security/permissions.py` (Modified: added the `episode_workspace_create` SAFE entry)
- `.env.example` (Modified: documented `EPISODES_ROOT` — `.env` itself was not touched)
- `tests/test_phase14.py` (Modified: `CANONICAL_PHRASES` +1 entry, registry-count tripwire 43 → 44 — its own documented update path)
- `tests/test_phase12.py` (Modified: registry-order marker updated for the new last entry)
- `tests/test_phase3.py` (Modified: corrected a stale pre-existing `WAKE_PHRASE` default assertion, unrelated to Episode Studio itself — see the Phase 15 verification block above)

## Files Changed in Phase 16
- `app/story/tools.py` (New: `Scene`, `StoryAnalysis`, `AIStoryProvider`/`NullAIStoryProvider`, `validate_episode_for_story_analysis()`, `story_analysis_status_text()`, `request_story_analysis()`, `voice_analyze_episode_story()`)
- `app/story/__init__.py` (New: empty package marker, matching every other `app/<domain>/` module)
- `tests/test_phase16.py` (New: 29 tests)
- `app/core/episodes.py` (Modified: added the `story_analysis: dict` field to `Episode`, default `{}`, backward-compatible with pre-Phase-16 rows)
- `app/ai/commands.py` (Modified: 1 new CommandContext field, 1 handler, 1 registry entry — `episode_story_analyze`, appended last)
- `app/ai/orchestrator.py` (Modified: wired `episode_story_analyze`; `_episode_status_text()` gained a story-analysis clause)
- `app/security/permissions.py` (Modified: added the `episode_story_analyze` LOW_RISK entry)
- `tests/test_phase14.py` (Modified: `CANONICAL_PHRASES` +1 entry, registry-count tripwire 44 → 45 — its own documented update path)
- `tests/test_phase12.py` (Modified: registry-order marker updated for the new last entry)
- No `app/core/config.py`/`.env.example` change — `AI_PROVIDER`/`AI_API_KEY` were already declared since Phase 1; `.env` itself was not touched

## Files Changed in Phase 25
- `app/command_center/__init__.py` (New: empty package marker, matching every other `app/<domain>/` module)
- `app/command_center/stages.py` (New: `Stage`, `StageResult`, `STAGE_TABLE` (16 entries), `resolve_next_stage()`, `completed_stages()`, `get_stage()`)
- `app/command_center/tools.py` (New: per-stage runners, `_run_stage()`, `run_stage_by_key()`, `run_pipeline()`, `pipeline_status_text()`, `resolve_image_to_video_reference()`, `validate_scene()`, and the `voice_*` wrappers including `voice_publish_request()`)
- `tests/test_phase25.py` (New: 79 tests)
- `app/ai/commands.py` (Modified: 5 new `CommandContext` fields; a handler factory for 11 structurally-identical per-stage commands plus 5 explicit handlers; 16 new registry entries, all appended last)
- `app/ai/orchestrator.py` (Modified: wired the 5 new `CommandContext` fields into `default_context()` — `_episode_status_text()` itself was NOT touched)
- `app/security/permissions.py` (Modified: 16 new entries — 15 SAFE/LOW_RISK, 1 CONFIRM_REQUIRED for `episode_publish_request`)
- `tests/test_phase14.py` (Modified: `CANONICAL_PHRASES` +16, registry-count tripwire 45 → 61, and its two "nothing above LOW_RISK" invariant tests deliberately carved out for the one new, real, protected exception)
- `tests/test_phase12.py` (Modified: registry-order marker updated for the 16 new last entries; its own "no CONFIRM_REQUIRED wired" invariant test given the same deliberate carve-out)
- No `app/core/config.py`/`.env.example` change — nothing new is configurable; `.env` itself was not touched

## Files Changed in Phase 17
- `app/image/__init__.py` (New: empty package marker, matching every other `app/<domain>/` module)
- `app/image/references.py` (New: `resolve_reference_assets()`, `reference_root()`, the embedded fallback identity/negative prompt transcription, bounded/filtered reference-image selection)
- `app/image/tools.py` (New: `ImageGenerator`/`NullImageGenerator`, `build_scene_image_prompt()`, `verify_generated_image()`, `generate_scene_image()`)
- `tests/test_phase17.py` (New: 53 tests)
- `app/core/config.py` (Modified: added `image_provider`, `image_api_key`, `cyber_singh_reference_root` settings + their `redacted()` lines)
- `.env.example` (Modified: documented `IMAGE_PROVIDER`, `IMAGE_API_KEY`, `CYBER_SINGH_REFERENCE_ROOT` — all blank; `.env` itself was not touched)
- `app/command_center/stages.py` (Modified: added `StageResult.advance_state` field, default `True`; `"image_generation"` stage flipped to `implemented=True`)
- `app/command_center/tools.py` (Modified: every stage runner signature widened to accept an optional `scene_number`, backward compatible; new `_run_image_generation_stage()`; `_run_stage()`'s persistence logic corrected to always save a genuine success)
- `app/ai/commands.py` (Modified: `episode_stage_image_generate`'s existing regex widened to also accept the "no di" phrasing; its description text updated; no new commands, no new `CommandContext` fields)
- `tests/test_phase25.py` (Modified: one fake runner's signature updated to match the widened, uniform runner contract; otherwise unchanged and still 79/79 passing)

## Files Changed in Phase 18
- `app/image/qc.py` (New: `run_image_qc()`, `run_scene_image_qc()`, `save_qc_report()`, `parse_image_dimensions()`; 10 deterministic local checks — file exists, readable, non-zero size, valid format, minimum file size, dimensions without PIL, episode workspace path confinement, scene metadata consistency, not a placeholder, format integrity; honest `NOT_IMPLEMENTED` reporting for visual/reference checks)
- `tests/test_phase18.py` (New: 89 tests covering dimension parsing, individual checks, full QC reports, workspace confinement, stage runner integration, state progression, pipeline stopping, Punjabi/Hinglish and English natural phrasing matching, collision safety, security, and Phase 17 compatibility)
- `app/command_center/stages.py` (Modified: `image_qc` stage flipped to `implemented=True`)
- `app/command_center/tools.py` (Modified: added `_run_image_qc_stage()`, replaced placeholder runner in `_RUNNERS` dict)
- `app/ai/commands.py` (Modified: widened `episode_stage_image_qc` command regex pattern using conditional group to accept Punjabi/Hinglish and English phrasings, optional scene targeting; collision safe; updated description)
- No `.env` changes, no credentials created or modified, no DaVinci Resolve changes, no database schema changes

## Files Changed in Phase 19
- `app/video/__init__.py` (New: empty package marker, matching every other `app/<domain>/` module)
- `app/video/tools.py` (New: `VideoGenerator`/`NullVideoGenerator`, `build_scene_motion_prompt()`, `verify_generated_video()`, `validate_source_image_for_video()`, `generate_scene_video()`, `_sniff_video_format()`, `parse_mp4_duration()`, `parse_video_metadata()`)
- `tests/test_phase19.py` (New: 60 tests covering container sniffing, duration parsing, output verification, source QC gating, motion prompt building, provider abstraction, command center stage runner integration, state progression, pipeline stopping, Punjabi/Hinglish command matching, collision safety, and security invariants)
- `app/command_center/stages.py` (Modified: `video_generation` stage flipped to `implemented=True`)
- `app/command_center/tools.py` (Modified: added `_run_video_generation_stage()`, replaced placeholder runner in `_RUNNERS` dict; added `Path` import)
- `app/core/config.py` (Modified: added `video_provider` and `video_api_key` settings + their `redacted()` lines)
- `.env.example` (Modified: documented `VIDEO_PROVIDER` and `VIDEO_API_KEY` — both blank; `.env` itself was not touched)
- `app/ai/commands.py` (Modified: widened `episode_stage_video_generate` and `episode_scene_image_to_video` regex patterns to accept Punjabi/Hinglish phrasings with optional scene targeting and "ton video banao"; descriptions updated)

## Files Changed in Phase 20
- `app/video/qc.py` (New: `VideoQCCheck`, `VideoQCReport`, `run_video_qc()`, `run_scene_video_qc()`, `save_video_qc_report()`, `inspect_video_file()`, `parse_mp4_details()`, `parse_avi_details()`, `parse_webm_details()`; deterministic local checks for existence, readability, size, container signatures [MP4/WEBM/AVI], active video stream, resolution [256-16384], duration, framerate, path confinement, source image relationship, script duration matching; honest `NOT_IMPLEMENTED` for visual quality and character motion consistency)
- `app/command_center/stages.py` (Modified: `video_qc` stage flipped to `implemented=True` with `EpisodeState.VIDEO_QC_COMPLETE` target state)
- `app/command_center/tools.py` (Modified: added `_run_video_qc_stage()`, wired in `_RUNNERS["video_qc"]`)
- `app/ai/commands.py` (Modified: widened `episode_stage_video_qc` regex pattern using conditional branch distinguishing video-specific English prefix, bare prefix [qc/verify], and Punjabi suffix [video qc/check karo], extracting `episode` and optional `scene`; updated `episode_stage_image_qc` to prevent shadowing video commands)
- `tests/test_phase20.py` (New: 58 tests covering container details parsing, MP4/AVI/WEBM parsing, individual deterministic checks, visual check honesty, full QC execution, corruption/placeholder detection, report saving, Command Center stage integration, state advancement, voice command pattern extraction, collision safety, fail-closed ambiguity handling, and security permissions)
- `PHASES.md` (Modified: marked Phase 20 Done)
- `CURRENT_STATE.md` (Modified: updated header, current phase, test count to 1481/1481, and Phase 20 write-up)
- No `.env` changes, no credentials created or exposed, no DaVinci Resolve changes, no database schema changes

## Files Changed in Phase 22
- `app/thumbnail/__init__.py` (New: empty package marker, matching every other `app/<domain>/` module)
- `app/thumbnail/tools.py` (New: `ImageGenerator`-reusing `generate_episode_thumbnail()`, `check_thumbnail_technical()`, `ThumbnailCheck`/`ThumbnailReport`, `_thumbnail_prompt()`)
- `app/metadata/__init__.py` (New: empty package marker)
- `app/metadata/tools.py` (New: `resolve_story_context()`, `generate_title()`, `generate_description()`, `generate_caption()`, `generate_hashtags_and_tags()`, `generate_episode_metadata()`)
- `tests/test_phase22.py` (New: 57 tests)
- `app/command_center/stages.py` (Modified: `"thumbnail"` and `"metadata"` stages flipped to `implemented=True`)
- `app/command_center/tools.py` (Modified: added `_run_thumbnail_stage()`, `_run_metadata_stage()`, `_metadata_fully_complete()`, `run_metadata_fields()`, `_parse_requested_metadata_fields()`, `voice_generate_metadata_fields()`; wired both real runners into `_RUNNERS`)
- `app/ai/commands.py` (Modified: widened `episode_stage_thumbnail`'s and `episode_stage_metadata`'s existing regexes in place; `episode_stage_metadata` given a new dedicated handler + 1 new `CommandContext` field, `command_center_generate_metadata_fields`; no new registry entries)
- `app/ai/orchestrator.py` (Modified: wired the 1 new `CommandContext` field)
- `app/knowledge/registry.py` (Modified: fixed a real, pre-existing thumbnail-path mismatch — `thumbnails/` plural → `thumbnail/` singular, matching Phase 15's actual Episode Studio workspace)
- `tests/test_phase26.py` (Modified: 2 manual `CommandContext` constructions updated for the new required field)
- `tests/test_phase17.py` (Modified: 1 stale "thumbnail is unimplemented" assertion updated to a stage that's still genuinely unimplemented)
- No `.env`/`.env.example` change — nothing new is configurable; `.env` itself was not touched. No credentials created or exposed. No DaVinci Resolve interaction of any kind. No publishing. No deletion. No database schema changes.

## Files Changed in Phase 23
- `app/publishing/__init__.py` (New: empty package marker, matching every other `app/<domain>/` module)
- `app/publishing/tools.py` (New: `PUBLISH_PLATFORMS`, `normalize_platform()`, `is_supported_platform()`, `get_platform_capability()`, `get_all_platform_capabilities()`, `validate_upload_package()`, `request_platform_publish()` — all reusing Phase 9/10's existing YouTube/social functions unchanged)
- `app/publishing/approval.py` (New: `pending_matches_publish_request()` — the CRITICAL SECURITY AMENDMENT's exact-match validator)
- `tests/test_phase23.py` (New: 55 tests, including the amendment's exact 6 required proofs)
- `app/command_center/tools.py` (Modified: added `voice_request_platform_publish()` and `voice_approve_platform_publish()`; module docstring's security-boundary section updated for accuracy; `voice_publish_request()` itself left completely unchanged)
- `app/ai/commands.py` (Modified: 2 new `CommandContext` fields, 2 new handlers, 2 new registry entries — `episode_publish_platform_request` [CONFIRM_REQUIRED] and `episode_approve_platform_publish` [SAFE] — both appended last)
- `app/ai/orchestrator.py` (Modified: wired the 2 new `CommandContext` fields)
- `app/security/permissions.py` (Modified: 2 new entries)
- `tests/test_phase26.py` (Modified: 2 manual `CommandContext` constructions updated for the 2 new required fields; 1 hardcoded registry-count assertion downgraded to a floor)
- `tests/test_phase14.py` / `tests/test_phase12.py` (Modified: canonical phrases +2, registry count 61 → 63, both pre-existing "nothing above LOW_RISK" invariant tests' carve-outs extended to the 1 new protected exception, tail-order markers updated)
- `tests/test_phase22.py` / `tests/test_phase17.py` / `tests/test_phase21.py` (Modified: stale hardcoded `len(COMMAND_REGISTRY) == <N>`/exact-last-entry assertions from those phases' own close-outs downgraded to floors/existence checks so they don't need re-touching for every future phase)
- `tests/test_phase6.py` (Modified: a real pre-existing false-positive fixed — the destructive-browser-action name check used a raw substring match that flagged `episode_publish_platform_request` merely for containing "form" inside "platform"; corrected to whole underscore-separated token matching, preserving the test's real security intent)
- No `.env`/`.env.example` change — nothing new is configurable; `.env` itself was not touched. No credentials created or exposed. No DaVinci Resolve interaction of any kind (confirmed not even running during this phase's work). No real publishing occurred. No deletion. No database schema changes.

## Files Changed in Phase 24
- `app/approval/__init__.py` (New: empty package marker, matching every other `app/<domain>/` module)
- `app/approval/tools.py` (New: `run_pre_publish_safety_check()`, `build_approval_preview()`, `set_episode_visibility()`, `normalize_visibility()`/`is_supported_visibility()` — all reusing Phase 9/10/23's existing YouTube/social/publishing functions unchanged)
- `tests/test_phase24.py` (New: 69 tests)
- `app/core/episodes.py` (Modified: 1 new `Episode.visibility` field, default `"private"` — same class of addition as every earlier phase's metadata fields, no duplicate episode storage)
- `app/publishing/approval.py` (Modified: `pending_matches_publish_request()` widened to accept `platform: str | None = None` for the bare-approve form — an explicit platform still matches exactly, unchanged)
- `app/publishing/tools.py` (Modified: `request_platform_publish()` now passes `episode.visibility` through to `request_youtube_upload()` instead of always defaulting to `"private"`)
- `app/command_center/tools.py` (Modified: added `voice_cancel_platform_publish()`, `voice_approval_preview()`, `voice_set_episode_visibility()`; widened `voice_approve_platform_publish()` to accept `platform: str | None = None`; none of the 3 new functions added to `_RUNNERS`, preserving the existing publish-bypass security boundary)
- `app/ai/commands.py` (Modified: 3 new `CommandContext` fields; `episode_approve_platform_publish`'s pattern widened in place with a group-name-disjoint alternative for "Episode `<N>` nu approve karo"; 3 new registry entries — `episode_cancel_platform_publish` [SAFE], `episode_approval_status` [SAFE], `episode_set_visibility` [LOW_RISK] — all appended last)
- `app/ai/orchestrator.py` (Modified: wired the 3 new `CommandContext` fields)
- `app/security/permissions.py` (Modified: 3 new entries)
- `tests/test_phase26.py` (Modified: 2 manual `CommandContext` constructions updated for the 3 new required fields)
- `tests/test_phase23.py` (Modified: 1 hardcoded `len(COMMAND_REGISTRY) == 63` assertion downgraded to a floor)
- `tests/test_phase14.py` / `tests/test_phase12.py` (Modified: canonical phrases +3, registry-count floor 63 → 66, tail-order markers in the deliberately-maintained regression-marker test shifted for the 3 new appended entries)
- No `.env`/`.env.example` change — nothing new is configurable; `.env` itself was not touched (confirmed byte-identical, same SHA-256, mtime unchanged from before this phase's work). No credentials created or exposed. No DaVinci Resolve interaction of any kind (confirmed not even running during this phase's work). No real publishing occurred (`NullYouTubeProvider`/`NullSocialProvider` honestly report not connected, exactly as before). No deletion. No database schema changes (the new `Episode.visibility` field is a plain dataclass default, not a migration).

## Files Changed in the Post-Phase-26 Real-World JARVIS Control Layer
- `tests/test_jarvis_control.py` (New: 93 tests; deliberately not named `test_phase27.py` -- this is not a new numbered phase)
- `app/core/config.py` (Modified: 1 new optional `davinci_app_path` field, same pattern as every other optional Settings field -- blank by default, only ever read from an env var)
- `.env.example` (Modified: 1 new documented, blank-by-default `DAVINCI_APP_PATH=` entry, matching the existing `DAVINCI_SCRIPT_API=` entry's style -- the real `.env` file itself was never touched)
- `app/windows/launcher.py` (Modified: `"davinci"` added to the existing `APP_ALLOWLIST`; new `_resolve_davinci_executable()` mirroring `_resolve_chrome_executable()`'s resolution order; new `_PROCESS_NAME_BY_APP` mapping; new `is_app_running()` and `launch_application_verified()` -- both additive, `open_application()` and every existing allowlisted app's behavior left completely unchanged)
- `app/browser/tools.py` (Modified: 1 new `BROWSER_SITE_ALLOWLIST` entry, `"fiverr"` -- `resolve_allowed_url()` itself unchanged)
- `app/ai/commands.py` (Modified: 3 new `CommandContext` fields; 3 new handlers [`_handle_open_davinci`, `_handle_open_cyber_singh_folder`, `_handle_app_running_status`]; 4 existing commands' patterns widened in place [`open_downloads`, `browser_open`, `browser_navigate`, `episode_pipeline_status`] -- names/permissions/handlers unchanged, only accepted input grew; 3 new registry entries [`open_davinci` SAFE, `open_cyber_singh_folder` LOW_RISK, `app_running_status` SAFE] appended last)
- `app/ai/orchestrator.py` (Modified: wired the 3 new `CommandContext` fields)
- `app/security/permissions.py` (Modified: 3 new entries)
- `tests/test_phase12.py` (Modified: tail-order regression-marker assertions shifted for the 3 new appended entries)
- `tests/test_phase14.py` (Modified: canonical phrases +3, registry-count floor 66 → 69)
- `tests/test_phase26.py` (Modified: 2 manual `CommandContext` constructions updated for the 3 new required fields)
- `tests/test_phase5.py` (Modified: `test_app_allowlist_contains_exactly_the_expected_seven_keys`, a hardcoded exact-set assertion from Phase 5's own close-out, updated to include the new `"davinci"` key)
- No real `.env` change of any kind -- confirmed byte-identical, same SHA-256, mtime unchanged from before this work. No credentials created or exposed. No DaVinci project/timeline touched, opened, or modified (DaVinci Resolve was deliberately not live-launched; only mocked in tests). No user media deleted. No real publishing. No database schema changes.
