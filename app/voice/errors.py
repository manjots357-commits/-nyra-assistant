"""
Voice-module specific exceptions, so the dashboard/CLI can show a precise,
honest message instead of a generic traceback (per the master spec's
error-handling rule: never silently fail, never claim success that didn't
happen).
"""
from __future__ import annotations


class VoiceError(Exception):
    """Base class for all voice-pipeline errors."""


class MicrophoneUnavailableError(VoiceError):
    """No usable input device, or the OS denied microphone access."""


class NoSpeechDetectedError(VoiceError):
    """Recording succeeded but contained no detectable speech / was silent."""


class SpeechToTextError(VoiceError):
    """The STT engine failed to load or to transcribe the audio."""


class TextToSpeechError(VoiceError):
    """The TTS engine failed to load or to speak the response."""


class WakeWordError(VoiceError):
    """The wake-word engine failed to initialize or to listen (Phase 3)."""
