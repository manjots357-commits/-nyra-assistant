"""
Wake-word detection for CYBER AI (Phase 3).

CYBER AI must not continuously send everything it hears to speech-to-text
as if it were a command. It stays in STANDBY, using a lightweight local
wake-word check, and only switches into the full Phase 2 record ->
transcribe -> respond -> speak pipeline once it hears "Hey Cyber" or
"Hello Cyber" (app/voice/wake_service.py owns that hand-off).

Two pluggable engines, selected via WAKE_WORD_ENGINE in .env:

- "whisper" (default): reuses the same local, offline faster-whisper STT
  already built for Phase 2. While in STANDBY, records short chunks
  (WAKE_WORD_CHUNK_SECONDS, default 3s) one at a time, transcribes each,
  and checks the transcript against the configured wake phrases
  (WAKE_PHRASE, default "hey cyber,hello cyber"). Fully offline, no
  extra API key, no custom model file to obtain — works the moment
  Phase 2 works.

- "porcupine": Picovoice Porcupine, a purpose-built wake-word engine
  (near-zero CPU, purpose-trained, more reliable than STT-based spotting
  in noisy rooms). Needs a free WAKE_WORD_ACCESS_KEY from
  picovoice.ai and a *custom* keyword file trained for "Hey Cyber"
  (Porcupine's built-in keyword list doesn't include it — train one at
  console.picovoice.ai, a few minutes, free, then point
  WAKE_WORD_KEYWORD_PATH at the downloaded .ppn file). Scaffolded here
  and selectable, but not the default since it needs that one manual
  asset the "whisper" engine doesn't.

Both engines expose the same `listen_once() -> bool` contract so
app/voice/wake_service.py doesn't need to know which one is active.
Heavy/optional dependencies (`pyttsx3`-adjacent packages, `pvporcupine`)
are imported lazily inside methods, never at module load time, so the
dashboard still boots even when a wake-word dependency isn't installed.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.voice.errors import MicrophoneUnavailableError, VoiceError, WakeWordError
from app.voice.microphone import SAMPLE_RATE, WakeAudioBuffer, record_audio, resolve_device_index

logger = get_logger("voice.wakeword")

# Canonical single wake phrase strictly accepted by NYRA:
PRIMARY_WAKE_WORDS = ["nyra wake up"]

# Phonetic variants of the name "Nyra" allowed ONLY when paired strictly with "wake up"
NAME_VARIANTS = [
    "nyra",
    "naira",
    "laira",
    "ryder",
    "myra",
    "ira",
    "kyra",
    "nayra",
    "niyra",
    "layra",
    "maira",
    "unaira",
    "rider",
    "ida",
    "ada",
    "aida",
    # Tiny-Whisper spellings of a Punjabi-accented "Naira" (live run 2026-11-30).
    "nira",
    "neera",
    "naera",
    "nairah",
    "nyrah",
    "nayara",
]

# Strict wake phrases: name paired strictly with "wake up" / "wakeup"
VARIANT_PHRASES = [f"{v} wake up" for v in NAME_VARIANTS] + [f"{v} wakeup" for v in NAME_VARIANTS]

# Explicitly removed / disabled wake phrases that must never trigger wake-word detection:
REMOVED_WAKE_PHRASES = {
    "hey manjot singh",
    "hey manjot",
    "manjot singh",
    "hey manjot singh kive ho",
    "kive ho",
    "verify my voice",
    "verify my",
    "verify voice",
    "nyra",
    "hey nyra",
    "cyber",
    "hey cyber",
}

# Greeting text, user names, or standalone phrases that must never trigger wake detection on their own
DISALLOWED_WAKE_PHRASES = {
    "hey manjot singh",
    "hey manjot",
    "manjot singh",
    "hey manjot singh kive ho",
    "kive ho",
    "verify my voice",
    "verify my",
    "verify voice",
    "check my voice",
}

# Standalone phrases that are explicitly blocked from waking NYRA on their own
STANDALONE_NON_WAKE_WORDS = {
    "nyra",
    "hey nyra",
    "cyber",
    "hey cyber",
    "verify my voice",
    "verify my",
    "verify voice",
    "check my voice",
    "verify",
    "laira",
    "naira",
    "ryder",
    "myra",
    "kyra",
    "ira",
    "ida",
    "ada",
    "aida",
}


def _parse_phrases(raw: str) -> list[str]:
    """Parse comma-separated wake phrases from config.
    Ensures 'nyra wake up' is the default active wake phrase.
    """
    raw_list = [p.strip() for p in (raw or "").split(",") if p.strip()]
    cleaned = [p for p in raw_list if _normalize(p) not in REMOVED_WAKE_PHRASES]
    return cleaned if cleaned else list(PRIMARY_WAKE_WORDS)


# Punctuation is replaced with a space (not deleted) so "hey,cyber" and
# "hey, cyber" both normalize to "hey cyber" instead of the former
# accidentally merging into "heycyber". Repeated/irregular whitespace
# (Whisper sometimes emits double spaces or a leading space) is then
# collapsed to a single space.
_PUNCT_RE = re.compile(r"[^a-zA-Z0-9\s\u0900-\u0963\u0966-\u097F\u0A00-\u0A7F]")
_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    text = _PUNCT_RE.sub(" ", (text or "").lower())
    return _WS_RE.sub(" ", text).strip()


def _squash(text: str) -> str:
    """Remove all whitespace too -- used as a second, more permissive
    matching pass so word-boundary variations Whisper sometimes produces
    ("wake up" vs "wakeup") still match without hard-coding every case."""
    return text.replace(" ", "")


# Allow transcripts up to 10 words for variant matching
VARIANT_MAX_WORDS = 10

# Direct wake phrases without 'wake up' are completely disabled
DIRECT_WAKE_PHRASES: list[str] = []


def is_verify_intent_text(text: str) -> bool:
    """True if text indicates a voice verification attempt (including Whisper phonetic mishearings)."""
    if not text:
        return False
    norm = _normalize(text)
    if "verify my" in norm or "verify voice" in norm or "check my voice" in norm or "verify the voice" in norm:
        return True
    if "verify" in norm and any(w in norm for w in ("voice", "boy", "noise", "my", "me", "breakup", "wake", "up", "awaaz", "avaz")):
        return True
    if any(w in norm for w in ("wake up and verify", "breakup and verify", "verify my voice", "verify voice")):
        return True
    if any(w in norm for w in ("ਵੈਰੀਫਾਈ", "ਵੇਰੀਫਾਈ", "ਪਹਿਚਾਣ", "ਚੈ੷ਕ ਕਰੋ", "ਚੈਕ ਕਰੋ")):
        return True
    return False


def _variant_detected(normalized_transcript: str, variant_phrases: list[str]) -> bool:
    if not normalized_transcript or not variant_phrases:
        return False
    for variant in variant_phrases:
        v = _normalize(variant)
        if v and v in normalized_transcript:
            return True
        if v and _squash(v) in _squash(normalized_transcript):
            return True
    return False


def phrase_detected(
    transcript: str, phrases: list[str], variant_phrases: "list[str] | None" = None,
) -> bool:
    """
    True if `transcript` contains the strict wake phrase 'nyra wake up' (or phonetic
    transcriptions of Nyra paired strictly with 'wake up').
    Standalone 'nyra', 'hey nyra', or 'verify my voice' alone must NEVER match.
    """
    norm = _canonical_wake_action(_normalize(transcript))
    if not norm:
        return False

    # Disallowed user names, greetings, or standalone phrases must NEVER wake NYRA on their own
    if norm in DISALLOWED_WAKE_PHRASES or norm.startswith("hey manjot singh kive ho"):
        return False

    if any(a in norm for a in _LOCAL_WAKE_UP_ACTIONS) and is_wake_up_phrase(norm):
        return True

    squashed_norm = _squash(norm)
    for phrase in phrases:
        p = _normalize(phrase)
        if not p or p in DISALLOWED_WAKE_PHRASES:
            continue
        if p in norm or _squash(p) in squashed_norm:
            return True

    # Standalone non-wake words must never match variant fallbacks
    if norm in STANDALONE_NON_WAKE_WORDS:
        return False

    # Direct alias + voice verification matching (e.g. "Ida, verify my voice", "NYRA, verify my voice")
    if is_verify_intent_text(norm):
        words = set(norm.split())
        if any(v in words or f"{v} " in norm or f" {v}" in norm for v in NAME_VARIANTS):
            return True

    requires_wake_up = any("wake up" in _normalize(p) or "wakeup" in _normalize(p) for p in phrases)
    if requires_wake_up and ("wake up" not in norm and "wakeup" not in norm):
        return False

    check_variants = variant_phrases if variant_phrases is not None else VARIANT_PHRASES
    for variant in check_variants:
        v = _normalize(variant)
        if not v or v in DISALLOWED_WAKE_PHRASES or v in STANDALONE_NON_WAKE_WORDS:
            continue
        if v in norm or _squash(v) in squashed_norm:
            return True

    return False



def strip_direct_address(transcript: str) -> str:
    """
    Strips leading direct address like 'NYRA,', 'Hey NYRA,', 'Cyber,'
    leaving the core command intact (never strips 'Cyber' from 'Cyber Singh').
    """
    if not transcript:
        return ""
    stripped = re.sub(
        r"^(?:hey\s+)?(?:nyra|naira|laira|kyra|myra|ryder|cyber(?!\s+singh\b)|ida|ada|aida)\b[,:\s]*",
        "",
        transcript.strip(),
        flags=re.IGNORECASE,
    ).strip()
    return stripped if stripped else transcript.strip()


UNLOCKED_NOISE_HALLUCINATIONS: frozenset[str] = frozenset({
    "",
    "you",
    "the",
    "a",
    "an",
    "thank you",
    "thank you very much",
    "thank you so much",
    "thanks",
    "thanks for watching",
    "thank you for watching",
    "watching",
    "subtitles",
    "subtitles by",
    "i don t know",
    "i dont know",
    "i don't know",
    "bye",
    "okay",
    "ok",
    "um",
    "uh",
    "hmm",
    "huh",
    "ah",
    "oh",
    "eh",
    "er",
    "yeah",
    "music",
    "silence",
    "noise",
    "amara org",
    "mbc",
    "please",
    ".",
    "...",
})


def is_unlocked_utterance(transcript: str) -> bool:
    """
    Returns True for any real, non-noise spoken utterance when NYRA is boot-unlocked,
    rejecting empty strings, single-character fragments, and known Whisper silence
    hallucinations (e.g. 'thank you', 'i don't know', 'you', 'subtitles by', etc.).
    """
    if not transcript or not transcript.strip():
        return False
    norm = _normalize(transcript)
    if not norm or len(norm) < 2:
        return False
    if norm in UNLOCKED_NOISE_HALLUCINATIONS:
        return False
    if norm.startswith(("subtitles by", "thanks for watching", "thank you for watching")):
        return False

    stripped = _normalize(strip_direct_address(transcript))
    if not stripped or stripped in UNLOCKED_NOISE_HALLUCINATIONS:
        return False
    if stripped in {"nyra", "cyber", "hey nyra", "hey cyber"}:
        return False

    words = stripped.split()
    if all(w.isdigit() for w in words):
        return False

    return True


def is_direct_command(transcript: str) -> bool:
    """
    Checks if a transcript directly matches a registered command from COMMAND_REGISTRY
    or is an explicit lock/sleep command, with or without direct address to NYRA.
    Ignores blank text, noise, or unmapped utterances.
    """
    if not transcript or not transcript.strip():
        return False
    norm = _normalize(transcript)
    if not norm:
        return False
    # Reject common short Whisper hallucinations / background filler
    if norm in UNLOCKED_NOISE_HALLUCINATIONS or norm in {
        "yes", "no", "hello", "hi", "hey", "good morning", "good evening",
    }:
        return False

    try:
        from app.voice.speaker_verify import is_lock_phrase
        if is_lock_phrase(transcript):
            return True
    except Exception:
        pass

    try:
        from app.ai.orchestrator import find_command
        cmd, _ = find_command(transcript)
        if cmd is not None:
            return True
        # Also test after stripping leading address (e.g. 'NYRA, Facebook open karo')
        stripped = strip_direct_address(transcript)
        if stripped and stripped != transcript:
            if is_lock_phrase(stripped):
                return True
            cmd, _ = find_command(stripped)
            if cmd is not None:
                return True
    except Exception as exc:
        logger.debug("is_direct_command check failed: %s", exc)

    return False


# "Chup kar ja" -- the user telling NYRA to go quiet. Matched on the
# normalized transcript (direct address like "NYRA," stripped first).
SILENCE_PHRASES: tuple[str, ...] = (
    "chup kar", "chup karja", "chupkar", "chup ho", "chupp", "chup chap",
    "chup ker", "chup krja", "chup kr", "bas kar", "bas karo", "bus kar",
    "shant ho", "shaant ho", "be quiet", "shut up", "stop talking",
    "keep quiet", "quiet please", "ਚੁੱਪ", "ਚੁਪ", "ਬਸ ਕਰ", "चुप", "बस कर",
    "ਸਟਾਪ", "ਸਟੌਪ", "ਰੁਕ ਜਾ", "स्टॉप", "स्टाप", "nyra stop", "naira stop", "stop nyra",
)
SILENCE_EXACT: frozenset[str] = frozenset({"stop", "nyra stop", "stop nyra", "quiet", "chup", "bas"})

_quiet_mode = False


_NYRA_COMMAND_NAMES = frozenset((
    *NAME_VARIANTS, "ਨਾਇਰਾ", "ਨਾਈਰਾ", "ਨੈਰਾ", "ਨਇਰਾ", "ਨਾਯਰਾ", "ਨੀਰਾ", "नायरा", "नाइरा", "नैरा",
))
_LOCAL_WAKE_UP_ACTIONS = ("ਵੇਕ ਅੱਪ", "ਵੇਕ ਅਪ", "ਵੇਕਅੱਪ", "ਵੇਕਅਪ", "वेक अप", "वेकअप")
_WAKE_UP_ACTIONS = frozenset(("wake up", "wakeup", *_LOCAL_WAKE_UP_ACTIONS))
# Polite tails people add after the wake phrase ("Naira wake up ji").
_WAKE_UP_FILLERS = (
    " ho jao", " ho ja", " please", " ji", " now", " ਹੋ ਜਾਓ", " ਹੋ ਜਾ", " ਜੀ", " हो जाओ", " जी",
)
_WAKE_UP_PREFIXES = ("hey ", "hi ", "hello ", "ok ", "okay ", "ਹੈਲੋ ", "ਹੇ ")
# A bare "wake up" -- only accepted as the wake ack inside an already-open session.
_BARE_WAKE_UP = frozenset((*_WAKE_UP_ACTIONS, "wake up ji", "ਵੇਕ ਅਪ ਜੀ"))
_STANDBY_ACTIONS = frozenset({
    "turn off", "switch off", "ਟਰਨ ਆਫ", "ਟਰਨ ਔਫ", "ਸਵਿੱਚ ਆਫ", "ਸਵਿੱਚ ਔਫ", "टर्न ऑफ", "स्विच ऑफ",
    # Sleep / standby phrases that end a hands-free continuous session.
    "standby", "stand by", "go to standby", "standby mode", "standby ho ja", "standby ho jao",
    "sleep", "go to sleep", "sleep mode", "so jao", "so ja", "so jaa", "sau jao", "soja", "sojao",
    "listening band karo", "listening band kar do", "listening band kar",
    "ਸੌਂ ਜਾਓ", "ਸੋ ਜਾਓ", "ਸੌਂ ਜਾ", "ਸੋ ਜਾ", "ਸਲੀਪ", "ਸਟੈਂਡਬਾਈ", "ਸਟੈਂਡ ਬਾਈ",
    "सो जाओ", "सो जा", "स्लीप", "स्टैंडबाय", "स्टैंड बाय",
})
# Unaddressed phrases that are unambiguous enough to end the session
# without saying "NYRA" first.
_STANDBY_UNADDRESSED = frozenset({
    "standby", "stand by", "go to standby", "standby mode", "go to sleep", "sleep mode",
})
_STANDBY_UNADDRESSED_PARTS = (
    "listening band", "listening stop", "sunna band", "sunan band", "ਲਿਸਨਿੰਗ ਬੰਦ", "सुनना बंद",
)


# STT soundalikes of "wake up" heard after the name ("nyra breakup").
_WAKE_UP_SOUNDALIKES = (
    "breakup", "break up", "weak up", "wake op", "wakey up", "wake-up",
    "week up", "weekup", "vake up", "vakeup", "wake app", "wakeapp",
)


def _canonical_wake_action(norm: str) -> str:
    """Rewrite '<name> breakup' style mishearings to '<name> wake up'."""
    if not norm or not any(s in norm for s in _WAKE_UP_SOUNDALIKES):
        return norm
    names = "|".join(sorted((re.escape(n) for n in _NYRA_COMMAND_NAMES), key=len, reverse=True))
    sounds = "|".join(re.escape(s) for s in _WAKE_UP_SOUNDALIKES)
    return re.sub(rf"\b({names}) (?:{sounds})\b", r"\1 wake up", norm)


def is_wake_up_phrase(transcript: str) -> bool:
    """An addressed wake phrase without a second command in the same turn."""
    norm = _canonical_wake_action(_normalize(transcript))
    for prefix in _WAKE_UP_PREFIXES:
        if norm.startswith(prefix):
            norm = norm[len(prefix):]
            break
    for filler in _WAKE_UP_FILLERS:
        if norm.endswith(filler):
            norm = norm[: -len(filler)]
            break
    name, _, action = norm.partition(" ")
    return name in _NYRA_COMMAND_NAMES and action in _WAKE_UP_ACTIONS


def is_bare_wake_up(transcript: str) -> bool:
    """'wake up' with the name dropped by STT (live run: Gemini heard only
    'wake up'). Only meaningful inside an open session."""
    return _canonical_wake_action(_normalize(transcript)) in _BARE_WAKE_UP or _normalize(transcript) in (
        "week up", "weak up", "breakup", "break up")


def is_addressed_stop(transcript: str) -> bool:
    """True for "NYRA stop" / "stop NYRA". While NYRA is speaking this only
    interrupts her (barge-in); while she is idle-listening it ends the session."""
    norm = _normalize(transcript).removeprefix("hey ")
    first, _, rest = norm.partition(" ")
    if first in _NYRA_COMMAND_NAMES and rest == "stop":
        return True
    head, _, last = norm.rpartition(" ")
    return head == "stop" and last in _NYRA_COMMAND_NAMES


def is_standby_command(transcript: str) -> bool:
    """Require the assistant's name so appliance commands cannot end the
    session -- except a few explicit sleep phrases ("listening band karo")."""
    norm = _normalize(transcript)
    name, _, action = norm.removeprefix("hey ").partition(" ")
    if name in _NYRA_COMMAND_NAMES and action in _STANDBY_ACTIONS:
        return True
    if norm in _STANDBY_UNADDRESSED:
        return True
    return any(part in norm for part in _STANDBY_UNADDRESSED_PARTS)


# Runtime switch for hands-free continuous conversation (UI toggle).
# Starts from settings.nyra_continuous_mode (NYRA_CONTINUOUS_MODE, ON by default).
_continuous_mode: bool | None = None


def is_continuous_mode() -> bool:
    if _continuous_mode is None:
        return bool(getattr(settings, "nyra_continuous_mode", True))
    return _continuous_mode


def set_continuous_mode(value: bool) -> None:
    global _continuous_mode
    if _continuous_mode != bool(value):
        logger.info("NYRA continuous mode %s.", "ON" if value else "OFF")
    _continuous_mode = bool(value)


def is_silence_command(transcript: str) -> bool:
    """True when the user is telling NYRA to stop talking / go quiet."""
    if not transcript or not transcript.strip():
        return False
    norm = _normalize(transcript)
    stripped = _normalize(strip_direct_address(transcript))
    if norm in SILENCE_EXACT or stripped in SILENCE_EXACT:
        return True
    raw = transcript.lower()
    return any(p in norm or p in raw for p in SILENCE_PHRASES)


def set_quiet_mode(value: bool) -> None:
    """Quiet mode: NYRA ignores everything except the wake word."""
    global _quiet_mode
    if _quiet_mode != value:
        logger.info("NYRA quiet mode %s.", "ON" if value else "OFF")
    _quiet_mode = value


def is_quiet_mode() -> bool:
    return _quiet_mode


def enter_quiet_mode() -> None:
    """Stop any current speech and go quiet until the wake word."""
    set_quiet_mode(True)
    try:
        from app.core.playback_controller import get_playback_controller
        get_playback_controller().interrupt()
    except Exception as exc:
        logger.debug("Could not interrupt playback for quiet mode: %s", exc)

    from app.voice.state import VoiceState, voice_state
    voice_state.set_state(VoiceState.STANDBY)


def unlocked_accepts(transcript: str) -> bool:
    """
    Boot-unlocked, no wake word: accept only real commands. Free talk
    (any utterance) is opt-in via NYRA_UNLOCKED_FREE_TALK, because
    otherwise background audio (YouTube/TV) makes NYRA talk on its own.
    """
    if is_direct_command(transcript):
        return True
    return bool(getattr(settings, "nyra_unlocked_free_talk", False)) and is_unlocked_utterance(transcript)


class WakeWordProvider(ABC):
    @abstractmethod
    def listen_once(self) -> bool:
        """
        Listen for roughly one detection window and return True if heard, False otherwise.
        Should raise a VoiceError subclass (never a bare Exception) on a hard failure
        like a missing microphone, so the caller can distinguish "didn't hear
        it this time" from "can't listen at all".
        """


class WhisperWakeWordProvider(WakeWordProvider):
    """
    Records fixed-length chunks (WAKE_WORD_CHUNK_SECONDS, default 3s) but
    transcribes an *overlapping* window rather than each chunk in
    isolation: every call after the first concatenates the previous
    chunk with the new one before sending it to Whisper. Without this, a
    phrase spoken across a chunk boundary (e.g. "cyber wake" at the end
    of chunk N, "up" at the start of chunk N+1) is split between two
    independently-transcribed chunks and never appears whole in either
    one -- the exact failure mode reported on real hardware. With a 2x
    overlapping window, any phrase shorter than one chunk is guaranteed
    to fall entirely inside at least one transcribed window:

        chunk:   [--1--][--2--][--3--][--4--]
        window:  [--1--]
                 [--1--][--2--]
                        [--2--][--3--]
                               [--3--][--4--]

    The previous chunk is dropped (not carried forward) as soon as it has
    either (a) contributed to a detection -- so the same audio can't
    trigger a second hand-off -- or (b) been followed by silence, since a
    silence gap breaks any legitimate phrase continuity across it.
    """

    def __init__(
        self,
        record_fn=record_audio,
        stt_provider=None,
        phrases: list[str] | None = None,
        variant_phrases: list[str] | None = None,
        chunk_seconds: float | None = None,
        device_index: int | None = None,
        continuous: bool = False,
    ):
        self.record_fn = record_fn
        # May be None; resolved and cached lazily via _get_stt() so the
        # (large, slow-to-load) Whisper model is constructed at most once
        # per provider instance, not once per 3-second chunk. get_stt_provider()
        # itself also reuses a class-level model cache, so this is mostly
        # about avoiding repeated provider construction, not the model load.
        self.stt_provider = stt_provider
        self.phrases = phrases if phrases is not None else _parse_phrases(settings.wake_phrase)
        # Real, evidence-based phonetic variants (VARIANT_PHRASES) --
        # matched with the stricter whole-word/short-transcript guard in
        # _variant_detected(). Defaults on for real production use
        # (get_wake_word_provider()) without needing any .env change;
        # pass variant_phrases=[] to disable for a specific test.
        self.variant_phrases = variant_phrases if variant_phrases is not None else VARIANT_PHRASES
        self.chunk_seconds = chunk_seconds or settings.wake_word_chunk_seconds
        self.device_index = device_index
        self._capture = WakeAudioBuffer(device_index) if continuous else None
        self._previous_chunk = None  # last chunk's raw audio, or None
        self.last_transcript: str = ""
        # Audio window that triggered the last detection (None otherwise),
        # so a one-breath command can be re-heard by the command STT.
        self.last_audio = None

    def close_capture(self) -> None:
        if self._capture is not None:
            self._capture.close()
        self._previous_chunk = None

    def _get_stt(self):
        if self.stt_provider is None:
            # Resolved lazily to avoid circular import (stt imports config
            # throughout app/voice/*).
            from app.voice.stt import get_wake_stt_provider

            self.stt_provider = get_wake_stt_provider()
        return self.stt_provider

    def listen_once(self) -> bool:
        try:
            from app.core.playback_controller import get_playback_controller
            ctrl = get_playback_controller()
            if ctrl.is_playing() or ctrl.is_speaking():
                logger.debug("Skipping mic capture while NYRA TTS playback is active.")
                self.close_capture()
                return False
        except Exception:
            pass

        from app.voice.speaker_verify import is_boot_unlocked
        boot_unlocked = False
        try:
            boot_unlocked = is_boot_unlocked()
        except Exception:
            pass

        if boot_unlocked and (self._capture is None or not is_quiet_mode()):
            self.close_capture()
            try:
                try:
                    chunk = self.record_fn(
                        12.0,
                        self.device_index,
                        dynamic=True,
                        silence_timeout_ms=1200,
                        initial_timeout_s=1.5,
                        silence_rms_threshold=0.012,
                        speech_rms_threshold=0.015,
                    )
                except (TypeError, ValueError):
                    try:
                        chunk = self.record_fn(
                            12.0,
                            self.device_index,
                            dynamic=True,
                            silence_timeout_ms=1200,
                            initial_timeout_s=1.5,
                        )
                    except (TypeError, ValueError):
                        chunk = self.record_fn(self.chunk_seconds, self.device_index, on_progress=None)
            except MicrophoneUnavailableError:
                raise
            except VoiceError:
                self._previous_chunk = None
                self.last_transcript = ""
                return False

            stt = self._get_stt()
            try:
                transcript = stt.transcribe(chunk)
            except VoiceError as exc:
                logger.debug("Boot-unlocked fast STT failed: %s", exc)
                self.last_transcript = ""
                return False

            normalized = _normalize(transcript)
            logger.info("Unlocked mic transcript=%r normalized=%r", transcript, normalized)

            if is_silence_command(transcript):
                logger.info("Silence command heard %r -- NYRA going quiet.", transcript)
                enter_quiet_mode()
                self._previous_chunk = None
                self.last_transcript = ""
                self.last_audio = None
                return False

            detected = phrase_detected(transcript, self.phrases, self.variant_phrases)
            if detected:
                set_quiet_mode(False)
            elif is_quiet_mode():
                logger.debug("Quiet mode: ignoring non-wake utterance %r", transcript)
            elif unlocked_accepts(transcript):
                detected = True
                logger.info("Boot-unlocked: utterance accepted %r", transcript)

            if detected:
                logger.info("Direct command / wake detected (fast VAD pass) -- handing off to pipeline.")
                self._previous_chunk = None
                self.last_transcript = transcript
                self.last_audio = chunk
                return True

            self._previous_chunk = None
            self.last_transcript = ""
            self.last_audio = None
            return False

        window_seconds = min(self.chunk_seconds, 2.0) if self._capture is not None else self.chunk_seconds
        try:
            if self._capture is not None:
                chunk = self._capture.read(window_seconds)
            else:
                chunk = self.record_fn(window_seconds, self.device_index, on_progress=None)
        except MicrophoneUnavailableError:
            raise
        except VoiceError:
            # e.g. NoSpeechDetectedError for a silent chunk -- normal
            # while idly waiting for the wake word, not a failure. A
            # silence gap also breaks any legitimate phrase continuity,
            # so don't stitch whatever comes next onto stale audio.
            self._previous_chunk = None
            self.last_transcript = ""
            return False

        if self._capture is not None and getattr(self._capture, "dropped_backlog", False):
            # The buffer skipped stale audio: this chunk already carries its
            # own overlap and is not contiguous with the previous one.
            self._previous_chunk = None
        previous = self._previous_chunk
        if previous is not None:
            try:
                import numpy as np

                overlap = previous[-int(SAMPLE_RATE * 1.6):] if self._capture is not None else previous
                window = np.concatenate([overlap, chunk])
                window_desc = f"~{len(window) / SAMPLE_RATE:.1f}s overlapping window" if self._capture is not None else "overlapping window"
            except Exception:
                # Defensive fallback (e.g. non-array-like audio) -- still
                # check the new chunk on its own rather than crashing.
                window = chunk
                window_desc = f"{window_seconds:.1f}s chunk (previous chunk not concatenable)"
        else:
            window = chunk
            window_desc = f"{window_seconds:.1f}s chunk (no previous chunk buffered yet)"

        logger.debug("Wake-word: transcribing %s", window_desc)

        stt = self._get_stt()
        try:
            transcript = stt.transcribe(window)
        except VoiceError as exc:
            logger.debug("Wake-word window transcription failed (non-fatal): %s", exc)
            self._previous_chunk = chunk
            self.last_transcript = ""
            return False

        normalized = _normalize(transcript)
        detected = phrase_detected(transcript, self.phrases, self.variant_phrases)
        logger.debug("Wake-word recognition: nonempty=%s matched=%s", bool(normalized), detected)
        if normalized and not detected:
            # INFO so a missed wake phrase is visible in the live log.
            logger.info("Wake-word: heard %r (no wake phrase).", transcript)

        if not detected:
            try:
                from app.voice.speaker_verify import is_boot_unlocked
                if is_boot_unlocked() and not is_quiet_mode() and is_direct_command(transcript):
                    detected = True
                    logger.info("Boot-unlocked: direct command matched %r", transcript)
                elif is_verify_intent_text(transcript) or "verify" in normalized:
                    detected = True
                    logger.info("Voice verify intent detected in wake window %r", transcript)
            except Exception as exc:
                logger.debug("Boot-unlocked / verify command check failed: %s", exc)

        if detected:
            logger.info("Wake word / direct command detected -- handing off once to the command pipeline.")
            # Drop the buffer: this audio has now triggered a hand-off
            # and must not be reused to trigger a second one, and the
            # next listen_once() (after the command cycle returns to
            # STANDBY) should start counting overlap fresh.
            self.close_capture()
            self.last_transcript = transcript
            self.last_audio = window
            return True

        self._previous_chunk = chunk
        self.last_transcript = ""
        self.last_audio = None
        return False


class PorcupineWakeWordProvider(WakeWordProvider):
    """
    Picovoice Porcupine wake-word engine. Requires the optional
    `pvporcupine` package, a free access key, and a custom keyword file
    trained for "Hey Cyber" (Porcupine ships no built-in keyword that
    matches this phrase). All three are validated lazily, on first use,
    with a specific error message for whichever is missing -- never a
    bare traceback, and never something that blocks the dashboard from
    starting just because this engine isn't set up yet.
    """

    def __init__(
        self,
        access_key: str | None = None,
        keyword_path: str | None = None,
        device_index: int | None = None,
    ):
        self.access_key = access_key or settings.wake_word_access_key
        self.keyword_path = keyword_path or settings.wake_word_keyword_path
        self.device_index = device_index
        self._porcupine = None

    def _ensure_engine(self):
        if self._porcupine is not None:
            return
        if not self.access_key:
            raise WakeWordError(
                "WAKE_WORD_ENGINE=porcupine requires WAKE_WORD_ACCESS_KEY "
                "(a free access key from https://console.picovoice.ai/) in .env."
            )
        if not self.keyword_path:
            raise WakeWordError(
                "WAKE_WORD_ENGINE=porcupine requires WAKE_WORD_KEYWORD_PATH -- a "
                "custom 'Hey Cyber' keyword file trained at "
                "https://console.picovoice.ai/ (Porcupine's built-in keyword "
                "list doesn't include this phrase). Or set WAKE_WORD_ENGINE=whisper "
                "to use the offline STT-based engine instead, which needs neither."
            )
        try:
            import pvporcupine
        except Exception as exc:
            raise WakeWordError(
                "The 'pvporcupine' package is not installed. Run: pip install pvporcupine"
            ) from exc
        try:
            self._porcupine = pvporcupine.create(
                access_key=self.access_key, keyword_paths=[self.keyword_path]
            )
        except Exception as exc:
            raise WakeWordError(f"Could not initialize Porcupine: {exc}") from exc

    def listen_once(self) -> bool:
        self._ensure_engine()
        try:
            import numpy as np
            import sounddevice as sd
        except Exception as exc:
            raise MicrophoneUnavailableError(
                "The 'sounddevice'/'numpy' packages are required for Porcupine "
                f"wake-word capture: {exc}"
            ) from exc

        frame_length = self._porcupine.frame_length
        sample_rate = self._porcupine.sample_rate
        try:
            frame = sd.rec(
                frame_length,
                samplerate=sample_rate,
                channels=1,
                dtype="int16",
                device=self.device_index,
            )
            sd.wait()
        except Exception as exc:
            raise MicrophoneUnavailableError(
                f"Could not record audio for wake-word detection: {exc}"
            ) from exc

        pcm = np.asarray(frame, dtype=np.int16).reshape(-1)
        try:
            result = self._porcupine.process(pcm)
        except Exception as exc:
            raise WakeWordError(f"Porcupine processing failed: {exc}") from exc

        detected = result >= 0
        return detected


def get_wake_word_provider() -> WakeWordProvider:
    engine = (settings.wake_word_engine or "whisper").lower()
    if engine == "whisper":
        # Same mic as the Talk button, so standby wake-up and hands-free turns
        # don't silently fall back to the Windows default input device.
        return WhisperWakeWordProvider(device_index=resolve_device_index(interactive=False), continuous=True)
    if engine == "porcupine":
        return PorcupineWakeWordProvider()
    raise WakeWordError(
        f"Unknown WAKE_WORD_ENGINE '{engine}'. Supported: 'whisper', 'porcupine'."
    )
