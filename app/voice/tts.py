"""
Text-to-speech providers for CYBER AI.

Two providers, both usable without an API key:

- "local" (default): pyttsx3, wrapping Windows SAPI voices. Fully
  offline, zero network calls, works the instant Windows is set up.

- "edge": Microsoft Edge's neural text-to-speech voices via the
  `edge-tts` package. Meaningfully more natural/human-sounding, still
  free and keyless, but requires internet access per utterance (audio
  is synthesized by Microsoft's service, not stored/logged by us).
  This is the practical way to get "good TTS quality" without asking
  for a paid API key up front — pick it in .env once you have internet
  available; "local" remains the offline fallback.

Select via TTS_PROVIDER=local|edge in .env.

Voice selection (both providers default to a FEMALE voice):

- VOICE_GENDER=female|male|any (default "female") — the preferred
  speaker gender. "local" auto-detects this from whatever voices
  Windows/SAPI actually has installed (never hard-coded to one voice
  ID); "edge" picks from a small curated table of known-female neural
  voice IDs, since edge-tts's catalog isn't something we can enumerate
  offline.
- VOICE_LANGUAGE=en-US (default) — preferred locale, United States
  English. CYBER AI never defaults to an Indian-English voice; set
  VOICE_LANGUAGE explicitly to something else if that's actually
  wanted. Falls back to any other English voice if nothing installed
  matches the configured locale.
- TTS_VOICE, if set, is an explicit override (a name substring for
  "local", a voice ID for "edge") that skips auto-detection entirely
  — set it if you've picked a specific voice yourself. Recommended
  default for "edge": en-US-JennyNeural (a natural-sounding en-US
  female neural voice), which is also what auto-detection resolves to
  for provider=edge when TTS_VOICE is left blank.
- TTS_RATE and TTS_VOLUME control speaking pace/loudness for both
  providers. TTS_RATE accepts "normal" (recommended -- a natural
  conversational pace) or a plain words-per-minute integer. TTS_VOLUME
  is 0.0-1.0. See app.core.config for parsing details.
- If VOICE_GENDER=female and no female voice can be found at all on
  the "local" provider, this raises a clear error listing every voice
  that *was* detected, rather than silently falling back to whatever
  voice happens to be first/default.

Reliability: if TTS_PROVIDER=edge and a speak() call fails (most
commonly: no internet access), get_tts_provider() wraps it so it
automatically falls back to the local pyttsx3 provider for that one
utterance instead of CYBER AI going silent -- see FallbackTTS below.
Two bounds keep that fallback fast rather than merely eventual:

- TTS_EDGE_TIMEOUT_SECONDS (default 12s) caps how long one edge-tts
  synthesis may take. Without it, a half-open socket on a flaky network
  stalls the entire voice pipeline with no upper bound.
- TTS_EDGE_RETRY_SECONDS (default 60s) is a cooldown: after an edge
  failure, the *next* utterances skip edge entirely and go straight to
  the local voice, so being offline costs the timeout once rather than
  once per sentence. The first success clears the cooldown.

Sounding human: speak() runs its text through humanize_for_speech()
first (TTS_HUMANIZE=true by default). Neural voices take their prosody
almost entirely from punctuation -- edge-tts builds its own SSML and
escapes the text it is given, so literal <break> tags do NOT work and
punctuation is the only pacing lever available. humanize_for_speech()
therefore normalizes punctuation for the ear, and rewrites the things
TTS reliably mangles (percent signs, byte units, bare URLs, long
Windows paths). It changes only what is SPOKEN -- the response text the
pipeline returns, logs, and shows on the dashboard is never touched.

Privacy note: TTS_PROVIDER=edge sends the response text to Microsoft's
speech endpoint to be synthesized. Set TTS_PROVIDER=local to keep every
utterance fully on-device.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import inspect
import os
import re
import tempfile
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Optional

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.voice.errors import TextToSpeechError

logger = get_logger("voice.tts")


# ---------------------------------------------------------------------
# Making the text sound human before it is ever synthesized
# ---------------------------------------------------------------------
#
# Every provider calls humanize_for_speech() at the top of speak(). It is
# deliberately conservative: it rewrites only the handful of things that
# reliably come out wrong (or robotic) when read aloud, and leaves normal
# prose exactly as written. It must never raise -- a bad rewrite is worth
# far less than CYBER AI staying able to talk -- so _humanize() is wrapped
# and any failure falls back to the original text.

# Symbols/units that a TTS engine either spells out letter by letter or
# skips entirely. Ordered longest/most specific first, so "MB/s" is
# matched before "MB". The digit lookbehind keeps a bare "GB" in prose
# ("the GB variant") from being rewritten.
_UNIT_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    (r"(?<=\d)\s*%", " percent"),
    (r"(?<=\d)\s*\u00b0\s*C\b", " degrees celsius"),
    (r"(?<=\d)\s*\u00b0\s*F\b", " degrees fahrenheit"),
    (r"(?<=\d)\s*GB/s\b", " gigabytes per second"),
    (r"(?<=\d)\s*MB/s\b", " megabytes per second"),
    (r"(?<=\d)\s*KB/s\b", " kilobytes per second"),
    (r"(?<=\d)\s*TB\b", " terabytes"),
    (r"(?<=\d)\s*GB\b", " gigabytes"),
    (r"(?<=\d)\s*MB\b", " megabytes"),
    (r"(?<=\d)\s*KB\b", " kilobytes"),
    (r"(?<=\d)\s*ms\b", " milliseconds"),
    (r"\s*->\s*", " to "),
    (r"\s*\u2192\s*", " to "),
    (r"\s+&\s+", " and "),
)

# Openers a person says with a beat after them ("Okay, opening Chrome")
# but that our command responses write without one.
_DISCOURSE_OPENERS = (
    "all right", "alright", "actually", "got it", "okay", "oops",
    "right", "sorry", "sure", "well", "done", "hey", "yes", "no", "ok",
)

_URL_RE = re.compile(r"\bhttps?://[^\s<>\"']+", re.IGNORECASE)
# A Windows path: a drive letter or UNC share, then any number of
# directory components (which MAY contain spaces -- "C:\Program Files\"),
# then a final component that stops at whitespace.
_WIN_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\|\\\\)"          # C:\  or  \\server\
    r"(?:[^\\/:*?\"<>|\r\n]+\\)*"      # zero or more "component\"
    r"[^\s\\/:*?\"<>|\r\n]*"           # final component, no spaces
)
_TERMINAL_PUNCT = ".?!\u2026"


def _speakable_url(match: "re.Match") -> str:
    """
    Turn a full URL into just its host, said the way a person says it:
    "https://www.youtube.com/watch?v=dQw4" -> "youtube dot com". Reading
    the scheme, the www, the path and the query string aloud is the single
    most robotic thing a voice assistant can do.
    """
    url = match.group(0)
    host = url.split("://", 1)[-1].split("/", 1)[0].split("?", 1)[0]
    host = host.split("@")[-1].split(":", 1)[0]
    if host.lower().startswith("www."):
        host = host[4:]
    parts = [part for part in host.split(".") if part]
    if not parts:
        return url
    return " dot ".join(parts)


def _speakable_path(match: "re.Match") -> str:
    """
    Collapse a long Windows path to its final component, which is the part
    that actually carries meaning out loud: "Opened C:\\Program Files\\
    Google\\Chrome\\Application\\chrome.exe" -> "Opened chrome.exe".
    Spelling out every directory and every backslash is pure noise.
    """
    path = match.group(0).rstrip("\\")
    tail = path.rsplit("\\", 1)[-1]
    return tail or match.group(0)


def _humanize(text: str) -> str:
    result = text.replace("\r\n", "\n").replace("\r", "\n")

    # Bare URLs and long paths go first, before the punctuation rules
    # below can chew on the dots and backslashes inside them.
    result = _URL_RE.sub(_speakable_url, result)
    result = _WIN_PATH_RE.sub(_speakable_path, result)

    for pattern, replacement in _UNIT_REPLACEMENTS:
        result = re.sub(pattern, replacement, result)

    # A line break is a full stop to the ear: it is what turns a list of
    # status readings into separately-paced sentences rather than one
    # breathless run-on.
    result = re.sub(r"\s*\n+\s*", ". ", result)

    # A beat after an opening discourse marker.
    for opener in _DISCOURSE_OPENERS:
        pattern = r"^(" + re.escape(opener) + r")\s+(?=[^\s,.!?])"
        rewritten = re.sub(pattern, r"\1, ", result, count=1, flags=re.IGNORECASE)
        if rewritten != result:
            result = rewritten
            break

    # Tidy up whatever the rewrites above left behind.
    result = re.sub(r"[ \t]+", " ", result)
    result = re.sub(r"\s+([,.!?;:])", r"\1", result)
    # Not before a digit: "1,000" must stay one number.
    result = re.sub(r"([,;:])(?=[^\s\d])", r"\1 ", result)
    # Only before a capital: a sentence boundary. This deliberately leaves
    # "chrome.exe" and "youtube.com" alone.
    result = re.sub(r"([.!?])(?=[A-Z])", r"\1 ", result)
    result = re.sub(r"\.\s*\.(?!\.)", ".", result)
    result = result.strip()

    # A trailing full stop is what makes the voice land the sentence
    # instead of trailing off mid-breath.
    if result and result[-1] not in _TERMINAL_PUNCT:
        result += "."
    return result


# Old alias the user does not want to be called. Matched as a whole word so
# "ਪਰਮਾਤਮਾ", "parameter" and the "Param World AI" channel name are untouched.
_USER_ALIAS_SUBS = (
    (re.compile(r"ਮਨਜੋਤ ਸਿੰਘ ਪਰਮ(?![\u0A00-\u0A7F])"), "ਮਨਜੋਤ ਸਿੰਘ"),
    (re.compile(r"(?<![\u0A00-\u0A7F])ਪਰਮ(?![\u0A00-\u0A7F])"), "ਮਨਜੋਤ"),
    (re.compile(r"(?<![\u0900-\u0963\u0966-\u097F])परम(?![\u0900-\u0963\u0966-\u097F])"), "मनजोत"),
    (re.compile(r"(?i)\bparam\b(?!\s+world)"), "Manjot"),
)


def scrub_user_alias(text: str) -> str:
    """Replace the retired alias with the user's name before it is spoken."""
    if not text:
        return text
    for pattern, repl in _USER_ALIAS_SUBS:
        text = pattern.sub(repl, text)
    return text


# Words the voices mispronounce. In a Punjabi sentence "VS Code" was read
# "versus code" and "ਸਕਰੀਨਸ਼ਾਟ" as "ਸਕਰੀਨ ਸਾਠ"; English-only text just
# gets the letters spaced so it is never "versus".
_GURMUKHI_ANY_RE = re.compile(r"[਀-੿]")
_VS_CODE_RE = re.compile(r"\b(?:vs\.?\s*code|vscode|v\.\s*s\.\s*code|versus\s+code)\b", re.IGNORECASE)
_SCREENSHOT_RE = re.compile(r"\bscreen\s*shots?\b|ਸਕਰੀਨ\s*(?:ਸ਼|ਸ਼)ਾਟ|ਸਕ੍ਰੀਨ\s+ਸ਼ਾਟ", re.IGNORECASE)


