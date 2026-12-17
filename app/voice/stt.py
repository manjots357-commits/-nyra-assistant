"""
Speech-to-text providers for CYBER AI.

Default provider is fully local (`faster-whisper`, a CTranslate2
reimplementation of OpenAI Whisper): no audio ever leaves the machine,
no API key required, and it runs acceptably fast on CPU with an
int8-quantized "small" model — a practical balance of latency vs.
accuracy for short voice commands, including Hinglish (English/Hindi
code-switched speech), which multilingual Whisper handles reasonably
well out of the box.

Providers are pluggable via STT_PROVIDER in .env so a cloud engine can
be added later (e.g. STT_PROVIDER=cloud) without touching call sites.
"""
from __future__ import annotations

import logging
import re
import time
import threading
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.voice.errors import SpeechToTextError

if TYPE_CHECKING:
    import numpy as np

logger = get_logger("voice.stt")

# Root-cause fix for Whisper hallucinating short stock phrases ("Thank
# you.", "Thanks for watching.", ...) on near-silent/noise audio: these
# are a well-documented artifact of Whisper's YouTube-caption training
# data, and faster-whisper already computes real per-segment confidence
# signals for exactly this -- no_speech_prob, avg_logprob and
# compression_ratio (see faster_whisper.transcribe.Segment) -- but
# LocalWhisperSTT.transcribe() used to just join every segment's text
# unconditionally, discarding those signals. The thresholds below match
# faster-whisper's OWN internal defaults (the same values it already
# uses to decide whether to retry a segment at a different decoding
# temperature) rather than inventing new arbitrary cutoffs, so this
# never rejects a segment faster-whisper itself would have been
# confident about -- it only rejects segments faster-whisper's own
# decoder was already unsure of, closing the gap where those still got
# returned as text anyway. This is a general audio-quality filter, not
# a hardcoded phrase blocklist -- it says nothing about what words were
# said, only how confident the decoder was that speech was there at all.
NO_SPEECH_PROB_MAX = 0.6
AVG_LOGPROB_MIN = -1.0
COMPRESSION_RATIO_MAX = 2.4


class STTProvider(ABC):
    @abstractmethod
    def transcribe(self, audio: "np.ndarray") -> str:
        """Return the transcribed text (may be empty string)."""


# Vocabulary hint for command/conversation transcription (not the wake loop).
COMMAND_STT_PROMPT = (
    "Cyber, Chrome, VS Code, YouTube, Gmail, WhatsApp, volume, brightness, "
    "screenshot, daily briefing, email draft, Punjabi, Punglish, C drive, D drive, "
    "E drive, Desktop, Downloads, Documents, folder kholo, install, uninstall, delete"
)

# Common STT mishearings normalized immediately after transcription so downstream
# routing (Gemini agent, os_router, regex commands) always sees the real app name.
_STT_TRANSCRIPT_FIXES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b(?:versus|v\.?\s*s\.?|we\s+s|vi\s+es)\s+code\b|\bvscode\b", re.IGNORECASE),
        "VS Code",
    ),
)


