"""
Central configuration loader for CYBER AI.

Loads values from environment variables (populated from .env via
python-dotenv). Nothing sensitive is ever hard-coded here, and nothing
from this module should be logged verbatim (see app/core/logging_setup.py
for the secret-redaction filter).
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"

# Load .env if present. In production the real file must exist; in a
# fresh checkout only .env.example exists and we fall back to defaults
# so the app can still boot into a clearly-marked "unconfigured" state.
load_dotenv(dotenv_path=ENV_PATH, override=False)


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


# The microphone must stay open for at least this long, so a full spoken
# command (including a pause mid-sentence) isn't cut off. No configured
# value may go below this — it's clamped up, never rejected outright, so
# a typo like VOICE_LISTEN_SECONDS=1 still produces a working system
# rather than a crash on startup.
MIN_VOICE_LISTEN_SECONDS = 10.0


def _parse_listen_seconds(raw: str | None) -> float:
    try:
        value = float(raw) if raw not in (None, "") else MIN_VOICE_LISTEN_SECONDS
    except (TypeError, ValueError):
        value = MIN_VOICE_LISTEN_SECONDS
    return max(MIN_VOICE_LISTEN_SECONDS, value)


def _parse_int(raw: str | None, default: int) -> int:
    try:
        return int(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _parse_float(raw: str | None, default: float) -> float:
    try:
        return float(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _idle_timeout(raw: str | None, default: float) -> float:
    """Continuous-session idle timeout: 0 or negative disables it (0.0);
    any positive value is floored at 5 s so one mic timeout can't end a session."""
    value = _parse_float(raw, default)
    return 0.0 if value <= 0 else max(5.0, value)


# Baseline pyttsx3 rate (words/minute) that TTS_RATE="normal" resolves to,
# and the reference point used to translate a numeric TTS_RATE into an
# edge-tts prosody percentage (see app/voice/tts.py::edge_rate_percent()).
DEFAULT_TTS_RATE = 175

# How long edge-tts gets to synthesize one utterance before we give up and
# use the offline local voice instead. Without a bound, a half-open socket
# on a flaky network stalls the whole voice pipeline indefinitely.
DEFAULT_TTS_EDGE_TIMEOUT_SECONDS = 25.0

# After an edge-tts failure, skip edge entirely for this long and speak
# through the local voice immediately, instead of paying the timeout again
# on every single utterance while offline. See app/voice/tts.py::FallbackTTS.
DEFAULT_TTS_EDGE_RETRY_SECONDS = 5.0