def fix_pronunciation(text: str) -> str:
    """Respell words the TTS voices get wrong (VS Code, screenshot)."""
    if not text:
        return text
    if _GURMUKHI_ANY_RE.search(text):
        text = _VS_CODE_RE.sub("ਵੀ ਐੱਸ ਕੋਡ", text)
        return _SCREENSHOT_RE.sub("ਸਕ੍ਰੀਨਸ਼ਾਟ", text)
    return _VS_CODE_RE.sub("V S Code", text)


def humanize_for_speech(text: str) -> str:
    """
    Rewrite `text` for the ear. Returns `text` unchanged when it is empty
    or when TTS_HUMANIZE is off, and never raises: any failure inside the
    rewrite is logged and the original text is spoken instead.

    This affects ONLY what is spoken. Callers keep passing -- and the
    pipeline keeps returning and logging -- the original response string.
    """
    if not text or not text.strip():
        return text
    text = fix_pronunciation(scrub_user_alias(text))
    if not getattr(settings, "tts_humanize", True):
        return text
    try:
        return _humanize(text)
    except Exception as exc:  # pragma: no cover - must never mute CYBER AI
        logger.warning("humanize_for_speech failed (%s); speaking the original text.", exc)
        return text


# ---------------------------------------------------------------------
# Audio playback for synthesized files
# ---------------------------------------------------------------------


def _play_with_soundfile(path: str) -> None:
    import sounddevice
    import soundfile

    from app.voice.state import voice_state

    data, samplerate = soundfile.read(path, dtype="float32", always_2d=True)
    with voice_state.track_playback(data, samplerate):
        sounddevice.play(data, samplerate)
        sounddevice.wait()


def _play_with_playsound(path: str) -> None:
    from playsound import playsound

    playsound(path)


def _play_with_winmm(path: str) -> None:
    """Last resort: drive the Windows MCI player directly through ctypes."""
    import ctypes

    alias = "cyber_ai_tts"
    mci = ctypes.windll.winmm.mciSendStringW
    buffer = ctypes.create_unicode_buffer(64)
    try:
        if mci('open "' + path + '" type mpegvideo alias ' + alias, None, 0, None) != 0:
            raise RuntimeError("MCI could not open the audio file")
        mci("play " + alias + " wait", None, 0, None)
    finally:
        mci("close " + alias, buffer, 64, None)


# Tried in order; the first backend that both imports and plays wins.
# soundfile+sounddevice leads because sounddevice is already a Phase 2
# dependency, it blocks deterministically until playback finishes, and it
# has none of playsound's trouble with spaces or unicode in temp paths.
_AUDIO_PLAYERS = (
    ("soundfile+sounddevice", _play_with_soundfile),
    ("playsound", _play_with_playsound),
    ("winmm", _play_with_winmm),
)


def _play_audio_file(path: str) -> None:
    """
    Play `path`, blocking until it finishes, trying each backend in turn.
    Raises TextToSpeechError only if every backend fails -- which is what
    FallbackTTS catches to switch to the offline voice.
    """
    failures: list[str] = []
    for name, player in _AUDIO_PLAYERS:
        try:
            player(path)
            return
        except Exception as exc:
            failures.append(name + ": " + str(exc))
            logger.debug("Audio backend %s failed: %s", name, exc)
    raise TextToSpeechError(
        "Could not play the synthesized audio with any available backend ("
        + "; ".join(failures)
        + "). Install one with: pip install soundfile"
    )


# ---------------------------------------------------------------------
# Local (pyttsx3 / Windows SAPI) voice detection and selection
# ---------------------------------------------------------------------

# Windows SAPI's pyttsx3 `.gender` attribute is frequently blank/unreliable
# in practice, so name/id matching against known Windows voice names is the
# dependable signal. These lists only cover *common* shipped Windows/SAPI
# voices (including the Indian-English "Heera"/"Ravi" pair) plus common
# neural-voice naming, and are used only as a fallback when the SAPI
# `.gender` property itself doesn't say.
FEMALE_NAME_HINTS = (
    "zira", "hazel", "susan", "heera", "eva", "salli", "joanna", "kendra",
    "kimberly", "ivy", "kajal", "priya", "neerja", "aditi", "raveena",
    "shreya", "kalpana", "catherine", "linda", "michelle", "allison",
    "samantha", "victoria", "karen", "tessa", "moira", "female",
)
MALE_NAME_HINTS = (
    "david", "mark", "james", "guy", "ravi", "hemant", "george", "daniel",
    "matthew", "brian", "justin", "eric", "kevin", "tom", "fred", "male",
)


def _voice_gender(voice) -> str:
    """Best-effort "female" / "male" / "unknown" guess for a pyttsx3 voice."""
    reported = str(getattr(voice, "gender", "") or "").lower()
    if "female" in reported:
        return "female"
    if "male" in reported:
        return "male"
    haystack = f"{getattr(voice, 'name', '') or ''} {getattr(voice, 'id', '') or ''}".lower()
    if any(hint in haystack for hint in FEMALE_NAME_HINTS):
        return "female"
    if any(hint in haystack for hint in MALE_NAME_HINTS):
        return "male"
    return "unknown"


def _matches_language(voice, language: str) -> bool:
    if not language:
        return True
    haystack = f"{getattr(voice, 'name', '') or ''} {getattr(voice, 'id', '') or ''}".lower()
    lang = language.strip().lower().replace("_", "-")
    if lang in haystack:
        return True
    parts = [p for p in lang.split("-") if p]
    return bool(parts) and all(p in haystack for p in parts)


def _looks_english(voice) -> bool:
    haystack = f"{getattr(voice, 'name', '') or ''} {getattr(voice, 'id', '') or ''}".lower()
    return "en-" in haystack or "english" in haystack or haystack.startswith("en")


def list_local_voices() -> list[dict]:
    """
    Enumerate every voice pyttsx3/Windows SAPI can currently see, with our
    best guess at gender and locale match. Used both for auto-selecting a
    voice and for `python -m app.voice.cli_test --list-voices` so you can
    see exactly what's installed and what CYBER AI thinks each one is.
    """
    try:
        import pyttsx3
    except Exception as exc:
        raise TextToSpeechError(
            "The 'pyttsx3' package is not installed. Run: pip install pyttsx3"
        ) from exc

    try:
        engine = pyttsx3.init()
        raw_voices = engine.getProperty("voices") or []
    except Exception as exc:
        raise TextToSpeechError(f"Could not enumerate local TTS voices: {exc}") from exc

    preferred_language = settings.voice_language
    voices: list[dict] = []
    for v in raw_voices:
        voices.append(
            {
                "id": getattr(v, "id", ""),
                "name": getattr(v, "name", "") or getattr(v, "id", ""),
                "gender": _voice_gender(v),
                "matches_preferred_language": _matches_language(v, preferred_language),
                "is_english": _looks_english(v),
            }
        )
    return voices


def _select_local_voice(voices: list[dict], gender: str, language: str) -> dict | None:
    """
    Pick the best-matching voice for the requested gender/language, in
    order of preference: (gender + language) -> (gender + English) ->
    (gender only). Returns None if nothing matches the requested gender
    at all (the caller decides what to do about that — see speak()).
    """
    gender = (gender or "").strip().lower()
    if gender in ("", "any"):
        # No gender preference: still prefer the requested language if we
        # can, otherwise just take the first detected voice.
        for v in voices:
            if _matches_language_dict(v, language):
                return v
        return voices[0] if voices else None

    def gender_ok(v: dict) -> bool:
        return v["gender"] == gender

    for v in voices:
        if gender_ok(v) and _matches_language_dict(v, language):
            return v
    for v in voices:
        if gender_ok(v) and v["is_english"]:
            return v
    for v in voices:
        if gender_ok(v):
            return v
    return None


def _matches_language_dict(voice: dict, language: str) -> bool:
    if not language:
        return True
    return bool(voice.get("matches_preferred_language"))


class TTSProvider(ABC):
    @abstractmethod
    def speak(self, text: str) -> None:
        """Synthesize and play `text` out loud. Blocks until playback finishes."""

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        """
        Synthesize `text` and write audio output to `out_path`.
        Returns synthesis latency in seconds without blocking on playback.
        """
        raise NotImplementedError


# pyttsx3's SAPI5 driver on Windows has a well-documented limitation:
# creating a SECOND engine via pyttsx3.init() in the same process
# shortly after a previous one (without it being fully torn down first)
# frequently makes the second engine's runAndWait() return immediately
# with NO audio produced -- no exception, nothing logged, just silence.
# This is the confirmed root cause of "NYRA speaks the first-wake
# greeting but then never replies to the actual command that follows
# it in the same wake cycle" (two speak() calls landing on the local
# fallback back-to-back). The documented, correct fix is to reuse a
# single engine instance across calls rather than re-initializing it
# every time -- so LocalPyttsx3TTS.speak() below calls
# _get_pyttsx3_engine() instead of pyttsx3.init() directly.
_pyttsx3_engine = None
_pyttsx3_engine_lock = threading.Lock()


def _get_pyttsx3_engine():
    global _pyttsx3_engine
    with _pyttsx3_engine_lock:
        if _pyttsx3_engine is None:
            import pyttsx3

            _pyttsx3_engine = pyttsx3.init()
        return _pyttsx3_engine


def reset_pyttsx3_engine_cache() -> None:
    """Test-only reset hook: drops the cached engine so the next
    speak() call re-initializes. Real production code never calls
    this -- tests that install a fresh fake `pyttsx3` module call it
    so their fake is actually exercised instead of a stale cached
    engine from an earlier test."""
    global _pyttsx3_engine
    with _pyttsx3_engine_lock:
        _pyttsx3_engine = None