def normalize_stt_transcript(text: str) -> str:
    """Normalize common STT mishearings (e.g. 'versus code' / 'vs code' -> 'VS Code')."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    for pattern, replacement in _STT_TRANSCRIPT_FIXES:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


class LocalWhisperSTT(STTProvider):
    """faster-whisper, loaded once and reused across calls."""

    # Class-level cache keyed by model size. Each size is a separate
    # (large, slow-to-load) model, so one shared slot would make the
    # wake-word path and the command path fight over a single entry --
    # whichever loaded first would silently serve the other at the
    # wrong size. Keyed, they coexist and each still loads only once.
    _models: dict = {}
    # Serialises first-time loads so the startup warm-up thread and the
    # wake loop can't both load the same (large) model at once.
    _load_lock = threading.Lock()

    # Default language when STT_LANGUAGE isn't set in .env. Previously
    # this fell back to None (per-utterance auto-detect), which was
    # ROOT-CAUSE-CONFIRMED to (a) make faster-whisper's language-ID step
    # misdetect quiet/ambiguous post-wake audio as an unrelated language
    # (reproduced directly against the real model: several synthetic
    # "quiet room, no real speech" clips auto-detected as non-English
    # and decoded into confident-looking garbage -- this is exactly the
    # documented Whisper failure mode behind hallucinations like
    # "ライダー" on audio with no corresponding speech), and (b) crash
    # inside faster-whisper's own language-detection code with
    # `ValueError: max() iterable argument is empty` whenever its VAD
    # found literally no speech at all in the clip (reproduced directly
    # too). Pinning "en" skips language auto-detection entirely, which
    # eliminates both failure modes outright rather than filtering their
    # output after the fact -- verified: the exact same quiet/noise
    # clips that triggered the crash or a wrong-language hallucination
    # under auto-detect return zero segments (clean) at language="en").
    # Still overridable via STT_LANGUAGE in .env or the constructor
    # argument for a user who genuinely wants a different fixed
    # language; auto-detect is no longer reachable as a *default*.
    DEFAULT_LANGUAGE = "en"

    def __init__(self, model_size: str | None = None, language: str | None = None, *, wake: bool = False):
        self._wake = wake
        self.model_size = model_size or settings.stt_model_size
        self.language = (
            language if language is not None
            else (settings.stt_language or self.DEFAULT_LANGUAGE)
        )

    def _get_model(self):
        cached = LocalWhisperSTT._models.get(self.model_size)
        if cached is not None:
            return cached
        with LocalWhisperSTT._load_lock:
            return self._load_model_locked()

    def _load_model_locked(self):
        cached = LocalWhisperSTT._models.get(self.model_size)
        if cached is not None:
            return cached
        try:
            from faster_whisper import WhisperModel
        except Exception as exc:
            raise SpeechToTextError(
                "The 'faster-whisper' package is not installed. Run: "
                "pip install faster-whisper"
            ) from exc

        try:
            logger.info("Loading faster-whisper model '%s' (first call only)...", self.model_size)
            LocalWhisperSTT._models[self.model_size] = WhisperModel(
                self.model_size, device="cpu", compute_type="int8"
            )
        except Exception as exc:
            raise SpeechToTextError(
                f"Failed to load speech-to-text model '{self.model_size}': {exc}"
            ) from exc
        return LocalWhisperSTT._models[self.model_size]

    def transcribe(self, audio: "np.ndarray", initial_prompt: str | None = None) -> str:
        model = self._get_model()
        # None -> wake-word bias; "" (command/conversation capture) -> the
        # command vocabulary, so app and product names survive Whisper.
        prompt = initial_prompt if initial_prompt is not None else "Cyber."
        whisper_prompt = prompt if prompt else COMMAND_STT_PROMPT
        wake_options = {"without_timestamps": True, "hotwords": "Cyber wake up, Saiber wake up"} if self._wake else {}
        if self._wake and initial_prompt is None:
            # Avoid priming the decoder to output the unrelated phrase "Cyber."
            whisper_prompt = None
        # Diagnostic-only audio stats (item 9: never the transcript text
        # or any secret) -- duration/sample count are safe, numeric
        # facts about the clip, useful for telling "no real speech
        # reached Whisper at all" apart from "Whisper mis-decoded real
        # speech" when reading logs after the fact.
        try:
            sample_count = int(getattr(audio, "size", 0) or 0)
        except Exception:
            sample_count = 0
        duration_s = sample_count / 16000.0 if sample_count else 0.0
        try:
            rms = float((audio.astype("float64") ** 2).mean() ** 0.5) if sample_count else 0.0
        except Exception:
            rms = 0.0
        logger.debug(
            "STT input: samples=%d duration=%.2fs rms=%.4f language=%r",
            sample_count, duration_s, rms, self.language,
        )

        try:
            segments, info = model.transcribe(
                audio,
                language=self.language,
                task="transcribe",
                vad_filter=True,
                beam_size=1,
                # One greedy pass. Without this, a segment failing the
                # log-prob/compression thresholds is re-decoded at 5 more
                # temperatures (often a hallucination loop) -- 11-23s on a
                # 3-5s clip in the live log. Segments are filtered below.
                temperature=0.0,
                initial_prompt=whisper_prompt,
                condition_on_previous_text=False,
                no_speech_threshold=NO_SPEECH_PROB_MAX,
                log_prob_threshold=AVG_LOGPROB_MIN,
                compression_ratio_threshold=COMPRESSION_RATIO_MAX,
                **wake_options,
            )
            logger.debug(
                "STT detected_language=%r language_probability=%r (requested language=%r)",
                getattr(info, "language", None), getattr(info, "language_probability", None), self.language,
            )
            kept: list[str] = []
            fallback_kept: list[str] = []
            dropped = 0
            for seg in segments:
                # Defensive getattr: real faster-whisper Segment objects
                # always carry these fields, but simplified test doubles
                # (and any future STT-adjacent fake) may not -- treat
                # "no confidence data available" as "keep it" rather than
                # raising, so this never becomes a new failure mode.
                seg_text = (getattr(seg, "text", "") or "").strip()
                no_speech_prob = getattr(seg, "no_speech_prob", None)
                avg_logprob = getattr(seg, "avg_logprob", None)
                compression_ratio = getattr(seg, "compression_ratio", None)
                if (
                    seg_text
                    and (no_speech_prob is None or no_speech_prob <= 0.85)
                    and (avg_logprob is None or avg_logprob >= -1.65)
                    and (compression_ratio is None or compression_ratio <= COMPRESSION_RATIO_MAX)
                ):
                    fallback_kept.append(seg_text)
                if no_speech_prob is not None and no_speech_prob > NO_SPEECH_PROB_MAX:
                    logger.debug(
                        "Dropping low-confidence segment (no_speech_prob=%.2f > %.2f): %r",
                        no_speech_prob, NO_SPEECH_PROB_MAX, seg.text,
                    )
                    dropped += 1
                    continue
                if avg_logprob is not None and avg_logprob < AVG_LOGPROB_MIN:
                    logger.debug(
                        "Dropping low-confidence segment (avg_logprob=%.2f < %.2f): %r",
                        avg_logprob, AVG_LOGPROB_MIN, seg.text,
                    )
                    dropped += 1
                    continue
                if compression_ratio is not None and compression_ratio > COMPRESSION_RATIO_MAX:
                    logger.debug(
                        "Dropping repetitive/hallucinated segment (compression_ratio=%.2f > %.2f): %r",
                        compression_ratio, COMPRESSION_RATIO_MAX, seg.text,
                    )
                    dropped += 1
                    continue
                kept.append(seg_text)
            if not kept and fallback_kept and rms >= 0.015:
                try:
                    from app.voice.speaker_verify import is_boot_unlocked
                    if is_boot_unlocked():
                        kept = fallback_kept
                        logger.info(
                            "Boot-unlocked STT recovered Punjabi/Hinglish segment (rms=%.4f): %r",
                            rms, " ".join(kept),
                        )
                except Exception:
                    pass
            text = normalize_stt_transcript(" ".join(kept).strip())
            # Suppress repetitive hallucination loops (e.g. "very, very, very, very...")
            if re.search(r"\b(\w+)(?:[,\s]+)\1(?:[,\s]+)\1(?:[,\s]+)\1\b", text, re.IGNORECASE):
                logger.info("Dropping hallucinated repetitive transcript: %r", text)
                return ""
            # Command turns log at INFO so a dropped/empty voice turn is
            # visible in logs; the always-on wake loop stays at DEBUG.
            logger.log(
                logging.DEBUG if self._wake else logging.INFO,
                "Whisper STT (%s) result: kept_segments=%d dropped_segments=%d rms=%.4f final_transcript=%r",
                self.model_size, len(kept), dropped, rms, text,
            )
            return text
        except Exception as exc:
            raise SpeechToTextError(f"Transcription failed: {exc}") from exc


# --- Gemini speech-to-text (STT_PROVIDER=gemini) ---------------------------
# Root cause this fixes (confirmed from logs/cyber-ai.log, 2026-09-23):
# local Whisper "base" with STT_LANGUAGE=pa returned '' for almost every
# real Punjabi command (mic audio was fine: rms 0.013-0.12), because
# Whisper's Punjabi is too weak and the confidence filter above then drops
# the low-confidence segments. Gemini understands spoken Punjabi well, so
# the COMMAND audio (one short clip per turn, never the always-on wake
# loop) is sent to Gemini and transcribed into Roman Punjabi -- the same
# script Cyber's command patterns ("chrome khol", "camera vekh") and typed
# chat already use. If Gemini fails for any reason, the local Whisper
# provider is used instead so Cyber never goes deaf.
GEMINI_STT_EMPTY_MARKER = "<EMPTY>"
GEMINI_STT_MIN_RMS = 0.002
GEMINI_STT_TIMEOUT_SECONDS = 8.0  # live replies take 2.5-4.9s, sometimes more; 4.5s cut off good replies

# After a Gemini STT failure (quota 429, 5xx, network), skip the cloud for
# this long and transcribe locally straight away, instead of paying the
# failed round trip again on every utterance (the main cause of slow replies).
# Kept short so one slow reply does not leave Punjabi to weak local Whisper
# for minutes: the next turn after this retries Gemini (self-healing).
GEMINI_STT_COOLDOWN_SECONDS = 20.0
_gemini_stt_skip_until = 0.0
GEMINI_STT_PROMPT = (
    "Transcribe this audio strictly and ONLY as spoken. The speaker is talking to their "
    "voice assistant named Cyber to control a Windows 11 laptop. They speak mostly Majha "
    "Punjabi, mixed with Hindi and English tech words.\n"
    "Rules:\n"
    "- Write ONLY in Roman script (Latin letters), the way Punjabi is typed "
    "on WhatsApp, e.g. 'cyber ki haal aa', 'chrome khol de', 'D drive kholo', "
    "'downloads folder kholo', 'youtube te gaana laa'. Never use Gurmukhi or Devanagari.\n"
    "- Transcribe ONLY words actually spoken in the audio. NEVER prepend, invent, or guess "
    "extra words or wake words that were not spoken.\n"
    "- Write the assistant's name as Cyber only when the speaker actually says it.\n"
    "- Keep English words, app names, website names, file/folder names and numbers in English.\n"
    "- Single drive letters stay as ONE capital letter followed by 'drive': 'C drive', "
    "'D drive', 'E drive' (never 'see drive', 'the drive', 'di drive', 'ee drive').\n"
    "- Windows folders: Desktop, Downloads, Documents, Pictures, Music, Videos, "
    "Program Files, Recycle Bin, Control Panel, Task Manager, Settings, File Explorer.\n"
    "- Apps: Chrome, VS Code (never 'versus code'), Notepad, Calculator, Word, Excel, "
    "PowerPoint, Spotify, WhatsApp, Telegram, VLC, Zoom, Discord, OBS, Edge, Terminal, winget.\n"
    "- Action words: kholo, khol de, band karo, chala, search, play, delete, rename, "
    "copy, move, install, uninstall, volume, brightness, screenshot, lock, shutdown, restart.\n"
    "- Other words often said: YouTube, Gmail, Google, briefing, email, draft, haan, nahi, yes, no.\n"
    "- Do NOT translate. Do NOT answer the question. Do NOT add anything.\n"
    f"- If there is no clear human speech, output exactly {GEMINI_STT_EMPTY_MARKER}"
)


def _audio_to_wav_bytes(audio, samplerate: int = 16000) -> bytes:
    """float32 [-1, 1] mono numpy audio -> 16-bit PCM WAV bytes (in memory)."""
    import io
    import wave

    import numpy as np

    pcm = np.clip(np.asarray(audio, dtype="float32").reshape(-1), -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(samplerate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class GeminiSTT(STTProvider):
    """Gemini cloud speech-to-text with automatic local-Whisper fallback."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        fallback: "STTProvider | None" = None,
    ):
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key or "").strip()
        self.model = (
            model
            or (getattr(settings, "gemini_stt_model", "") or "").strip()
            or settings.gemini_model
            or "gemini-3.5-flash-lite"
        )
        self.timeout = timeout if timeout is not None else min(
            float(getattr(settings, "ai_timeout_seconds", GEMINI_STT_TIMEOUT_SECONDS) or GEMINI_STT_TIMEOUT_SECONDS),
            GEMINI_STT_TIMEOUT_SECONDS,
        )
        self._fallback = fallback

    def _get_fallback(self) -> STTProvider:
        if self._fallback is None:
            self._fallback = LocalWhisperSTT()
        return self._fallback

    def _fallback_transcribe(self, audio, initial_prompt, reason: str) -> str:
        logger.warning("Gemini STT unavailable (%s); using local Whisper instead.", reason)
        global _gemini_stt_skip_until
        if reason.startswith(("HTTP", "network")):
            _gemini_stt_skip_until = __import__("time").monotonic() + GEMINI_STT_COOLDOWN_SECONDS
        fb = self._get_fallback()
        try:
            return fb.transcribe(audio, initial_prompt=initial_prompt)
        except TypeError:
            return fb.transcribe(audio)

    def transcribe(self, audio, initial_prompt: str | None = None) -> str:
        import base64
        import time as _time

        if isinstance(audio, (bytes, bytearray)):
            if not audio:
                return ""
            wav_bytes = bytes(audio)
        else:
            try:
                import numpy as np

                arr = np.asarray(audio, dtype="float32").reshape(-1)
            except Exception as exc:
                raise SpeechToTextError(f"Unsupported audio for Gemini STT: {exc}") from exc
            if arr.size == 0:
                return ""
            rms = float(np.sqrt(np.mean(arr.astype("float64") ** 2)))
            if rms < GEMINI_STT_MIN_RMS:
                # Near-silence: never send it (saves a round trip and stops
                # the model inventing words out of room noise).
                logger.debug("Gemini STT skipped near-silent clip (rms=%.4f).", rms)
                return ""
            wav_bytes = _audio_to_wav_bytes(arr)

        if not self.api_key:
            return self._fallback_transcribe(audio, initial_prompt, "GEMINI_API_KEY not set")
        if _time.monotonic() < _gemini_stt_skip_until:
            return self._fallback_transcribe(audio, initial_prompt, "cooldown after recent failure")

        import httpx

        from app.ai.providers import gemini_post, gemini_thinking_config

        gen_cfg: dict = {"temperature": 0.0, "maxOutputTokens": 512}
        thinking = gemini_thinking_config(self.model)
        if thinking:
            gen_cfg["thinkingConfig"] = thinking
        payload = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": GEMINI_STT_PROMPT},
                    {"inline_data": {
                        "mime_type": "audio/wav",
                        "data": base64.b64encode(wav_bytes).decode("ascii"),
                    }},
                ],
            }],
            "generationConfig": gen_cfg,
        }
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"

        start = _time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = gemini_post(client, url, headers, payload)
        except Exception as exc:
            return self._fallback_transcribe(audio, initial_prompt, f"network error: {type(exc).__name__}")
        latency = _time.perf_counter() - start

        if resp.status_code != 200:
            return self._fallback_transcribe(audio, initial_prompt, f"HTTP {resp.status_code}")
        try:
            data = resp.json()
            parts = data["candidates"][0]["content"].get("parts", [])
            text = "".join(p.get("text", "") for p in parts).strip()
        except Exception:
            return self._fallback_transcribe(audio, initial_prompt, "unreadable response")

        text = text.strip().strip('"').strip()
        if not text or GEMINI_STT_EMPTY_MARKER in text:
            text = ""
        else:
            text = normalize_stt_transcript(text)
        logger.info("Gemini STT (%s) in %.2fs: %r", self.model, latency, text)
        return text