def _parse_rate(raw: str | None, default: int) -> int:
    """
    TTS_RATE accepts either a plain pyttsx3 words-per-minute integer
    (e.g. "175", unchanged from before this patch) or the word "normal"
    (also "default"), which resolves to DEFAULT_TTS_RATE. Blank/unset
    also falls back to the default. Anything else unparsable falls back
    to the default too, rather than crashing startup over a typo.
    """
    if raw is None:
        return default
    text = raw.strip()
    if text == "" or text.lower() in ("normal", "default"):
        return default
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: os.getenv("CYBER_ENV", "development"))
    host: str = field(default_factory=lambda: os.getenv("CYBER_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.getenv("CYBER_PORT", "8756")))

    # Dashboard auth token. If the user never set one, generate a random
    # per-process token rather than leaving the dashboard unauthenticated.
    dashboard_token: str = field(
        default_factory=lambda: os.getenv("CYBER_DASHBOARD_TOKEN")
        or secrets.token_urlsafe(24)
    )

    ai_provider: str = field(default_factory=lambda: os.getenv("AI_PROVIDER", "anthropic"))
    ai_api_key: str = field(default_factory=lambda: os.getenv("AI_API_KEY", ""))

    anthropic_api_key: str = field(
        default_factory=lambda: os.getenv("ANTHROPIC_API_KEY") or os.getenv("AI_API_KEY", "")
    )
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    cyber_default_provider_order: str = field(
        default_factory=lambda: os.getenv("CYBER_DEFAULT_PROVIDER_ORDER", "claude,gemini,openai")
    )
    claude_model: str = field(
        default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-3-5-sonnet-20241022")
    )
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o"))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    ai_timeout_seconds: float = field(
        default_factory=lambda: max(1.0, _parse_float(os.getenv("AI_TIMEOUT_SECONDS"), 25.0))
    )

    stt_provider: str = field(default_factory=lambda: os.getenv("STT_PROVIDER", "local"))
    stt_api_key: str = field(default_factory=lambda: os.getenv("STT_API_KEY", ""))

    # "edge" (Microsoft Edge neural voices) is the default: it's the only
    # provider that sounds like a natural adult human rather than a
    # robotic desktop voice. "local" (pyttsx3/SAPI, fully offline) is
    # still available and used automatically as a runtime fallback if
    # edge-tts fails (e.g. no internet) -- see app/voice/tts.py's
    # FallbackTTS -- so set TTS_PROVIDER=local explicitly to always stay
    # fully offline instead.
    tts_provider: str = field(default_factory=lambda: os.getenv("TTS_PROVIDER", "edge") or "edge")
    tts_api_key: str = field(default_factory=lambda: os.getenv("TTS_API_KEY", ""))

    # ElevenLabs Neural TTS settings
    elevenlabs_api_key: str = field(default_factory=lambda: os.getenv("ELEVENLABS_API_KEY", ""))
    elevenlabs_voice_id: str = field(
        default_factory=lambda: os.getenv("ELEVENLABS_VOICE_ID", "dVTC43Yewy5fAIcmsISI")
    )
    elevenlabs_voice_id_kanika: str = field(
        default_factory=lambda: os.getenv("ELEVENLABS_VOICE_ID_KANIKA", "p9aflnsbBe1o0aDeQa97")
    )
    elevenlabs_voice: str = field(
        default_factory=lambda: os.getenv("ELEVENLABS_VOICE", "")
    )
    elevenlabs_model_id: str = field(
        default_factory=lambda: os.getenv("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2")
    )
    tts_elevenlabs_retry_seconds: float = field(
        default_factory=lambda: max(1.0, _parse_float(os.getenv("TTS_ELEVENLABS_RETRY_SECONDS"), 60.0))
    )

    # "whisper" (default): reuses the local, offline faster-whisper STT
    # already built for Phase 2 to spot the wake phrase in short chunks —
    # no extra API key, no custom trained model file needed. "porcupine":
    # Picovoice Porcupine, needs WAKE_WORD_ACCESS_KEY + a custom-trained
    # "Hey Cyber" keyword file (see WAKE_WORD_KEYWORD_PATH) since that
    # phrase isn't one of Porcupine's built-in keywords.
    wake_word_engine: str = field(default_factory=lambda: os.getenv("WAKE_WORD_ENGINE", "whisper") or "whisper")
    wake_word_access_key: str = field(default_factory=lambda: os.getenv("WAKE_WORD_ACCESS_KEY", ""))
    # Path to a Porcupine .ppn keyword file trained for "Hey Cyber" at
    # https://console.picovoice.ai/ — only used by WAKE_WORD_ENGINE=porcupine.
    wake_word_keyword_path: str = field(default_factory=lambda: os.getenv("WAKE_WORD_KEYWORD_PATH", ""))
    # Comma-separated accepted wake phrases. Default matches the project
    # spec's configured wake phrase, "cyber wake up".
    wake_phrase: str = field(default_factory=lambda: os.getenv("WAKE_PHRASE", "cyber wake up") or "cyber wake up")
    # How long each "listening for the wake word" audio chunk is, in
    # seconds, for the "whisper" engine. Short on purpose — this is NOT
    # the 10s command-capture window (VOICE_LISTEN_SECONDS), just a quick
    # repeated check while CYBER AI is idle in STANDBY.
    wake_word_chunk_seconds: float = field(
        default_factory=lambda: max(1.0, _parse_float(os.getenv("WAKE_WORD_CHUNK_SECONDS"), 3.0))
    )
    # If true, the dashboard starts the wake-word listener automatically
    # on boot (CYBER AI's resting state is "listening for the wake word"
    # rather than fully idle). Failures to start (e.g. no mic available)
    # are logged, not fatal to the dashboard itself.
    wake_word_autostart: bool = field(default_factory=lambda: _bool(os.getenv("WAKE_WORD_AUTOSTART"), True))
    # Boot-unlocked: reply to ANY utterance without the wake word. Off by
    # default -- background audio (YouTube/TV) made Cyber talk on its own.
    # Real commands still run without the wake word either way.
    cyber_unlocked_free_talk: bool = field(default_factory=lambda: _bool(os.getenv("CYBER_UNLOCKED_FREE_TALK"), False))
    first_wake_greeting_enabled: bool = field(
        # REMOVED on user request (2026-09-26): the voice garbled "Hey Manjot
        # Singh, kive ho?" into "Manjot eh kai po". Default OFF, and the old
        # FIRST_WAKE_GREETING_ENABLED key is deliberately no longer read, so
        # an old .env line cannot bring it back. Only CYBER_FIRST_WAKE_GREETING
        # =true (a new, explicit choice) re-enables it.
        default_factory=lambda: _bool(os.getenv("CYBER_FIRST_WAKE_GREETING"), False)
    )

    # --- Voice I/O (Phase 2) ---
    stt_model_size: str = field(default_factory=lambda: os.getenv("STT_MODEL_SIZE", "small"))
    # Optional smaller model for the always-on wake-word loop only.
    # Empty = use stt_model_size for the wake loop too (previous behaviour).
    wake_stt_model_size: str = field(default_factory=lambda: os.getenv("WAKE_STT_MODEL_SIZE", ""))
    # Empty/unset => auto-detect language per utterance (best default for
    # mixed Hinglish/English speech). Set e.g. "en" or "hi" to force one.
    stt_language: str = field(default_factory=lambda: os.getenv("STT_LANGUAGE", ""))
    # Model used when STT_PROVIDER=gemini (cloud speech-to-text that
    # understands Punjabi). Empty = reuse GEMINI_MODEL.
    gemini_stt_model: str = field(default_factory=lambda: os.getenv("GEMINI_STT_MODEL", ""))
    # Used when TTS_PROVIDER=gemini (natural Punjabi voice). Empty = the
    # defaults in app.voice.tts (gemini-3.8-flash-tts, voice "Kore").
    gemini_tts_model: str = field(default_factory=lambda: os.getenv("GEMINI_TTS_MODEL", ""))
    gemini_tts_voice: str = field(default_factory=lambda: os.getenv("GEMINI_TTS_VOICE", ""))
    # "gurmukhi" (default): Roman Punjabi replies are rewritten in Gurmukhi
    # just before Gemini speaks them (fuller Punjabi pronunciation, ~1-2s
    # extra). "roman": speak the reply text as-is.
    gemini_tts_script: str = field(default_factory=lambda: os.getenv("GEMINI_TTS_SCRIPT", "gurmukhi") or "gurmukhi")
    # Voice lock (app/voice/speaker_verify.py): when true Cyber starts
    # locked and obeys nobody until "Cyber wake up and verify my voice"
    # matches the voice print saved by enroll_my_voice.bat.
    speaker_verify_enabled: bool = field(default_factory=lambda: _bool(os.getenv("SPEAKER_VERIFY_ENABLED"), False))
    speaker_verify_threshold: float = field(
        default_factory=lambda: min(0.99, max(0.5, _parse_float(os.getenv("SPEAKER_VERIFY_THRESHOLD"), 0.75)))
    )
    # Empty = <data_dir>/voice_profile.json
    speaker_profile_path: str = field(default_factory=lambda: os.getenv("SPEAKER_PROFILE_PATH", ""))
    # Empty = <data_dir>/voice_unlock_session.json (Once-Per-Laptop-Boot persistence)
    voice_unlock_session_path: str = field(default_factory=lambda: os.getenv("VOICE_UNLOCK_SESSION_PATH", ""))
    tts_voice: str = field(default_factory=lambda: os.getenv("TTS_VOICE", ""))
    # TTS_RATE is the current name; VOICE_RATE (from the female-voice patch's
    # .env example) is accepted as a fallback so either spelling works.
    # Accepts a plain words-per-minute integer or "normal" (recommended --
    # resolves to DEFAULT_TTS_RATE, a natural conversational pace for both
    # the local and edge providers). See _parse_rate() above.
    tts_rate: int = field(
        default_factory=lambda: _parse_rate(
            os.getenv("TTS_RATE") or os.getenv("VOICE_RATE"), DEFAULT_TTS_RATE
        )
    )
    # Voice pitch offset for the "edge" neural provider only, as an
    # edge-tts prosody string such as "+0Hz", "-2Hz", "+5Hz". "+0Hz" (the
    # default) keeps the neural voice's own natural pitch, which already
    # sounds human; this exists so the pitch can be nudged without code
    # changes. Ignored by the local pyttsx3/SAPI provider, which has no
    # equivalent property.
    tts_pitch: str = field(default_factory=lambda: os.getenv("TTS_PITCH", "+0Hz") or "+0Hz")
    # When true (the default), response text is lightly rewritten for the
    # ear before it is synthesized -- "34%" becomes "34 percent", long
    # Windows paths and URLs stop being spelled out character by character,
    # and punctuation is normalized so the voice pauses in the right
    # places. See app/voice/tts.py::humanize_for_speech(). This only ever
    # affects what is SPOKEN; the response text the pipeline returns and
    # logs is untouched.
    tts_humanize: bool = field(default_factory=lambda: _bool(os.getenv("TTS_HUMANIZE"), True))
    # See DEFAULT_TTS_EDGE_TIMEOUT_SECONDS / DEFAULT_TTS_EDGE_RETRY_SECONDS
    # above. Both are clamped to sane floors so a typo cannot disable the
    # timeout or wedge edge off permanently.
    tts_edge_timeout_seconds: float = field(
        default_factory=lambda: max(
            1.0, _parse_float(os.getenv("TTS_EDGE_TIMEOUT_SECONDS"), DEFAULT_TTS_EDGE_TIMEOUT_SECONDS)
        )
    )
    tts_edge_retry_seconds: float = field(
        default_factory=lambda: max(
            0.0, _parse_float(os.getenv("TTS_EDGE_RETRY_SECONDS"), DEFAULT_TTS_EDGE_RETRY_SECONDS)
        )
    )
    # --- Cyber Phase 3 Human Voice & Playback ---
    cyber_voice_name: str = field(
        default_factory=lambda: os.getenv("CYBER_VOICE_NAME", "en-US-JennyNeural") or "en-US-JennyNeural"
    )
    cyber_first_chunk_max_chars: int = field(
        default_factory=lambda: max(20, _parse_int(os.getenv("CYBER_FIRST_CHUNK_MAX_CHARS"), 60))
    )
    cyber_tts_rate: str = field(
        default_factory=lambda: os.getenv("CYBER_TTS_RATE", "+0%") or "+0%"
    )
    cyber_stream_chunks: bool = field(
        default_factory=lambda: _bool(os.getenv("CYBER_STREAM_CHUNKS"), True)
    )
    cyber_interruption_enabled: bool = field(
        default_factory=lambda: _bool(os.getenv("CYBER_INTERRUPTION_ENABLED"), True)
    )
    cyber_smart_response: bool = field(
        default_factory=lambda: _bool(os.getenv("CYBER_SMART_RESPONSE"), False)
    )
    # Hands-free continuous conversation: after each reply Cyber goes straight
    # back to listening (no wake word, no click) until the user says a sleep
    # phrase or stays silent for CONTINUOUS_LISTEN_TIMEOUT_SECONDS
    # (default 15 min; 0 or negative = never time out, only "Cyber sleep/stop").
    cyber_continuous_mode: bool = field(
        default_factory=lambda: _bool(os.getenv("CYBER_CONTINUOUS_MODE"), True)
    )
    continuous_listen_timeout_seconds: float = field(
        default_factory=lambda: _idle_timeout(os.getenv("CONTINUOUS_LISTEN_TIMEOUT_SECONDS"), 900.0)
    )
    # Preferred TTS voice gender. "female" is the default per the master
    # spec ("sound like a professional female AI assistant"); set to
    # "male" or "any" to disable the female preference/fallback-reporting
    # behaviour in app/voice/tts.py.
    voice_gender: str = field(default_factory=lambda: os.getenv("VOICE_GENDER", "female") or "female")
    # Preferred voice locale, checked against installed voice names/ids.
    # Default is "en-US" (United States English) -- CYBER AI must never
    # default to an Indian-English voice (en-IN); set VOICE_LANGUAGE
    # explicitly if a different locale is actually wanted. Falls back to
    # any English voice if nothing installed matches this locale.
    voice_language: str = field(default_factory=lambda: os.getenv("VOICE_LANGUAGE", "en-US") or "en-US")
    # 0.0-1.0. TTS_VOLUME is the current name; VOICE_VOLUME (the original
    # spelling) is accepted as a fallback so either spelling works -- same
    # pattern as TTS_RATE/VOICE_RATE above. Passed straight to pyttsx3's
    # "volume" property for the local provider, and translated to an
    # edge-tts prosody percentage for the edge provider.
    voice_volume: float = field(
        default_factory=lambda: max(
            0.0,
            min(1.0, _parse_float(os.getenv("VOICE_VOLUME") if os.getenv("VOICE_VOLUME") is not None else os.getenv("TTS_VOLUME"), 1.0)),
        )
    )
    # How long the microphone stays open for one command. VOICE_LISTEN_SECONDS
    # is the current name; VOICE_RECORD_SECONDS is kept as a fallback so a
    # .env written against the first Phase 2 build still works. Never below
    # MIN_VOICE_LISTEN_SECONDS (10s) — smaller configured values are clamped
    # up, not rejected.
    voice_listen_seconds: float = field(
        default_factory=lambda: _parse_listen_seconds(
            os.getenv("VOICE_LISTEN_SECONDS") or os.getenv("VOICE_RECORD_SECONDS")
        )
    )
    voice_initial_timeout_seconds: float = field(
        default_factory=lambda: max(3.0, _parse_float(os.getenv("VOICE_INITIAL_TIMEOUT_SECONDS"), 5.0))
    )
    # VOICE_INPUT_DEVICE is the current name; MIC_DEVICE_INDEX is kept as a
    # fallback so a .env written against the first Phase 2 build still works.
    voice_input_device: str = field(
        default_factory=lambda: os.getenv("VOICE_INPUT_DEVICE") or os.getenv("MIC_DEVICE_INDEX", "")
    )

    projects_root: str = field(default_factory=lambda: os.getenv("PROJECTS_ROOT", str(Path.home())))
    default_browser: str = field(default_factory=lambda: os.getenv("DEFAULT_BROWSER", "chrome"))
    vscode_path: str = field(default_factory=lambda: os.getenv("VSCODE_PATH", "code"))
    # Optional explicit path to chrome.exe (e.g.
    # C:\Program Files\Google\Chrome\Application\chrome.exe). Leave blank
    # to auto-detect the standard Windows install locations instead --
    # see app/windows/launcher.py::_resolve_chrome_executable().
    chrome_path: str = field(default_factory=lambda: os.getenv("CHROME_PATH", ""))

    # --- Browser automation (Phase 6) ---
    # Playwright engine: chromium | firefox | webkit. A fixed allowlist,
    # enforced again in app/browser/manager.py -- never derived from
    # voice input.
    browser_engine: str = field(
        default_factory=lambda: (os.getenv("BROWSER_ENGINE", "chromium") or "chromium").strip().lower()
    )
    # Headless by default -- CYBER AI's automated browser session is a
    # separate, background Chromium instance, not the user's normal
    # visible browser (that's still "open Chrome"/"open <url>" via
    # app/windows/launcher.py, unchanged). Set BROWSER_HEADLESS=false to
    # watch it work.
    browser_headless: bool = field(default_factory=lambda: _bool(os.getenv("BROWSER_HEADLESS"), True))
    # Comma-separated EXTRA domains (e.g. "example.com,mycompany.com")
    # the automated browser may navigate to, on top of the small fixed
    # allowlist in app/browser/tools.py::BROWSER_SITE_ALLOWLIST. Voice
    # input can only ever select an already-allowed site/domain -- never
    # an arbitrary spoken URL -- see
    # app/browser/tools.py::resolve_allowed_url().
    browser_allowed_domains: str = field(default_factory=lambda: os.getenv("BROWSER_ALLOWED_DOMAINS", ""))

    # --- File management (Phase 7) ---
    # Comma-separated EXTRA folders (full paths, e.g.
    # "C:\Users\hp\Projects,D:\Notes") file commands may touch, on top
    # of the small fixed set (Desktop, Documents, Downloads under the
    # current user's profile) in app/files/tools.py. Each extra folder
    # is addressed by voice using its own folder name, lowercased (the
    # example above is reached by saying "projects" or "notes") -- never
    # an arbitrary spoken path. See
    # app/files/tools.py::resolve_safe_path(). No delete operation
    # exists anywhere in app/files/tools.py -- see that module's
    # docstring.
    file_approved_folders: str = field(default_factory=lambda: os.getenv("FILE_APPROVED_FOLDERS", ""))

    # --- Coding assistant (Phase 8) ---
    # How long any single app/automation/tools.py subprocess call (git
    # status/pull, a project's own test run, a project's own build) may
    # run before CYBER AI gives up and reports a clear timeout error
    # instead of hanging the voice pipeline. Generous default -- real
    # builds/tests can legitimately take a while -- but never unbounded.
    automation_command_timeout_seconds: float = field(
        default_factory=lambda: max(
            1.0, _parse_float(os.getenv("AUTOMATION_COMMAND_TIMEOUT_SECONDS"), 120.0)
        )
    )

    # --- YouTube (Phase 9) ---
    # Standard Google OAuth2 client credentials for the YouTube Data
    # API. All optional and blank by default -- app/youtube/tools.py's
    # NullYouTubeProvider reports PROVIDER_NOT_CONFIGURED and refuses
    # every write action until all three are set, and even then this
    # build does not include a real YouTube Data API client (see that
    # module's docstring): no upload/publish/delete is ever silently
    # faked, configured or not.
    youtube_client_id: str = field(default_factory=lambda: os.getenv("YOUTUBE_CLIENT_ID", ""))
    youtube_client_secret: str = field(default_factory=lambda: os.getenv("YOUTUBE_CLIENT_SECRET", ""))
    youtube_refresh_token: str = field(default_factory=lambda: os.getenv("YOUTUBE_REFRESH_TOKEN", ""))

    # --- DaVinci Resolve (Phase 9/10 episode workflow foundation) ---
    # Optional override for a non-standard Resolve install location.
    # Leave blank to use the standard Windows install path -- see
    # app/core/davinci.py.
    davinci_script_api: str = field(default_factory=lambda: os.getenv("DAVINCI_SCRIPT_API", ""))
    # Optional override for a non-standard Resolve.exe location, used
    # only to LAUNCH the application (app/windows/launcher.py) -- a
    # completely separate concern from davinci_script_api above, which
    # is only ever used to read status from an already-running Resolve.
    # Leave blank to use the standard Windows install path.
    davinci_app_path: str = field(default_factory=lambda: os.getenv("DAVINCI_APP_PATH", ""))

    # --- Episode Studio (Phase 15) ---
    # Root folder under which each Cyber Singh episode gets its own
    # structured local workspace (assets/scenes/images/videos/audio/
    # thumbnail/exports/logs subfolders). Leave blank to default to
    # <data_dir>/episodes -- see app/core/episode_studio.py. This is a
    # plain local directory tree only; nothing here talks to an
    # external service.
    episodes_root: str = field(default_factory=lambda: os.getenv("EPISODES_ROOT", ""))

    # --- Image Generation (Phase 17) ---
    # Optional. Blank by default -- app/image/tools.py's
    # NullImageGenerator reports PROVIDER_NOT_CONFIGURED and never
    # attempts a generation until both are set, and even then this
    # build does not include a real image-generation API client (see
    # that module's docstring): no image is ever silently faked,
    # configured or not.
    image_provider: str = field(default_factory=lambda: os.getenv("IMAGE_PROVIDER", ""))
    image_api_key: str = field(default_factory=lambda: os.getenv("IMAGE_API_KEY", ""))
    # --- Video Generation (Phase 19) ---
    # Optional. Blank by default -- app/video/tools.py's
    # NullVideoGenerator reports PROVIDER_NOT_CONFIGURED and never
    # attempts generation until configured.
    video_provider: str = field(default_factory=lambda: os.getenv("VIDEO_PROVIDER", ""))
    video_api_key: str = field(default_factory=lambda: os.getenv("VIDEO_API_KEY", ""))
    # Root folder of the project's own real Cyber Singh lore/reference
    # library (character bible, master identity prompt, reference
    # images) -- app/image/references.py reads it read-only to keep
    # generated images visually consistent instead of inventing an
    # appearance. Leave blank to use this project's own known location;
    # override only if that library lives somewhere else on this
    # machine. Missing/unreachable is handled gracefully (falls back to
    # an embedded transcription of the same reference document) --
    # never blocks generation just because the drive isn't mounted.
    cyber_singh_reference_root: str = field(
        default_factory=lambda: os.getenv("CYBER_SINGH_REFERENCE_ROOT", "")
    )

    # --- Telegram Bot (Phase 4) ---
    # Token from @BotFather — leave blank to disable the Telegram bot.
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    # Comma-separated Telegram chat IDs allowed to use the bot. Blank =
    # anyone can use it (fine while testing, restrict before sharing).
    telegram_allowed_users: str = field(default_factory=lambda: os.getenv("TELEGRAM_ALLOWED_USERS", ""))
    # Auto-start the Telegram bot when the dashboard boots. Only takes
    # effect if TELEGRAM_BOT_TOKEN is set.
    telegram_autostart: bool = field(default_factory=lambda: _bool(os.getenv("TELEGRAM_AUTOSTART"), True))

    # --- Google API (Phase 5: Gmail + Drive) ---
    # OAuth2 client credentials from Google Cloud Console (Desktop app type).
    # Both must be set for Google features to work.
    google_client_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))

    # --- Spotify API (Phase 8: Spotify Control) ---
    # OAuth2 client credentials from Spotify Developer Dashboard.
    spotify_client_id: str = field(default_factory=lambda: os.getenv("SPOTIFY_CLIENT_ID", ""))
    spotify_client_secret: str = field(default_factory=lambda: os.getenv("SPOTIFY_CLIENT_SECRET", ""))

    # --- WhatsApp Business API (Phase 9: WhatsApp) ---
    whatsapp_access_token: str = field(default_factory=lambda: os.getenv("WHATSAPP_ACCESS_TOKEN", ""))
    whatsapp_phone_id: str = field(default_factory=lambda: os.getenv("WHATSAPP_PHONE_ID", ""))
    whatsapp_business_id: str = field(default_factory=lambda: os.getenv("WHATSAPP_BUSINESS_ID", ""))

    confirm_level_2: bool = field(default_factory=lambda: _bool(os.getenv("CONFIRM_LEVEL_2"), True))
    confirm_level_3: bool = field(default_factory=lambda: _bool(os.getenv("CONFIRM_LEVEL_3"), True))

    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data")
    logs_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "logs")

    def is_configured(self) -> bool:
        """True once the user has provided a real .env (not just defaults)."""
        return ENV_PATH.exists()

    def redacted(self) -> dict:
        """Safe-to-display config snapshot for the dashboard/logs."""
        def mask(v: str) -> str:
            return "SET" if v else "NOT SET"

        return {
            "env": self.env,
            "host": self.host,
            "port": self.port,
            "ai_provider": self.ai_provider,
            "ai_api_key": mask(self.ai_api_key),
            "anthropic_api_key": mask(self.anthropic_api_key),
            "openai_api_key": mask(self.openai_api_key),
            "gemini_api_key": mask(self.gemini_api_key),
            "cyber_default_provider_order": self.cyber_default_provider_order,
            "claude_model": self.claude_model,
            "openai_model": self.openai_model,
            "gemini_model": self.gemini_model,
            "ai_timeout_seconds": self.ai_timeout_seconds,
            "stt_provider": self.stt_provider,
            "stt_api_key": mask(self.stt_api_key),
            "tts_provider": self.tts_provider,
            "tts_api_key": mask(self.tts_api_key),
            "wake_word_engine": self.wake_word_engine,
            "wake_word_access_key": mask(self.wake_word_access_key),
            "wake_phrase": self.wake_phrase,
            "wake_word_chunk_seconds": self.wake_word_chunk_seconds,
            "wake_word_autostart": self.wake_word_autostart,
            "first_wake_greeting_enabled": self.first_wake_greeting_enabled,
            "stt_model_size": self.stt_model_size,
            "wake_stt_model_size": self.wake_stt_model_size or self.stt_model_size,
            "stt_language": self.stt_language or "auto",
            "gemini_stt_model": self.gemini_stt_model or self.gemini_model,
            "gemini_tts_model": self.gemini_tts_model or "default",
            "gemini_tts_voice": self.gemini_tts_voice or "default",
            "gemini_tts_script": self.gemini_tts_script,
            "speaker_verify_enabled": self.speaker_verify_enabled,
            "speaker_verify_threshold": self.speaker_verify_threshold,
            "tts_voice": self.tts_voice or "auto-detect",
            "tts_pitch": self.tts_pitch,
            "tts_humanize": self.tts_humanize,
            "tts_edge_timeout_seconds": self.tts_edge_timeout_seconds,
            "tts_edge_retry_seconds": self.tts_edge_retry_seconds,
            "cyber_voice_name": self.cyber_voice_name,
            "cyber_first_chunk_max_chars": self.cyber_first_chunk_max_chars,
            "cyber_tts_rate": self.cyber_tts_rate,
            "cyber_stream_chunks": self.cyber_stream_chunks,
            "cyber_interruption_enabled": self.cyber_interruption_enabled,
            "voice_gender": self.voice_gender or "any",
            "voice_language": self.voice_language or "any",
            "voice_volume": self.voice_volume,
            "voice_listen_seconds": self.voice_listen_seconds,
            "voice_initial_timeout_seconds": self.voice_initial_timeout_seconds,
            "voice_input_device": self.voice_input_device or "ask/auto",
            "chrome_path": self.chrome_path or "auto-detect",
            "browser_engine": self.browser_engine or "chromium",
            "browser_headless": self.browser_headless,
            "browser_allowed_domains": self.browser_allowed_domains or "(none configured)",
            "file_approved_folders": self.file_approved_folders or "(none configured)",
            "automation_command_timeout_seconds": self.automation_command_timeout_seconds,
            "youtube_client_id": mask(self.youtube_client_id),
            "youtube_client_secret": mask(self.youtube_client_secret),
            "youtube_refresh_token": mask(self.youtube_refresh_token),
            "davinci_script_api": self.davinci_script_api or "(auto-detect)",
            "episodes_root": self.episodes_root or "(default: data/episodes)",
            "image_provider": self.image_provider or "(not set)",
            "image_api_key": mask(self.image_api_key),
            "video_provider": self.video_provider or "(not set)",
            "video_api_key": mask(self.video_api_key),
            "cyber_singh_reference_root": self.cyber_singh_reference_root or "(default: project reference library)",
            "telegram_bot_token": mask(self.telegram_bot_token),
            "telegram_allowed_users": self.telegram_allowed_users or "(unrestricted)",
            "telegram_autostart": self.telegram_autostart,
            "google_client_id": mask(self.google_client_id),
            "google_client_secret": mask(self.google_client_secret),
            "confirm_level_2": self.confirm_level_2,
            "confirm_level_3": self.confirm_level_3,
            "dotenv_present": self.is_configured(),
        }


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.logs_dir.mkdir(parents=True, exist_ok=True)