class LocalPyttsx3TTS(TTSProvider):
    def __init__(
        self,
        voice: str | None = None,
        rate: int | None = None,
        gender: str | None = None,
        language: str | None = None,
        volume: float | None = None,
    ):
        # An explicit TTS_VOICE always wins (exact opt-out of auto-detection).
        self.voice = voice if voice is not None else settings.tts_voice
        self.rate = rate if rate is not None else settings.tts_rate
        self.gender = gender if gender is not None else settings.voice_gender
        self.language = language if language is not None else settings.voice_language
        self.volume = volume if volume is not None else settings.voice_volume

    def speak(self, text: str) -> None:
        try:
            import pyttsx3  # noqa: F401 -- import check only; the engine itself comes from the cache below
        except Exception as exc:
            raise TextToSpeechError(
                "The 'pyttsx3' package is not installed. Run: pip install pyttsx3"
            ) from exc

        try:
            # Reuses a single cached engine (_get_pyttsx3_engine()) rather
            # than pyttsx3.init() fresh every call -- see that function's
            # docstring for why a second init() in the same process
            # reliably produces silent, no-op speech on Windows.
            engine = _get_pyttsx3_engine()
            if self.rate:
                engine.setProperty("rate", self.rate)
            if self.volume is not None:
                engine.setProperty("volume", self.volume)

            selected_id = self._resolve_voice_id(engine)
            if selected_id is not None:
                engine.setProperty("voice", selected_id)

            engine.say(humanize_for_speech(text))
            engine.runAndWait()
        except TextToSpeechError:
            raise
        except Exception as exc:
            raise TextToSpeechError(f"Local text-to-speech failed: {exc}") from exc

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        try:
            import pyttsx3  # noqa: F401
        except Exception as exc:
            raise TextToSpeechError(
                "The 'pyttsx3' package is not installed. Run: pip install pyttsx3"
            ) from exc

        start_time = time.perf_counter()
        try:
            engine = _get_pyttsx3_engine()
            if self.rate:
                engine.setProperty("rate", self.rate)
            if self.volume is not None:
                engine.setProperty("volume", self.volume)

            selected_id = self._resolve_voice_id(engine)
            if selected_id is not None:
                engine.setProperty("voice", selected_id)

            engine.save_to_file(humanize_for_speech(text), out_path)
            engine.runAndWait()
        except TextToSpeechError:
            raise
        except Exception as exc:
            raise TextToSpeechError(f"Local text-to-speech save failed: {exc}") from exc

        latency = time.perf_counter() - start_time
        return latency

    def _resolve_voice_id(self, engine) -> str | None:
        # 1) explicit override (unchanged behaviour from before this patch)
        if self.voice:
            for v in engine.getProperty("voices"):
                if self.voice.lower() in (v.name or "").lower() or self.voice == v.id:
                    return v.id
            logger.warning(
                "TTS_VOICE=%r did not match any installed voice; falling back to "
                "gender/language auto-detection.",
                self.voice,
            )

        # 2) auto-detect by gender/language preference
        voices = list_local_voices()
        chosen = _select_local_voice(voices, self.gender, self.language)
        if chosen is not None:
            logger.info(
                "Auto-selected TTS voice: %s (gender=%s, matches %s=%s)",
                chosen["name"], chosen["gender"], self.language or "any",
                chosen["matches_preferred_language"],
            )
            return chosen["id"]

        # 3) nothing matched the requested gender at all — report clearly
        # instead of silently picking whatever pyttsx3 defaults to.
        if (self.gender or "").strip().lower() == "female":
            if voices:
                listing = "; ".join(f"{v['name']!r} (gender={v['gender']})" for v in voices)
            else:
                listing = "(no voices detected at all)"
            raise TextToSpeechError(
                "No female voice could be detected on this system. "
                f"Voices found: {listing}. Install a female English voice via "
                "Windows Settings -> Time & Language -> Speech -> Manage voices, "
                "or set TTS_VOICE in .env to one of the voice names listed above."
            )

        # Gender preference was "male"/"any"/unset and nothing matched —
        # leave the engine's own default voice in place.
        return None


# ---------------------------------------------------------------------
# Edge TTS (curated female-voice defaults; edge-tts's catalog can't be
# enumerated offline the way pyttsx3's local voices can)
# ---------------------------------------------------------------------

EDGE_FEMALE_VOICES = {
    "en-in": "en-IN-NeerjaNeural",
    "hi-in": "hi-IN-SwaraNeural",
    "pa-in": "hi-IN-SwaraNeural",
    "en-us": "en-US-JennyNeural",
    "en-gb": "en-GB-SoniaNeural",
    "en-au": "en-AU-NatashaNeural",
}
DEFAULT_EDGE_FEMALE_VOICE = "en-US-JennyNeural"
DEFAULT_EDGE_MALE_VOICE = "en-US-GuyNeural"

# Known aliases / misconfigured names mapped to valid edge-tts counterparts
EDGE_VOICE_ALIASES = {
    "hi-in-ananyaneural": "hi-IN-SwaraNeural",
}

# Known-good en-US female neural voices, for TTS_VOICE in .env. Jenny is
# the default (warm, conversational, the best all-round fit for an
# assistant). Ava is the newest and generally the most natural-sounding;
# Aria is more newsreader-formal; Emma sits between the two. Swapping is
# a one-line .env change -- no code change needed.
EDGE_EN_US_FEMALE_VOICES = (
    "en-US-JennyNeural",
    "en-US-AvaNeural",
    "en-US-AriaNeural",
    "en-US-EmmaNeural",
)


import re

def _is_punjabi(text: str) -> bool:
    """
    Rudimentary detection for Punjabi/Hinglish text based on common Roman Punjabi keywords.
    Uses regex word boundaries to avoid false positives (e.g. 'gal' matching 'galaxy').
    """
    # A few very common Roman Punjabi words.
    punjabi_keywords = [
        r"\baa\b", r"\bae\b", r"\bki\b", r"\bkive\b", r"\bkiddan\b", r"\bnai\b", r"\bhune\b", r"\bfer\b",
        r"\bkithe\b", r"\bmainu\b", r"\btainu\b", r"\btuhada\b", r"\bsadda\b", r"\bkarda\b", r"\bkardi\b",
        r"\bhaanji\b", r"\bhanji\b", r"\bsri akal\b", r"\bsat sri\b", r"\bpaji\b", r"\bpaaji\b", r"\bgal\b",
        r"\bkaro\b", r"\bmera\b", r"\bmeri\b", r"\bhaige\b", r"\bsi\b", r"\bassi\b", r"\baaho\b", r"\boho\b"
    ]
    pattern = re.compile("|".join(punjabi_keywords), re.IGNORECASE)
    return bool(pattern.search(text))


def _guard_against_indian_voice(voice: str, language: str) -> str:
    """
    Hard safety net for the project rule "never use an en-IN voice unless
    en-IN was actually asked for". A misconfigured TTS_VOICE (or a future
    edit to the table above) must not be able to smuggle an Indian-English
    voice in while VOICE_LANGUAGE says en-US. Asking for en-IN explicitly
    still works -- this narrows what happens by ACCIDENT, not what is
    selectable on purpose.
    """
    requested_language = (language or "").strip().lower().replace("_", "-")
    if requested_language.startswith("en-in") or requested_language.startswith("hi") or requested_language.startswith("pa"):
        return voice
    if "en-in" in (voice or "").lower():
        logger.warning(
            "TTS voice %r is an Indian-English (en-IN) voice but VOICE_LANGUAGE is %r; "
            "using %s instead. Set VOICE_LANGUAGE=en-IN if en-IN is genuinely wanted.",
            voice, language or "(unset)", DEFAULT_EDGE_FEMALE_VOICE,
        )
        return DEFAULT_EDGE_FEMALE_VOICE
    return voice


# The neural voices read a shade faster than a person actually talks. A
# few percent slower is the difference between "reading it out" and
# "saying it", and it is the single biggest pacing win available: it
# lengthens the micro-pauses at commas and full stops along with the
# words. Applied ONLY when the rate is the unconfigured default
# (TTS_RATE unset or "normal") -- an explicitly configured words-per-
# minute value is honoured exactly as written.
DEFAULT_EDGE_RATE_PERCENT = -4


def edge_rate_percent(rate: int | None) -> str:
    """
    Translate a pyttsx3-style words-per-minute rate into the percentage
    offset string edge-tts's Communicate(rate=...) expects (e.g. "+0%",
    "-10%"), relative to app.core.config.DEFAULT_TTS_RATE ("normal").
    Clamped to a modest +/-50% so a misconfigured value can't produce
    unintelligibly fast/slow speech.

    At exactly DEFAULT_TTS_RATE -- i.e. TTS_RATE is unset or "normal" --
    this returns DEFAULT_EDGE_RATE_PERCENT rather than "+0%", so the
    out-of-the-box voice is conversational without anyone having to tune
    .env. See DEFAULT_EDGE_RATE_PERCENT above.
    """
    from app.core.config import DEFAULT_TTS_RATE

    if not rate:
        return "+0%"
    if rate == DEFAULT_TTS_RATE:
        percent = DEFAULT_EDGE_RATE_PERCENT
    else:
        percent = round((rate - DEFAULT_TTS_RATE) / DEFAULT_TTS_RATE * 100)
    percent = max(-50, min(50, percent))
    sign = "+" if percent >= 0 else ""
    return f"{sign}{percent}%"


def edge_volume_percent(volume: float | None) -> str:
    """
    Translate a 0.0-1.0 volume into the percentage offset string
    edge-tts's Communicate(volume=...) expects (e.g. "+0%", "-50%"),
    relative to 1.0 ("full volume" / "+0%").
    """
    if volume is None:
        return "+0%"
    volume = max(0.0, min(1.0, volume))
    percent = round((volume - 1.0) * 100)
    sign = "+" if percent >= 0 else ""
    return f"{sign}{percent}%"


def _default_edge_voice(language: str, gender: str) -> str:
    gender = (gender or "female").strip().lower()
    if gender == "male":
        return DEFAULT_EDGE_MALE_VOICE
    if gender == "any":
        return EDGE_FEMALE_VOICES.get((language or "").strip().lower(), DEFAULT_EDGE_FEMALE_VOICE)
    # "female" (default): prefer the exact configured locale (en-US by
    # default), gracefully falling back to a known English female voice.
    key = (language or "").strip().lower()
    return _guard_against_indian_voice(
        EDGE_FEMALE_VOICES.get(key, DEFAULT_EDGE_FEMALE_VOICE), language
    )


def _edge_supports_pitch(edge_tts_module) -> bool:
    """
    `pitch=` exists in edge-tts >= 6.1.6. Feature-detect it so an older
    pinned version degrades to no pitch control instead of crashing, and
    so a faked edge_tts module in the tests doesn't have to model it.
    """
    try:
        params = inspect.signature(edge_tts_module.Communicate.__init__).parameters
    except (TypeError, ValueError):
        return False
    supported = "pitch" in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
    )
    if not supported:
        logger.debug("Installed edge-tts does not accept pitch=; ignoring TTS_PITCH.")
    return supported


_GURMUKHI_RE = re.compile(r"[\u0A00-\u0A7F]")


def _is_indian_voice(voice: str) -> bool:
    v = (voice or "").lower()
    return any(p in v for p in ("hi-in", "en-in", "pa-in", "swara", "neerja", "madhur", "prabhat"))


def gurmukhi_to_deva(text: str) -> str:
    """
    Direct phonetic transliteration from Gurmukhi script (\u0A00-\u0A7F) to
    Devanagari script (\u0900-\u097F). Enables Microsoft Edge neural voices
    like hi-IN-SwaraNeural to synthesize Punjabi without 'No audio was received'
    failures.
    """
    if not text or not _GURMUKHI_RE.search(text):
        return text
    res = []
    i = 0
    length = len(text)
    while i < length:
        c = text[i]
        code = ord(c)
        if 0x0A00 <= code <= 0x0A7F:
            if c == "\u0a71":  # Gurmukhi Adhak: geminates next consonant
                if i + 1 < length:
                    nxt = text[i + 1]
                    nxt_code = ord(nxt)
                    deva_nxt = chr(nxt_code - 0x0100) if 0x0A00 <= nxt_code <= 0x0A7F else nxt
                    res.append(deva_nxt + "\u094d")
                i += 1
                continue
            elif c in ("\u0a70", "\u0a02"):  # Tippi / Bindi -> Anusvara
                res.append("\u0902")
            else:
                res.append(chr(code - 0x0100))
        else:
            res.append(c)
        i += 1
    return "".join(res)