class ElevenLabsSTT(STTProvider):
    """Opt-in Scribe for command audio, with the local decoder as fallback."""

    _retry_at = 0.0

    def __init__(self) -> None:
        self._fallback = LocalWhisperSTT()

    def transcribe(self, audio, initial_prompt: str | None = None) -> str:
        key = settings.elevenlabs_api_key.strip()
        if key and time.monotonic() >= self._retry_at:
            try:
                import httpx

                response = httpx.post(
                    "https://api.elevenlabs.io/v1/speech-to-text",
                    headers={"xi-api-key": key},
                    data={"model_id": "scribe_v2", "tag_audio_events": "false"},
                    files={"file": ("utterance.wav", _audio_to_wav_bytes(audio), "audio/wav")},
                    timeout=6.0,
                )
                response.raise_for_status()
                text = response.json()["text"]
                if isinstance(text, str):
                    return normalize_stt_transcript(text)
            except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
                logger.warning("ElevenLabs STT unavailable (%s); using local Whisper.", type(exc).__name__)
                type(self)._retry_at = time.monotonic() + 60
        return self._fallback.transcribe(audio, initial_prompt=initial_prompt)


def get_wake_stt_provider() -> STTProvider:
    """
    STT provider for the WAKE-WORD loop only.

    The wake-word service transcribes a short chunk every few seconds,
    forever, so its model runs far more often than the command model --
    on a CPU-only machine that constant load is what starves the actual
    command transcription. WAKE_STT_MODEL_SIZE lets the wake loop run a
    small, cheap model while STT_MODEL_SIZE stays accurate for commands.
    Unset (or empty) keeps the old behaviour: same model for both.
    """
    # Always built through get_stt_provider() (exactly one call), so the
    # provider-selection logic stays in one place and anything that
    # patches/wraps get_stt_provider() keeps working unchanged.
    provider = get_stt_provider()
    wake_size = (getattr(settings, "wake_stt_model_size", "") or "").strip()
    if isinstance(provider, (GeminiSTT, ElevenLabsSTT)):
        # The wake loop transcribes a chunk every few seconds, forever --
        # it must stay local (no per-chunk cloud call, no quota burn, no
        # network latency). Wake phrases are Latin-script names ("Cyber",
        # "Cyber") and wakeword._normalize() keeps only a-z/0-9, so the
        # Keep recognition of the configured wake phrase local.
        return LocalWhisperSTT(model_size=wake_size or settings.stt_model_size, language="en", wake=True)
    if isinstance(provider, LocalWhisperSTT):
        size = wake_size or provider.model_size
        return LocalWhisperSTT(model_size=size, language="en", wake=True)
    return provider


