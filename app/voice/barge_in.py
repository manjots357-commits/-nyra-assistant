"""
Barge-in: let the user say "Cyber stop" WHILE Cyber is speaking.

The wake loop normally keeps the mic closed during TTS playback (so Cyber
never hears herself). That also meant "ਸਾਈਬਰ ਸਟਾਪ" was never heard until
she finished talking. This module listens in short chunks during
playback, on its own InputStream (never the default sounddevice stream
that playback uses), and interrupts playback only when the chunk is a
short, explicit stop/silence command that Cyber herself is not saying.

Disable with CYBER_BARGE_IN=0.
"""
from __future__ import annotations

import os

from app.core.logging_setup import get_logger

logger = get_logger("voice.barge_in")

CHUNK_SECONDS = 1.6
MIN_RMS = 0.012
MAX_WORDS = 5

_stt = None


def barge_in_enabled() -> bool:
    return os.environ.get("CYBER_BARGE_IN", "1").strip().lower() not in ("0", "false", "off", "no")


def _get_stt():
    global _stt
    if _stt is None:
        from app.voice.stt import get_wake_stt_provider
        _stt = get_wake_stt_provider()
    return _stt


def _record_chunk(seconds: float):
    """Record on a dedicated InputStream so TTS playback keeps running."""
    import numpy as np
    import sounddevice as sd
    from app.voice.microphone import find_compatible_config, resample_audio

    samplerate, channels, _name = find_compatible_config(None)
    frames = int(round(seconds * samplerate))
    with sd.InputStream(samplerate=samplerate, channels=channels, dtype="float32") as stream:
        data, _overflow = stream.read(frames)
    audio = np.asarray(data, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if samplerate != 16000:
        audio = resample_audio(audio, samplerate, 16000)
    return audio


def _cyber_is_saying_it(transcript: str) -> bool:
    """True when the stop-like words are part of Cyber's own current reply (echo)."""
    try:
        from app.voice.echo_guard import _LOCK, _RECENT_REPLIES
        with _LOCK:
            last = _RECENT_REPLIES[-1][0] if _RECENT_REPLIES else ""
    except Exception:
        return False
    if not last:
        return False
    from app.voice.wakeword import SILENCE_PHRASES, _normalize
    reply = last.lower()
    said = _normalize(transcript)
    return any(p in reply and (p in said or p in transcript.lower()) for p in SILENCE_PHRASES + ("stop",))


def is_barge_in_stop(transcript: str) -> bool:
    """Short, explicit stop command that isn't an echo of Cyber's own speech."""
    from app.voice.wakeword import is_silence_command, is_standby_command
    t = (transcript or "").strip()
    if not t or len(t.split()) > MAX_WORDS:
        return False
    if not (is_silence_command(t) or is_standby_command(t)):
        return False
    return not _cyber_is_saying_it(t)


def listen_for_stop_once() -> bool:
    """
    One barge-in check while Cyber is speaking. Returns True when the user
    interrupted playback or asked to return to standby.
    """
    try:
        import numpy as np
        audio = _record_chunk(CHUNK_SECONDS)
        if audio.size == 0 or float(np.sqrt(np.mean(audio ** 2))) < MIN_RMS:
            return False
        stt = _get_stt()
        try:
            transcript = stt.transcribe(audio, initial_prompt="Cyber stop. ਸਾਈਬਰ ਸਟਾਪ. chup kar.")
        except TypeError:
            transcript = stt.transcribe(audio)
    except Exception as exc:
        logger.debug("Barge-in check skipped: %s", exc)
        return False

    if not is_barge_in_stop(transcript):
        return False

    from app.ai.conversation import get_conversation_session
    from app.core.playback_controller import get_playback_controller
    from app.voice.wakeword import enter_quiet_mode, is_standby_command

    session = get_conversation_session()
    logger.info("Barge-in stop heard during speech: %r -- interrupting.", transcript)
    if session.stay_awake and not is_standby_command(transcript):
        get_playback_controller().interrupt()
    else:
        enter_quiet_mode()
        if session.stay_awake:
            session.end()
    return True