PUNJABI_SPEECH_MAP = {
    "Hey Manjot Singh, kive ho?": "ਹੇ ਮਨਜੋਤ ਸਿੰਘ, ਕਿਵੇਂ ਹੋ?",
    "Changa laggya sun ke. Dass, ki karna?": "ਚੰਗਾ ਲੱਗਿਆ ਸੁਣ ਕੇ। ਦੱਸੋ, ਕੀ ਕਰਨਾ ਹੈ?",
    "Maaf karin, samajh nai aayi. Fer to kehna?": "ਮਾਫ਼ ਕਰਨਾ, ਸਮਝ ਨਹੀਂ ਆਈ। ਫਿਰ ਤੋਂ ਕਹਿਣਾ?",
    "Changa fer, main chaldi aan. Jadon marzi bula layin.": "ਚੰਗਾ ਫਿਰ, ਮੈਂ ਚੱਲਦੀ ਹਾਂ। ਜਦੋਂ ਮਰਜ਼ੀ ਬੁਲਾ ਲੈਣਾ।",
    "Main bilkul ready haan. Dasso, tussi ki keh rahe si?": "ਮੈਂ ਬਿਲਕੁਲ ਤਿਆਰ ਹਾਂ। ਦੱਸੋ, ਤੁਸੀਂ ਕੀ ਕਹਿ ਰਹੇ ਸੀ?",
    "Main bilkul ready haan.": "ਮੈਂ ਬਿਲਕੁਲ ਤਿਆਰ ਹਾਂ।",
    "Hanji Sir.": "ਹਾਂਜੀ ਸਰ।",
    "Awaaz pakki ho gayi, Manjot ji. Hun main tuhadi har gal mannangi. Dasso ki karna aa?": "ਮੈਂ ਤੁਹਾਨੂੰ ਪਹਿਚਾਣ ਲਿਆ ਮਨਜੋਤ ਸਿੰਘ। ਦੱਸੋ ਜੀ, ਹੁਣ ਕੀ ਹੁਕਮ ਹੈ?",
    "ਮੈਂ ਤੁਹਾਨੂੰ ਪਹਿਚਾਣ ਲਿਆ ਮਨਜੋਤ ਸਿੰਘ। ਦੱਸੋ ਜੀ, ਹੁਣ ਕੀ ਹੁਕਮ ਹੈ?": "ਮੈਂ ਤੁਹਾਨੂੰ ਪਹਿਚਾਣ ਲਿਆ ਮਨਜੋਤ ਸਿੰਘ। ਦੱਸੋ ਜੀ, ਹੁਣ ਕੀ ਹੁਕਮ ਹੈ?",
    "Maaf karna, eh awaaz Manjot ji di nahi lagdi. Main kam nahi kar sakdi.": "ਮਾਫ਼ ਕਰਨਾ, ਇਹ ਆਵਾਜ਼ ਮਨਜੋਤ ਜੀ ਦੀ ਨਹੀਂ ਲੱਗਦੀ। ਮੈਂ ਕੰਮ ਨਹੀਂ ਕਰ ਸਕਦੀ।",
    "Main lock aa. Pehla bolo: NYRA, verify my voice.": "ਮੈਂ ਲੌਕ ਹਾਂ। ਪਹਿਲਾਂ ਬੋਲੋ: ਨਾਇਰਾ, ਵੈਰੀਫਾਈ ਮਾਈ ਵੌਇਸ।",
    "Theek aa, main lock ho gayi aa. Dobara kam layi apni awaaz verify karo.": "ਠੀਕ ਹੈ, ਮੈਂ ਲੌਕ ਹੋ ਗਈ ਹਾਂ। ਦੁਬਾਰਾ ਕੰਮ ਲਈ ਆਪਣੀ ਆਵਾਜ਼ ਵੈਰੀਫਾਈ ਕਰੋ।",
    "Awaaz saaf nahi aayi. Dobara bolo: NYRA, verify my voice.": "ਆਵਾਜ਼ ਸਾਫ਼ ਨਹੀਂ ਆਈ। ਦੁਬਾਰਾ ਬੋਲੋ: ਨਾਇਰਾ, ਵੈਰੀਫਾਈ ਮਾਈ ਵੌਇਸ।",
    "Hale tuhadi awaaz save nahi aa. Pehla enroll my voice wali file chalao.": "ਹਾਲੇ ਤੁਹਾਡੀ ਆਵਾਜ਼ ਸੇਵ ਨਹੀਂ ਹੈ। ਪਹਿਲਾਂ ਇਨਰੋਲ ਮਾਈ ਵੌਇਸ ਵਾਲੀ ਫ਼ਾਈਲ ਚਲਾਓ।",
    "Bahut vaari galat awaaz aayi. Das minute baad dobara koshish karna.": "ਬਹੁਤ ਵਾਰੀ ਗ਼ਲਤ ਆਵਾਜ਼ ਆਈ। ਦਸ ਮਿੰਟ ਬਾਅਦ ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰਨਾ।",
    "Awaaz check karan wala system hale chal nahi reha, esliye main lock hi rahangi.": "ਆਵਾਜ਼ ਚੈੱਕ ਕਰਨ ਵਾਲਾ ਸਿਸਟਮ ਹਾਲੇ ਚੱਲ ਨਹੀਂ ਰਿਹਾ।",
}

ROMAN_TO_GURMUKHI_WORDS = {
    "main": "ਮੈਂ", "haan": "ਹਾਂ", "haanji": "ਹਾਂਜੀ", "hanji": "ਹਾਂਜੀ", "tussi": "ਤੁਸੀਂ",
    "tusi": "ਤੁਸੀਂ", "kive": "ਕਿਵੇਂ", "kiddan": "ਕਿੱਦਾਂ", "vadhiya": "ਵਧੀਆ", "vadiya": "ਵਧੀਆ",
    "theek": "ਠੀਕ", "thik": "ਠੀਕ", "chal": "ਚੱਲ", "reha": "ਰਿਹਾ", "rehi": "ਰਹੀ", "rehe": "ਰਹੇ",
    "dass": "ਦੱਸੋ", "dasso": "ਦੱਸੋ", "changa": "ਚੰਗਾ", "laggya": "ਲੱਗਿਆ", "karna": "ਕਰਨਾ",
    "karo": "ਕਰੋ", "karange": "ਕਰਾਂਗੇ", "sakdi": "ਸਕਦੀ", "sakda": "ਸਕਦਾ", "maaf": "ਮਾਫ਼",
    "karin": "ਕਰਨਾ", "samajh": "ਸਮਝ", "nai": "ਨਹੀਂ", "nahi": "ਨਹੀਂ", "aayi": "ਆਈ",
    "aaya": "ਆਇਆ", "fer": "ਫਿਰ", "kehna": "ਕਹਿਣਾ", "kaho": "ਕਹੋ", "bilkul": "ਬਿਲਕੁਲ",
    "ready": "ਤਿਆਰ", "awaaz": "ਆਵਾਜ਼", "awaz": "ਆਵਾਜ਼", "pakki": "ਪੱਕੀ", "pehchan": "ਪਹਿਚਾਣ",
    "manjot": "ਮਨਜੋਤ", "ji": "ਜੀ", "hun": "ਹੁਣ", "tuhadi": "ਤੁਹਾਡੀ",
    "tuhada": "ਤੁਹਾਡਾ", "har": "ਹਰ", "gal": "ਗੱਲ", "mannangi": "ਮੰਨਾਂਗੀ",
    "pehle": "ਪਹਿਲਾਂ", "pehla": "ਪਹਿਲਾਂ", "bolo": "ਬੋਲੋ", "verify": "ਵੈਰੀਫਾਈ",
    "voice": "ਵੌਇਸ", "saaf": "ਸਾਫ਼", "dobara": "ਦੁਬਾਰਾ", "hale": "ਹਾਲੇ",
    "bahut": "ਬਹੁਤ", "vaari": "ਵਾਰੀ", "galat": "ਗ਼ਲਤ", "koshish": "ਕੋਸ਼ਿਸ਼",
    "sat": "ਸਤਿ", "sri": "ਸ੍ਰੀ", "akal": "ਅਕਾਲ", "sab": "ਸਭ", "haal": "ਹਾਲ",
    "chaal": "ਚਾਲ", "saare": "ਸਾਰੇ",
    # Everyday reply words (Gemini replies in Roman Punjabi; left in Latin,
    # hi-IN-SwaraNeural reads "Main" as English "main").
    "kar": "ਕਰ", "ditta": "ਦਿੱਤਾ", "dita": "ਦਿੱਤਾ", "ditti": "ਦਿੱਤੀ", "diti": "ਦਿੱਤੀ",
    "kholo": "ਖੋਲ੍ਹੋ", "khol": "ਖੋਲ੍ਹ", "kholi": "ਖੋਲ੍ਹੀ", "kholeya": "ਖੋਲ੍ਹਿਆ",
    "khul": "ਖੁੱਲ੍ਹ", "khulli": "ਖੁੱਲ੍ਹੀ", "khulla": "ਖੁੱਲ੍ਹਾ", "band": "ਬੰਦ",
    "rahi": "ਰਹੀ", "raha": "ਰਿਹਾ", "rahe": "ਰਹੇ", "hai": "ਹੈ", "han": "ਹਨ",
    "aa": "ਆ", "aan": "ਹਾਂ", "ki": "ਕੀ", "ke": "ਕੇ", "da": "ਦਾ", "di": "ਦੀ", "de": "ਦੇ",
    "nu": "ਨੂੰ", "te": "ਤੇ", "vich": "ਵਿੱਚ", "layi": "ਲਈ", "lai": "ਲਈ", "ho": "ਹੋ",
    "gaya": "ਗਿਆ", "gya": "ਗਿਆ", "gayi": "ਗਈ", "gai": "ਗਈ", "sun": "ਸੁਣ",
    "suno": "ਸੁਣੋ", "sunao": "ਸੁਣਾਓ", "ajj": "ਅੱਜ", "aj": "ਅੱਜ", "mausam": "ਮੌਸਮ",
    "kithe": "ਕਿੱਥੇ", "kado": "ਕਦੋਂ", "kyon": "ਕਿਉਂ", "kiven": "ਕਿਵੇਂ", "eh": "ਇਹ",
    "tuhanu": "ਤੁਹਾਨੂੰ", "tuhannu": "ਤੁਹਾਨੂੰ", "mainu": "ਮੈਨੂੰ", "sanu": "ਸਾਨੂੰ",
    "chalo": "ਚੱਲੋ", "karke": "ਕਰਕੇ", "kitta": "ਕੀਤਾ", "kita": "ਕੀਤਾ", "kiti": "ਕੀਤੀ",
    "chalu": "ਚਾਲੂ", "madad": "ਮਦਦ", "kam": "ਕੰਮ", "kamm": "ਕੰਮ", "hukam": "ਹੁਕਮ",
    "vadha": "ਵਧਾ", "ghata": "ਘਟਾ", "bhej": "ਭੇਜ", "bhejo": "ਭੇਜੋ", "bhejna": "ਭੇਜਣਾ",
    "likh": "ਲਿਖ", "likhya": "ਲਿਖਿਆ", "tayyar": "ਤਿਆਰ", "tyar": "ਤਿਆਰ",
    "milya": "ਮਿਲਿਆ", "labh": "ਲੱਭ", "labhya": "ਲੱਭਿਆ", "nahin": "ਨਹੀਂ",
    "haigi": "ਹੈਗੀ", "haiga": "ਹੈਗਾ", "pehlan": "ਪਹਿਲਾਂ", "baad": "ਬਾਅਦ",
    "sakde": "ਸਕਦੇ", "chahida": "ਚਾਹੀਦਾ", "jao": "ਜਾਓ",
}