def get_stt_provider() -> STTProvider:
    provider = (settings.stt_provider or "local").lower()
    if provider == "local":
        return LocalWhisperSTT()
    if provider == "gemini":
        return GeminiSTT()
    if provider == "elevenlabs":
        return ElevenLabsSTT()
    raise SpeechToTextError(
        f"Unknown or not-yet-implemented STT_PROVIDER '{provider}'. "
        "Supported: 'local' (faster-whisper), 'gemini', and 'elevenlabs'."
    )


def warm_up_stt_models_in_background() -> None:
    """Load the local Whisper model(s) once, in a background thread, right
    when Cyber starts -- so the first wake word / first command doesn't sit
    waiting for a cold model load (real log, 2026-09-23: loading 'base'
    on the first command took 34s; the first wake chunk took 28s).
    Never raises; failures are only logged."""

    def _warm() -> None:
        try:
            wake = get_wake_stt_provider()
            if isinstance(wake, LocalWhisperSTT):
                wake._get_model()
            cmd = get_stt_provider()
            local = cmd._get_fallback() if isinstance(cmd, GeminiSTT) else cmd
            if isinstance(local, LocalWhisperSTT):
                local._get_model()
            logger.info("STT models warmed up and ready.")
        except Exception as exc:
            logger.warning("STT warm-up skipped: %s", exc)

    threading.Thread(target=_warm, daemon=True, name="stt-warmup").start()
