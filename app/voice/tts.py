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

    data, samplerate = soundfile.read(path, dtype="float32", always_2d=True)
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
    "en-us": "en-US-JennyNeural",
    "en-gb": "en-GB-SoniaNeural",
    "en-au": "en-AU-NatashaNeural",
}
DEFAULT_EDGE_FEMALE_VOICE = "en-US-JennyNeural"
DEFAULT_EDGE_MALE_VOICE = "en-US-GuyNeural"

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
    if requested_language.startswith("en-in"):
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
            # e.g. "en-US-JennyNeural" (default), "en-IN-NeerjaNeural", ...
            # A TTS_VOICE from .env still goes through the en-IN guard, so
            # a stale/mistyped value cannot quietly override VOICE_LANGUAGE.
            self.voice = (
                _guard_against_indian_voice(settings.tts_voice, self.language)
                if settings.tts_voice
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

        # Dynamic language selection: If text looks like Punjabi, use an en-IN voice.
        # Edge TTS has no native pa-IN Punjabi voices available. The next best alternative
        # is an Indian-English voice which pronounces Roman Hindi/Punjabi script naturally.
        # We only override if the current voice is NOT already an Indian voice.
        active_voice = self.voice
        if _is_punjabi(spoken) and "en-in" not in active_voice.lower() and "hi-in" not in active_voice.lower():
            active_voice = "hi-IN-SwaraNeural" if "female" in self.gender.lower() or self.gender == "any" else "hi-IN-MadhurNeural"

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
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None

            if loop is not None and loop.is_running():
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(asyncio.run, _synthesize_with_timeout(out_path)).result()
            else:
                asyncio.run(_synthesize_with_timeout(out_path))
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
        try:
            from elevenlabs.client import ElevenLabs
        except ImportError as exc:
            raise TextToSpeechError(
                "The 'elevenlabs' package is not installed. Run: pip install elevenlabs"
            ) from exc

        if not self.api_key:
            raise TextToSpeechError(
                "ELEVENLABS_API_KEY is not configured. Set it in .env to use ElevenLabs TTS."
            )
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
    if provider == "elevenlabs":
        edge_fallback = FallbackTTS(EdgeTTS(), LocalPyttsx3TTS(), cooldown=_edge_cooldown)
        return FallbackTTS(
            ElevenLabsProvider(),
            edge_fallback,
            cooldown=_elevenlabs_cooldown,
            cooldown_seconds=getattr(settings, "tts_elevenlabs_retry_seconds", 60.0),
        )
    raise TextToSpeechError(
        f"Unknown TTS_PROVIDER '{provider}'. Supported: 'elevenlabs', 'edge', 'local'."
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

    res["fallback_active"] = is_fallback_active() or is_elevenlabs_fallback_active()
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