PUNJABI_MARKERS = frozenset({
    "main", "haan", "haanji", "hanji", "tussi", "tusi", "kive", "kiddan", "vadhiya",
    "vadiya", "theek", "thik", "dasso", "changa", "laggya", "karna", "karange",
    "sakdi", "sakda", "maaf", "karin", "samajh", "aayi", "kehna", "awaaz",
    "tuhadi", "tuhada", "mannangi", "akal", "chaal", "sat", "sri",
    "kar", "ditta", "dita", "ditti", "diti", "kholo", "kholi", "kholeya", "rahi",
    "gaya", "gayi", "sunao", "ajj", "tuhanu", "mainu", "kitta", "kiti", "karke",
    "vich", "layi", "nu", "haigi", "mausam", "kithe", "kyon", "chahida", "hai",
    "ki", "da", "di", "te", "khol", "khulli", "khulla", "madad", "hukam", "tyar", "tayyar",
})

_DEVA_RE = re.compile(r"[\u0900-\u097F]")


def normalize_for_speech_output(text: str) -> str:
    """
    Ensures Punjabi speech payloads are converted from Roman Punjabi into Gurmukhi
    script before phonetic synthesis, preventing Microsoft Edge Neural voices from
    sounding foreign or using English phonetic rules.
    """
    if not text or not text.strip():
        return text
    text = fix_pronunciation(text)
    clean = text.strip()
    if clean in PUNJABI_SPEECH_MAP:
        return PUNJABI_SPEECH_MAP[clean]
    res = text
    for k, v in PUNJABI_SPEECH_MAP.items():
        if k in res:
            res = res.replace(k, v)
    if _GURMUKHI_RE.search(res) or _DEVA_RE.search(res):
        return res
    words = re.findall(r"[a-zA-Z]+", res.lower())
    if not words:
        return res
    matches = sum(1 for w in words if w in PUNJABI_MARKERS)
    if matches >= 2 or (len(words) <= 3 and matches >= 1):
        def repl(m):
            w = m.group(0)
            return ROMAN_TO_GURMUKHI_WORDS.get(w.lower(), w)
        return re.sub(r"[a-zA-Z]+", repl, res)
    return res


class EdgeTTS(TTSProvider):
    def __init__(
        self,
        voice: str | None = None,
        gender: str | None = None,
        language: str | None = None,
        rate: int | None = None,
        volume: float | None = None,
        pitch: str | None = None,
        timeout: float | None = None,
    ):
        self.gender = gender if gender is not None else settings.voice_gender
        self.language = language if language is not None else settings.voice_language
        if voice is not None:
            # An explicit constructor argument is taken exactly as given.
            self.voice = voice
        elif gender is not None:
            # An explicit gender argument was passed (e.g. gender="male" or "female")
            self.voice = _default_edge_voice(self.language, self.gender)
        else:
            raw_voice = (settings.tts_voice or "").strip()
            clean_voice = EDGE_VOICE_ALIASES.get(raw_voice.lower(), raw_voice)
            self.voice = (
                _guard_against_indian_voice(clean_voice, self.language)
                if clean_voice
                else _default_edge_voice(self.language, self.gender)
            )
        self.rate = rate if rate is not None else settings.tts_rate
        self.volume = volume if volume is not None else settings.voice_volume
        self.pitch = pitch if pitch is not None else getattr(settings, "tts_pitch", "+0Hz")
        self.timeout = (
            timeout if timeout is not None
            else getattr(settings, "tts_edge_timeout_seconds", 12.0)
        )

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        """
        Synthesizes `text` directly to `out_path` without playing it out loud.
        Returns the synthesis latency in seconds.
        """
        try:
            import edge_tts
        except Exception as exc:
            raise TextToSpeechError(
                "The 'edge-tts' package is not installed. Run: pip install edge-tts"
            ) from exc
        rate_str = edge_rate_percent(self.rate)
        volume_str = edge_volume_percent(self.volume)
        spoken = humanize_for_speech(text)
        spoken = normalize_for_speech_output(spoken)
        if _is_indian_voice(self.voice) or _GURMUKHI_RE.search(spoken):
            spoken = gurmukhi_to_deva(spoken)

        # Dynamic language selection: If text looks like Punjabi, use an en-IN voice.
        # Edge TTS has no native pa-IN Punjabi voices available. The next best alternative
        # is an Indian-English voice which pronounces Roman Hindi/Punjabi script naturally.
        # We only override if the current voice is NOT already an Indian voice.
        active_voice = self.voice
        if _is_punjabi(spoken) and "en-in" not in active_voice.lower():
            active_voice = "en-IN-NeerjaNeural" if "female" in self.gender.lower() or self.gender == "any" else "en-IN-PrabhatNeural"

        async def _synthesize(target_path: str) -> None:
            kwargs = {"rate": rate_str, "volume": volume_str}
            if self.pitch and _edge_supports_pitch(edge_tts):
                kwargs["pitch"] = self.pitch
            communicate = edge_tts.Communicate(spoken, active_voice, **kwargs)
            await communicate.save(target_path)

        async def _synthesize_with_timeout(target_path: str) -> None:
            await asyncio.wait_for(_synthesize(target_path), timeout=self.timeout)

        start_time = time.perf_counter()
        try:
            def _run_coroutine(coro):
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = None

                if loop is not None and loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                        return pool.submit(asyncio.run, coro).result()
                try:
                    return asyncio.run(coro)
                except RuntimeError as r_err:
                    if "running event loop" in str(r_err).lower():
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                            return pool.submit(asyncio.run, coro).result()
                    raise

            _run_coroutine(_synthesize_with_timeout(out_path))
        except asyncio.TimeoutError as exc:
            raise TextToSpeechError(
                f"Edge TTS timed out after {self.timeout:.0f}s "
                "(no internet access, or the speech service is unreachable)."
            ) from exc
        except TextToSpeechError:
            raise
        except Exception as exc:
            err_msg = str(exc)
            is_network = any(
                term in err_msg.lower()
                for term in (
                    "connect",
                    "unreachable",
                    "dns",
                    "getaddrinfo",
                    "network",
                    "ssl",
                    "handshake",
                    "socket",
                    "failed to connect",
                )
            ) or isinstance(exc, (ConnectionError, OSError))
            if is_network:
                raise TextToSpeechError(
                    f"Edge TTS failed (network unreachable): {exc}"
                ) from exc
            raise TextToSpeechError(
                f"Edge TTS synthesis error: {exc}"
            ) from exc

        if not Path(out_path).exists() or Path(out_path).stat().st_size == 0:
            raise TextToSpeechError(
                "Edge TTS returned no audio (the speech service may have "
                "rejected the request or the voice name is invalid)."
            )

        latency = time.perf_counter() - start_time
        return latency

    def speak(self, text: str) -> None:
        # A unique file per utterance: the old fixed filename meant two
        # overlapping speak() calls would play each other's audio, and
        # nothing ever cleaned the file up.
        handle, tmp_path = tempfile.mkstemp(prefix="cyber_ai_tts_", suffix=".mp3")
        os.close(handle)
        try:
            self.synthesize_to_file(text, tmp_path)
            _play_audio_file(tmp_path)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                logger.debug("Could not remove temporary TTS file %s", tmp_path)


# ---------------------------------------------------------------------
# ElevenLabs Neural Voice Provider
# ---------------------------------------------------------------------

ELEVENLABS_VOICE_ANVI = "dVTC43Yewy5fAIcmsISI"
ELEVENLABS_VOICE_KANIKA = "p9aflnsbBe1o0aDeQa97"
ELEVENLABS_NAMED_VOICES = {
    "anvi": ELEVENLABS_VOICE_ANVI,
    "kanika": ELEVENLABS_VOICE_KANIKA,
}


def resolve_elevenlabs_voice_id(
    voice: str | None = None,
    default_anvi: str | None = None,
    default_kanika: str | None = None,
) -> tuple[str, str]:
    """
    Resolves the active ElevenLabs voice ID and friendly display name.
    Supports switching between Anvi (default) and Kanika (alternate).
    Priority:
    1. Explicit voice argument passed to constructor / method
    2. ELEVENLABS_VOICE env/config ('anvi' or 'kanika' or custom)
    3. ELEVENLABS_VOICE_ID env/config
    4. Default: Anvi ('dVTC43Yewy5fAIcmsISI')
    """
    kanika_id = (
        default_kanika
        or getattr(settings, "elevenlabs_voice_id_kanika", "")
        or os.getenv("ELEVENLABS_VOICE_ID_KANIKA", "")
        or ELEVENLABS_VOICE_KANIKA
    ).strip()
    anvi_id = (
        default_anvi
        or getattr(settings, "elevenlabs_voice_id", "")
        or os.getenv("ELEVENLABS_VOICE_ID", "")
        or ELEVENLABS_VOICE_ANVI
    ).strip()

    candidate = (
        voice
        or getattr(settings, "elevenlabs_voice", "")
        or os.getenv("ELEVENLABS_VOICE", "")
        or getattr(settings, "elevenlabs_voice_id", "")
        or os.getenv("ELEVENLABS_VOICE_ID", "")
        or ""
    ).strip()

    cand_lower = candidate.lower()
    if not candidate or cand_lower in ("anvi", "default"):
        chosen_id = anvi_id if anvi_id.lower() != "anvi" else ELEVENLABS_VOICE_ANVI
        return (chosen_id, "Anvi")
    if cand_lower == "kanika":
        chosen_id = kanika_id if kanika_id.lower() != "kanika" else ELEVENLABS_VOICE_KANIKA
        return (chosen_id, "Kanika")
    if candidate == kanika_id:
        return (kanika_id, "Kanika")
    if candidate == anvi_id or candidate == ELEVENLABS_VOICE_ANVI:
        return (anvi_id, "Anvi")
    return (candidate, candidate)


class ElevenLabsProvider(TTSProvider):
    """
    ElevenLabs TTS provider for NYRA using official elevenlabs Python SDK.
    Supports Anvi (default) and Kanika (alternate) voices with seamless switching,
    multilingual synthesis (Punjabi, Hindi, Hinglish, English), and integration
    with PlaybackController.
    """

    def __init__(
        self,
        voice_id: str | None = None,
        api_key: str | None = None,
        model_id: str | None = None,
        client: Any | None = None,
    ):
        self.api_key = (
            api_key if api_key is not None else getattr(settings, "elevenlabs_api_key", "")
        ).strip()
        self.voice_id, self.voice_name_display = resolve_elevenlabs_voice_id(voice_id)
        self.model_id = (
            model_id
            if model_id is not None
            else getattr(settings, "elevenlabs_model_id", "eleven_multilingual_v2")
        )
        self._client = client

    def _get_client(self):
        if self._client is not None:
            return self._client
        # Key first: without a key the package would be useless anyway, and
        # "set ELEVENLABS_API_KEY" is the actionable message.
        if not self.api_key:
            raise TextToSpeechError(
                "ELEVENLABS_API_KEY is not configured. Set it in .env to use ElevenLabs TTS."
            )
        try:
            from elevenlabs.client import ElevenLabs
        except ImportError as exc:
            raise TextToSpeechError(
                "The 'elevenlabs' package is not installed. Run: pip install elevenlabs"
            ) from exc
        self._client = ElevenLabs(api_key=self.api_key)
        return self._client

    def synthesize_to_file(self, text: str, out_path: str, voice_id: str | None = None) -> float:
        """
        Synthesizes `text` directly to `out_path` via ElevenLabs convert API.
        Preserves full Punjabi/Hindi/Hinglish/English text input without forcing English.
        Returns the synthesis latency in seconds.
        """
        effective_voice_id = resolve_elevenlabs_voice_id(voice_id)[0] if voice_id else self.voice_id

        if not text or not text.strip():
            with open(out_path, "wb") as f:
                f.write(b"")
            return 0.0

        client = self._get_client()
        spoken = humanize_for_speech(text)
        if not spoken or not spoken.strip():
            spoken = text

        start_time = time.perf_counter()
        try:
            audio_generator = client.text_to_speech.convert(
                voice_id=effective_voice_id,
                text=spoken,
                model_id=self.model_id,
                output_format="mp3_44100_128",
            )
            with open(out_path, "wb") as f:
                if isinstance(audio_generator, (bytes, bytearray)):
                    f.write(audio_generator)
                else:
                    for chunk in audio_generator:
                        if chunk:
                            f.write(chunk)
        except TextToSpeechError:
            raise
        except Exception as exc:
            raise TextToSpeechError(f"ElevenLabs synthesis failed: {exc}") from exc

        latency = time.perf_counter() - start_time
        return latency

    def speak(self, text: str, voice_id: str | None = None) -> None:
        """Direct audio synthesis and playback."""
        handle, tmp_path = tempfile.mkstemp(prefix="nyra_elevenlabs_", suffix=".mp3")
        os.close(handle)
        try:
            self.synthesize_to_file(text, tmp_path, voice_id=voice_id)
            _play_audio_file(tmp_path)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                logger.debug("Could not remove temporary TTS file %s", tmp_path)


# ---------------------------------------------------------------------
# Gemini TTS (natural Punjabi voice)
# ---------------------------------------------------------------------

# Edge TTS has no Punjabi voice, so NYRA's Punjabi replies were read by an
# English voice. Gemini's TTS models speak Punjabi natively. Opt-in with
# TTS_PROVIDER=gemini; any failure (quota 429, timeout, no internet) falls
# back to the existing Edge -> local chain, so NYRA never goes silent.
GEMINI_TTS_DEFAULT_MODEL = "gemini-3.8-flash-tts"
GEMINI_TTS_DEFAULT_VOICE = "Kore"
GEMINI_TTS_TIMEOUT_SECONDS = 12.0
# Free-tier quota errors (429) last minutes, not seconds -- skip Gemini
# for a while instead of paying a failed request on every sentence.
GEMINI_TTS_RETRY_SECONDS = 300.0
GEMINI_TTS_STYLE = ""  # no longer prepended; kept so old imports don't break

# The sample the user picked (Aoede) was made from GURMUKHI text -- full
# Punjabi pronunciation. NYRA's brain replies in Roman Punjabi, so with
# GEMINI_TTS_SCRIPT=gurmukhi (default) the reply is rewritten in Gurmukhi
# by a quick Gemini text call right before speaking. This changes ONLY what
# is spoken; the dashboard/logs keep the original reply. Any failure or odd
# output -> the original text is spoken instead (never silent).
GEMINI_TTS_SCRIPTS = ("gurmukhi", "roman")
GEMINI_TTS_TRANSLIT_TIMEOUT_SECONDS = 6.0
GEMINI_TTS_TRANSLIT_CACHE_MAX = 128
GEMINI_TTS_TRANSLIT_PROMPT = (
    "Rewrite the text below for a Punjabi text-to-speech voice. "
    "Output ONLY the rewritten text in Gurmukhi script, nothing else.\n"
    "- Punjabi written in Roman letters: write the SAME words in Gurmukhi. "
    "Do not add, remove or change words.\n"
    "- Names, app and website names (YouTube, Chrome, NYRA): write how they "
    "sound, in Gurmukhi.\n"
    "- If a sentence is fully English, say it in simple, natural Majha "
    "Punjabi in Gurmukhi, keeping names and numbers exactly.\n"
    "- Write numbers as Punjabi words in Gurmukhi (25 -> ਪੱਚੀ). Keep punctuation.\n\n"
    "Text:\n"
)
_GURMUKHI_RE = re.compile(r"[\u0A00-\u0A7F]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_translit_cache: dict[str, str] = {}
_translit_cache_lock = threading.Lock()


def clear_gurmukhi_cache() -> None:
    with _translit_cache_lock:
        _translit_cache.clear()


def needs_gurmukhi(text: str) -> bool:
    """True if `text` has Latin letters and is not already Gurmukhi."""
    return bool(_LATIN_RE.search(text or "")) and not _GURMUKHI_RE.search(text or "")


def _clean_gurmukhi_output(original: str, out: str) -> str | None:
    """Accept the model output only if it really is a Gurmukhi rewrite."""
    out = (out or "").strip().strip("`").strip()
    if out.lower().startswith("text:"):
        out = out[5:].strip()
    if not out or not _GURMUKHI_RE.search(out):
        return None
    if len(out) > 3 * len(original) + 40:  # the model rambled / answered instead
        return None
    return out


def _http_client_ctx(client: Any | None, timeout: float):
    import contextlib

    import httpx

    if client is not None:
        return contextlib.nullcontext(client)
    return httpx.Client(timeout=timeout)


def rewrite_in_gurmukhi(
    text: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
    client: Any | None = None,
) -> str:
    """Roman Punjabi -> Gurmukhi (quick Gemini text call, cached). Returns
    `text` unchanged on ANY failure, so speech never depends on this step.
    Shared by GeminiTTS and the offline MmsPunjabiTTS; a reply rewritten
    for Gemini is reused from the cache if Gemini TTS then fails."""
    if not needs_gurmukhi(text):
        return text
    with _translit_cache_lock:
        hit = _translit_cache.get(text)
    if hit is not None:
        return hit
    api_key = (api_key if api_key is not None else getattr(settings, "gemini_api_key", "")).strip()
    model = (model or getattr(settings, "gemini_model", "") or "gemini-2.5-flash").strip()
    if not api_key:
        return text

    from app.ai.providers import gemini_post, gemini_thinking_config

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    gen_cfg: dict = {"temperature": 0.0}
    thinking = gemini_thinking_config(model)
    if thinking:
        gen_cfg["thinkingConfig"] = thinking
    payload = {
        "contents": [{"role": "user", "parts": [{"text": GEMINI_TTS_TRANSLIT_PROMPT + text}]}],
        "generationConfig": gen_cfg,
    }
    start = time.perf_counter()
    try:
        with _http_client_ctx(client, GEMINI_TTS_TRANSLIT_TIMEOUT_SECONDS) as http:
            resp = gemini_post(http, url, headers, payload)
        if resp.status_code != 200:
            raise TextToSpeechError(f"HTTP {resp.status_code}")
        parts = resp.json()["candidates"][0]["content"]["parts"]
        raw = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    except Exception as exc:
        reason = exc if isinstance(exc, TextToSpeechError) else type(exc).__name__
        logger.warning("Gurmukhi rewrite failed (%s); speaking the original text.", reason)
        return text
    out = _clean_gurmukhi_output(text, raw)
    if out is None:
        logger.warning("Gurmukhi rewrite gave unusable output; speaking the original text.")
        return text
    logger.info("Reply rewritten in Gurmukhi in %.2fs.", time.perf_counter() - start)
    with _translit_cache_lock:
        if len(_translit_cache) >= GEMINI_TTS_TRANSLIT_CACHE_MAX:
            _translit_cache.pop(next(iter(_translit_cache)))
        _translit_cache[text] = out
    return out


def pcm16_to_wav_bytes(pcm: bytes, rate: int = 24000) -> bytes:
    """Wrap raw 16-bit mono PCM (what Gemini TTS returns) in a WAV header."""
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


class GeminiTTS(TTSProvider):
    """
    Gemini text-to-speech (generateContent with responseModalities=AUDIO).

    Writes WAV audio to `out_path`. PlaybackController names its temp files
    *.mp3, which is harmless: soundfile detects the format from the file
    header, not the extension. The reply text is only ever sent as TTS
    input -- nothing spoken is executed.
    """

    def __init__(
        self,
        voice: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        client: Any | None = None,
        script: str | None = None,
    ):
        self.api_key = (
            api_key if api_key is not None else getattr(settings, "gemini_api_key", "")
        ).strip()
        self.voice = (
            voice or getattr(settings, "gemini_tts_voice", "") or GEMINI_TTS_DEFAULT_VOICE
        ).strip()
        self.model = (
            model or getattr(settings, "gemini_tts_model", "") or GEMINI_TTS_DEFAULT_MODEL
        ).strip()
        self.timeout = timeout if timeout is not None else GEMINI_TTS_TIMEOUT_SECONDS
        chosen = (script or getattr(settings, "gemini_tts_script", "") or "gurmukhi").strip().lower()
        self.script = chosen if chosen in GEMINI_TTS_SCRIPTS else "gurmukhi"
        self.translit_model = (
            getattr(settings, "gemini_model", "") or "gemini-2.5-flash"
        ).strip()
        self._client = client

    def _client_ctx(self, timeout: float):
        return _http_client_ctx(self._client, timeout)

    def to_gurmukhi(self, text: str) -> str:
        """Roman Punjabi -> Gurmukhi for speaking (see rewrite_in_gurmukhi)."""
        return rewrite_in_gurmukhi(
            text, api_key=self.api_key, model=self.translit_model, client=self._client
        )

    def _payload(self, text: str) -> dict:
        return {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}
                },
            },
        }

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        if not self.api_key:
            raise TextToSpeechError("GEMINI_API_KEY is not configured for Gemini TTS.")
        spoken = humanize_for_speech(text) or text
        if not spoken.strip():
            raise TextToSpeechError("Gemini TTS was given empty text.")

        if self.script == "gurmukhi":
            spoken = self.to_gurmukhi(spoken)

        import base64

        from app.ai.providers import gemini_post

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        start_time = time.perf_counter()
        try:
            with self._client_ctx(self.timeout) as client:
                resp = gemini_post(client, url, headers, self._payload(spoken))
        except Exception as exc:
            raise TextToSpeechError(f"Gemini TTS request failed: {type(exc).__name__}") from exc

        if resp.status_code != 200:
            # Status only: the body can echo request details, never the key,
            # but there is no need to log it.
            raise TextToSpeechError(f"Gemini TTS returned HTTP {resp.status_code}.")
        try:
            part = resp.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
            raw = base64.b64decode(part.get("data", ""))
        except Exception as exc:
            raise TextToSpeechError("Gemini TTS response had no audio.") from exc
        if not raw:
            raise TextToSpeechError("Gemini TTS response had no audio.")

        mime = (part.get("mimeType") or "").lower()
        if raw[:4] == b"RIFF":
            audio = raw
        else:
            match = re.search(r"rate=(\d+)", mime)
            audio = pcm16_to_wav_bytes(raw, int(match.group(1)) if match else 24000)
        with open(out_path, "wb") as f:
            f.write(audio)

        latency = time.perf_counter() - start_time
        logger.info("Gemini TTS (%s, %s) audio ready in %.2fs.", self.model, self.voice, latency)
        return latency

    def speak(self, text: str) -> None:
        handle, tmp_path = tempfile.mkstemp(prefix="nyra_gemini_tts_", suffix=".wav")
        os.close(handle)
        try:
            self.synthesize_to_file(text, tmp_path)
            _play_audio_file(tmp_path)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                logger.debug("Could not remove temporary TTS file %s", tmp_path)


# ---------------------------------------------------------------------
# Offline Punjabi voice (Meta MMS-TTS, facebook/mms-tts-pan)
# ---------------------------------------------------------------------

# Free forever, no internet, no quota: the backup when Gemini TTS hits its
# free-tier limit, so NYRA keeps speaking PUNJABI instead of dropping to
# the English Edge voice. Optional dependency (torch + transformers, see
# install_punjabi_voice.bat); if it is missing, the chain simply moves on
# to Edge. License: CC-BY-NC 4.0 -- personal, non-commercial use.
# The model only knows Gurmukhi letters (no digits, no Latin, no danda),
# so text is rewritten in Gurmukhi first and numbers become words.
MMS_PUNJABI_MODEL = "facebook/mms-tts-pan"
MMS_SENTENCE_PAUSE_SECONDS = 0.25
MMS_RETRY_SECONDS = 600.0
_MMS_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?\u0964\u0965\n])\s*")
_mms_bundle: tuple | None = None
_mms_load_lock = threading.Lock()
_mms_infer_lock = threading.Lock()


def _load_mms_bundle() -> tuple:
    """(torch, model, tokenizer), loaded once per process. Cached files are
    used first, so after the first download it works fully offline."""
    global _mms_bundle
    with _mms_load_lock:
        if _mms_bundle is not None:
            return _mms_bundle
        try:
            import torch
            from transformers import AutoTokenizer, VitsModel
        except Exception as exc:
            raise TextToSpeechError(
                "Offline Punjabi voice is not installed (run install_punjabi_voice.bat)."
            ) from exc
        start = time.perf_counter()
        try:
            try:
                tok = AutoTokenizer.from_pretrained(MMS_PUNJABI_MODEL, local_files_only=True)
                model = VitsModel.from_pretrained(MMS_PUNJABI_MODEL, local_files_only=True)
            except Exception:
                tok = AutoTokenizer.from_pretrained(MMS_PUNJABI_MODEL)
                model = VitsModel.from_pretrained(MMS_PUNJABI_MODEL)
            model.eval()
        except Exception as exc:
            raise TextToSpeechError(
                f"Could not load the offline Punjabi voice ({type(exc).__name__})."
            ) from exc
        logger.info("Offline Punjabi voice loaded in %.1fs.", time.perf_counter() - start)
        _mms_bundle = (torch, model, tok)
        return _mms_bundle


def reset_mms_bundle() -> None:
    global _mms_bundle
    with _mms_load_lock:
        _mms_bundle = None


def mms_sentences(text: str) -> list[str]:
    """NFD-normalise (ਸ਼ -> ਸ + ਼, as in the model's vocab) and split into
    sentences, so each gets its own natural ending and a short pause."""
    import unicodedata

    text = unicodedata.normalize("NFD", text or "")
    return [
        part.strip() for part in _MMS_SENTENCE_SPLIT_RE.split(text)
        if _GURMUKHI_RE.search(part or "")
    ]


class MmsPunjabiTTS(TTSProvider):
    """Offline Gurmukhi Punjabi speech. Writes 16-bit mono WAV."""

    def __init__(
        self,
        api_key: str | None = None,
        client: Any | None = None,
        loader: Any | None = None,
    ):
        self.api_key = api_key
        self._client = client
        self._loader = loader or _load_mms_bundle

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        start_time = time.perf_counter()
        spoken = humanize_for_speech(text) or text or ""
        if needs_gurmukhi(spoken):
            spoken = rewrite_in_gurmukhi(spoken, api_key=self.api_key, client=self._client)
        sentences = mms_sentences(spoken)
        if not sentences:
            raise TextToSpeechError(
                "Offline Punjabi voice needs Gurmukhi text (the Gurmukhi rewrite was unavailable)."
            )
        torch, model, tok = self._loader()

        import numpy as np

        rate = int(getattr(getattr(model, "config", None), "sampling_rate", 16000) or 16000)
        pause = np.zeros(int(rate * MMS_SENTENCE_PAUSE_SECONDS), dtype=np.float32)
        pieces: list = []
        try:
            with _mms_infer_lock:
                torch.manual_seed(0)  # same voice colour every time
                for sentence in sentences:
                    inputs = tok(sentence, return_tensors="pt")
                    if inputs["input_ids"].shape[-1] == 0:
                        continue
                    with torch.no_grad():
                        wav = model(**inputs).waveform
                    if pieces:
                        pieces.append(pause)
                    pieces.append(np.asarray(wav[0].cpu().numpy(), dtype=np.float32))
        except TextToSpeechError:
            raise
        except Exception as exc:
            raise TextToSpeechError(f"Offline Punjabi voice failed ({type(exc).__name__}).") from exc
        if not pieces:
            raise TextToSpeechError("Offline Punjabi voice produced no audio.")

        audio = np.clip(np.concatenate(pieces), -1.0, 1.0)
        pcm = (audio * 32767.0).astype("<i2").tobytes()
        with open(out_path, "wb") as f:
            f.write(pcm16_to_wav_bytes(pcm, rate))
        latency = time.perf_counter() - start_time
        logger.info("Offline Punjabi voice ready in %.2fs (%d sentence(s)).", latency, len(sentences))
        return latency

    def speak(self, text: str) -> None:
        handle, tmp_path = tempfile.mkstemp(prefix="nyra_mms_tts_", suffix=".wav")
        os.close(handle)
        try:
            self.synthesize_to_file(text, tmp_path)
            _play_audio_file(tmp_path)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                logger.debug("Could not remove temporary TTS file %s", tmp_path)


class FailureCooldown:
    """
    Remembers "the primary provider just failed, don't bother for a
    while". Without this, being offline costs a full TTS_EDGE_TIMEOUT_
    SECONDS stall on *every* sentence CYBER AI says; with it, the timeout
    is paid once and every utterance after that goes straight to the
    offline voice until the cooldown lapses.

    Thread-safe: the wake-word service and the dashboard's voice test can
    both drive the pipeline.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._until = 0.0

    def active(self) -> bool:
        with self._lock:
            return time.monotonic() < self._until

    def remaining(self) -> float:
        with self._lock:
            return max(0.0, self._until - time.monotonic())

    def start(self, seconds: float) -> None:
        with self._lock:
            self._until = time.monotonic() + max(0.0, seconds)

    def clear(self) -> None:
        with self._lock:
            self._until = 0.0


# The process-wide cooldown, shared across utterances. get_tts_provider()
# builds a fresh FallbackTTS per call, so the state has to live out here
# to survive from one sentence to the next.
_edge_cooldown = FailureCooldown()


def reset_edge_cooldown() -> None:
    """Forget any active edge-tts cooldown (used by the tests, and safe
    to call at any time -- the next utterance simply retries edge)."""
    _edge_cooldown.clear()


def is_fallback_active() -> bool:
    """Returns True if the process-wide Edge TTS fallback cooldown is currently active."""
    return _edge_cooldown.active()


def get_fallback_cooldown_remaining() -> float:
    """Returns remaining seconds on the process-wide Edge TTS fallback cooldown."""
    return _edge_cooldown.remaining()


_elevenlabs_cooldown = FailureCooldown()


def reset_elevenlabs_cooldown() -> None:
    """Forget any active ElevenLabs cooldown."""
    _elevenlabs_cooldown.clear()


def is_elevenlabs_fallback_active() -> bool:
    """Returns True if the process-wide ElevenLabs fallback cooldown is currently active."""
    return _elevenlabs_cooldown.active()


def get_elevenlabs_cooldown_remaining() -> float:
    """Returns remaining seconds on the process-wide ElevenLabs fallback cooldown."""
    return _elevenlabs_cooldown.remaining()


_gemini_tts_cooldown = FailureCooldown()


def reset_gemini_tts_cooldown() -> None:
    """Forget any active Gemini TTS cooldown."""
    _gemini_tts_cooldown.clear()


def is_gemini_tts_fallback_active() -> bool:
    """True while Gemini TTS is being skipped after a recent failure."""
    return _gemini_tts_cooldown.active()


_mms_cooldown = FailureCooldown()


def reset_mms_cooldown() -> None:
    """Forget any active offline-Punjabi-voice cooldown."""
    _mms_cooldown.clear()


def _punjabi_backup_chain() -> TTSProvider:
    """Offline Punjabi voice -> Edge -> local pyttsx3."""
    edge_fallback = FallbackTTS(EdgeTTS(), LocalPyttsx3TTS(), cooldown=_edge_cooldown)
    return FallbackTTS(
        MmsPunjabiTTS(), edge_fallback, cooldown=_mms_cooldown, cooldown_seconds=MMS_RETRY_SECONDS
    )


class FallbackTTS(TTSProvider):
    """
    Tries `primary` first; if it raises TextToSpeechError (e.g. edge-tts
    with no internet access), logs a warning and speaks the same text
    with `fallback` instead, so a temporarily-unreachable edge provider
    never leaves CYBER AI silent. If `fallback` also fails, that second
    error is what's raised (so the user still sees a clear message).

    A failure also opens a cooldown (see FailureCooldown): while it is
    active, `primary` is skipped entirely and `fallback` speaks straight
    away. The first success closes it again.

    `cooldown` defaults to a fresh per-instance one so a directly
    constructed FallbackTTS is self-contained; get_tts_provider() passes
    the shared process-wide `_edge_cooldown` instead, which is what makes
    the cooldown persist across utterances in the real app.
    """

    def __init__(
        self,
        primary: TTSProvider,
        fallback: TTSProvider,
        cooldown: FailureCooldown | None = None,
        cooldown_seconds: float | None = None,
    ):
        self.primary = primary
        self.fallback = fallback
        self.cooldown = cooldown if cooldown is not None else FailureCooldown()
        self._cooldown_seconds = cooldown_seconds

    @property
    def cooldown_seconds(self) -> float:
        if self._cooldown_seconds is not None:
            return self._cooldown_seconds
        return getattr(settings, "tts_edge_retry_seconds", 60.0)

    def speak(self, text: str) -> None:
        if self.cooldown.active():
            logger.info(
                "Skipping the neural TTS provider for %.0fs more after a recent "
                "failure; speaking with the local voice.",
                self.cooldown.remaining(),
            )
            self.fallback.speak(text)
            return

        try:
            self.primary.speak(text)
        except TextToSpeechError as exc:
            self.cooldown.start(self.cooldown_seconds)
            logger.warning(
                "Primary TTS provider failed (%s); falling back to local pyttsx3 "
                "and skipping it for the next %.0fs.",
                exc, self.cooldown_seconds,
            )
            self.fallback.speak(text)
        else:
            self.cooldown.clear()

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        if self.cooldown.active():
            logger.info(
                "Skipping the neural TTS provider for %.0fs more after a recent "
                "failure; synthesizing with the local voice.",
                self.cooldown.remaining(),
            )
            return self.fallback.synthesize_to_file(text, out_path)

        try:
            latency = self.primary.synthesize_to_file(text, out_path)
        except TextToSpeechError as exc:
            self.cooldown.start(self.cooldown_seconds)
            logger.warning(
                "Primary TTS provider failed (%s); falling back to local pyttsx3 "
                "and skipping it for the next %.0fs.",
                exc, self.cooldown_seconds,
            )
            return self.fallback.synthesize_to_file(text, out_path)
        else:
            self.cooldown.clear()
            return latency

    def is_fallback_active(self) -> bool:
        """Returns True if the fallback cooldown is currently active."""
        return self.cooldown.active()

    def cooldown_remaining(self) -> float:
        """Returns remaining cooldown time in seconds."""
        return self.cooldown.remaining()


@dataclass
class SynthesisResult:
    ok: bool
    audio_path: str = ""
    latency: float = 0.0
    error: str = ""


class VoiceEngine:
    """
    Phase 3 Voice Engine abstraction wrapping the active TTSProvider.
    Provides chunk synthesis, latency measurement, and fallback handling.
    """

    def __init__(self, provider: TTSProvider | None = None) -> None:
        self.provider = provider or get_tts_provider()

    def synthesize(self, text: str, out_path: str | None = None) -> SynthesisResult:
        """
        Synthesizes text into an audio file without immediate playback.
        Measures synthesis latency.
        """
        target_path = out_path
        created_temp = False
        if not target_path:
            suffix = ".mp3"
            handle, target_path = tempfile.mkstemp(prefix="nyra_tts_chunk_", suffix=suffix)
            os.close(handle)
            created_temp = True

        try:
            if hasattr(self.provider, "synthesize_to_file"):
                latency = self.provider.synthesize_to_file(text, target_path)
            else:
                start = time.perf_counter()
                self.provider.speak(text)
                latency = time.perf_counter() - start
            return SynthesisResult(ok=True, audio_path=target_path, latency=latency)
        except Exception as exc:
            if created_temp and os.path.exists(target_path):
                try:
                    os.unlink(target_path)
                except OSError:
                    pass
            return SynthesisResult(ok=False, error=str(exc))

    def speak(self, text: str) -> None:
        """Direct, non-chunked speech playback for backward compatibility."""
        self.provider.speak(text)


def get_voice_engine() -> VoiceEngine:
    return VoiceEngine()


def get_tts_provider() -> TTSProvider:
    provider = (settings.tts_provider or "elevenlabs").lower()
    if provider == "local":
        return LocalPyttsx3TTS()
    if provider == "edge":
        return FallbackTTS(EdgeTTS(), LocalPyttsx3TTS(), cooldown=_edge_cooldown)
    if provider == "mms":
        return _punjabi_backup_chain()
    if provider == "gemini":
        return FallbackTTS(
            GeminiTTS(),
            _punjabi_backup_chain(),
            cooldown=_gemini_tts_cooldown,
            cooldown_seconds=GEMINI_TTS_RETRY_SECONDS,
        )
    if provider == "elevenlabs":
        edge_fallback = FallbackTTS(EdgeTTS(), LocalPyttsx3TTS(), cooldown=_edge_cooldown)
        return FallbackTTS(
            ElevenLabsProvider(),
            edge_fallback,
            cooldown=_elevenlabs_cooldown,
            cooldown_seconds=getattr(settings, "tts_elevenlabs_retry_seconds", 60.0),
        )
    raise TextToSpeechError(
        f"Unknown TTS_PROVIDER '{provider}'. Supported: 'elevenlabs', 'gemini', 'mms', 'edge', 'local'."
    )


# (cache_key, value, monotonic_expiry) for resolve_selected_voice_summary().
_VOICE_SUMMARY_TTL_SECONDS = 5.0
_voice_summary_cache: tuple[tuple, dict, float] | None = None
_voice_summary_lock = threading.Lock()


def reset_voice_summary_cache() -> None:
    """Drop the cached voice summary so the next call re-resolves it."""
    global _voice_summary_cache
    with _voice_summary_lock:
        _voice_summary_cache = None


def resolve_selected_voice_summary() -> dict:
    """
    Best-effort, side-effect-free summary of the TTS voice CYBER AI will
    actually use right now, for the dashboard ("actual selected voice",
    not just the raw config). Never raises -- if resolution itself fails
    (e.g. no local voices installed at all), the error is reported as
    the "voice" value rather than propagated, since this is purely
    informational.

    Cached for _VOICE_SUMMARY_TTL_SECONDS, because the dashboard polls
    /api/status continuously and resolving the "local" provider means
    initialising a COM speech engine each time.
    """
    global _voice_summary_cache
    cache_key = (
        getattr(settings, "tts_provider", ""),
        getattr(settings, "tts_voice", ""),
        getattr(settings, "voice_language", ""),
        getattr(settings, "voice_gender", ""),
        getattr(settings, "elevenlabs_voice", ""),
        getattr(settings, "elevenlabs_voice_id", ""),
        getattr(settings, "gemini_tts_voice", ""),
        getattr(settings, "gemini_tts_model", ""),
        getattr(settings, "gemini_tts_script", ""),
    )
    with _voice_summary_lock:
        cached = _voice_summary_cache
    if cached is not None and cached[0] == cache_key and time.monotonic() < cached[2]:
        res = dict(cached[1])
    else:
        summary = _resolve_selected_voice_summary_uncached()
        with _voice_summary_lock:
            _voice_summary_cache = (cache_key, summary, time.monotonic() + _VOICE_SUMMARY_TTL_SECONDS)
        res = dict(summary)

    res["fallback_active"] = (
        is_fallback_active() or is_elevenlabs_fallback_active() or is_gemini_tts_fallback_active()
    )
    res["fallback_cooldown_remaining"] = round(
        max(get_fallback_cooldown_remaining(), get_elevenlabs_cooldown_remaining()), 1
    )
    return res


def _resolve_selected_voice_summary_uncached() -> dict:
    provider = (settings.tts_provider or "elevenlabs").lower()
    if provider == "elevenlabs":
        elevenlabs_provider = ElevenLabsProvider()
        return {
            "provider": "elevenlabs",
            "voice": elevenlabs_provider.voice_name_display,
            "voice_id": elevenlabs_provider.voice_id,
            "language": settings.voice_language or "any",
            "gender": settings.voice_gender or "female",
            "fallback_provider": "edge (EdgeTTS)",
            "fallback_active": is_fallback_active() or is_elevenlabs_fallback_active(),
            "fallback_cooldown_remaining": round(
                max(get_fallback_cooldown_remaining(), get_elevenlabs_cooldown_remaining()), 1
            ),
        }
    if provider == "mms":
        return {
            "provider": "mms",
            "voice": MMS_PUNJABI_MODEL,
            "language": "pa (Punjabi, offline)",
            "gender": "model default",
            "fallback_provider": "edge (EdgeTTS)",
            "fallback_active": _mms_cooldown.active(),
            "fallback_cooldown_remaining": round(_mms_cooldown.remaining(), 1),
        }
    if provider == "gemini":
        return {
            "provider": "gemini",
            "voice": getattr(settings, "gemini_tts_voice", "") or GEMINI_TTS_DEFAULT_VOICE,
            "model": getattr(settings, "gemini_tts_model", "") or GEMINI_TTS_DEFAULT_MODEL,
            "script": getattr(settings, "gemini_tts_script", "") or "gurmukhi",
            "language": "pa (Punjabi)",
            "gender": settings.voice_gender or "female",
            "fallback_provider": "offline Punjabi (MMS) -> edge (EdgeTTS)",
            "fallback_active": is_gemini_tts_fallback_active(),
            "fallback_cooldown_remaining": round(_gemini_tts_cooldown.remaining(), 1),
        }
    if provider == "edge":
        voice = (
            _guard_against_indian_voice(settings.tts_voice, settings.voice_language)
            if settings.tts_voice
            else _default_edge_voice(settings.voice_language, settings.voice_gender)
        )
        return {
            "provider": "edge",
            "voice": voice,
            "language": settings.voice_language or "any",
            "gender": settings.voice_gender or "any",
            "fallback_provider": "local (pyttsx3)",
            "fallback_active": is_fallback_active(),
            "fallback_cooldown_remaining": round(get_fallback_cooldown_remaining(), 1),
        }
    if provider == "local":
        try:
            voices = list_local_voices()
            chosen = None
            if settings.tts_voice:
                chosen = next(
                    (
                        v for v in voices
                        if settings.tts_voice.lower() in v["name"].lower()
                        or settings.tts_voice == v["id"]
                    ),
                    None,
                )
            if chosen is None:
                chosen = _select_local_voice(voices, settings.voice_gender, settings.voice_language)
            voice_name = chosen["name"] if chosen else "(auto-detect at speak time)"
        except TextToSpeechError as exc:
            voice_name = f"(could not detect: {exc})"
        return {
            "provider": "local",
            "voice": voice_name,
            "language": settings.voice_language or "any",
            "gender": settings.voice_gender or "any",
            "fallback_provider": None,
            "fallback_active": False,
            "fallback_cooldown_remaining": 0.0,
        }
    return {
        "provider": provider,
        "voice": "unknown",
        "language": settings.voice_language or "any",
        "gender": settings.voice_gender or "any",
        "fallback_provider": None,
        "fallback_active": False,
        "fallback_cooldown_remaining": 0.0,
    }
