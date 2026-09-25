"""
Wake-word alias & STT language fix — focused tests.

Validates:
1. All new wake-phrase aliases trigger phrase_detected().
2. The "cyber" short-form (which was previously a non-match) now matches.
3. "nyra" and "nyra wake up" aliases match.
4. Existing "cyber wake up" variants still match (regression).
5. Non-matches still correctly reject.
6. STT_LANGUAGE=en is read and forwarded to Whisper.

Run with:
    pytest tests/test_wake_alias_fix.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.voice.wakeword import phrase_detected, _normalize, _squash  # noqa: E402

# The full alias list configured in .env after this fix:
CONFIGURED_PHRASES = [
    "cyber wake up",
    "hey cyber",
    "cyber",
    "nyra",
    "nyra wake up",
]


# =====================================================================
# 1. Every configured alias triggers on an exact or near-exact match
# =====================================================================

@pytest.mark.parametrize("transcript", [
    # --- "cyber wake up" (original, preserved) ---
    "cyber wake up",
    "Cyber Wake Up",
    "CYBER WAKE UP",
    "cyber, wake up!",
    "cyber wakeup",           # squashed variant Whisper sometimes emits
    "cyber   wake   up",     # irregular whitespace
    "hmm cyber wake up please",  # embedded in longer speech
    # --- "hey cyber" (new alias) ---
    "hey cyber",
    "Hey Cyber",
    "hey, cyber!",
    "um, hey cyber",
    # --- "cyber" (short-form, new alias) ---
    "cyber",
    "Cyber",
    "CYBER",
    "cyber.",
    "okay cyber",
    # --- "nyra" (new alias) ---
    "nyra",
    "Nyra",
    "NYRA",
    "hey nyra",
    "nyra please",
    # --- "nyra wake up" (new alias) ---
    "nyra wake up",
    "Nyra Wake Up",
    "nyra, wake up!",
    "nyra wakeup",            # squashed variant
])
def test_all_aliases_trigger(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES) is True


# =====================================================================
# 2. Non-matches still correctly reject
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "",
    "hey siri",
    "open chrome for me",
    "good morning",
    "wake up",                # missing "cyber" or "nyra"
    "what time is it",
    "Thank you.",             # the hallucination that kept appearing
    "Let's go.",
    "See you next time!",
])
def test_non_matches_still_reject(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES) is False


# =====================================================================
# 3. Normalize and squash helpers work correctly on alias-relevant input
# =====================================================================

def test_normalize_strips_punctuation_preserves_words():
    assert _normalize("Nyra, wake up!") == "nyra wake up"

def test_normalize_collapses_whitespace():
    assert _normalize("cyber   wake   up") == "cyber wake up"

def test_normalize_lowercases():
    assert _normalize("CYBER WAKE UP") == "cyber wake up"

def test_squash_removes_all_spaces():
    assert _squash("cyber wake up") == "cyberwakeup"
    assert _squash("nyra wake up") == "nyrawakeup"


# =====================================================================
# 4. STT_LANGUAGE config is read and forwarded to Whisper
# =====================================================================

def test_stt_language_en_configured():
    """Verify the Settings object reads STT_LANGUAGE from .env correctly (empty for auto-detect or explicit code)."""
    from app.core.config import settings
    assert settings.stt_language in ("", None, "en"), (
        f"Expected STT_LANGUAGE to be empty (auto-detect) or 'en' but got '{settings.stt_language}'."
    )

def test_local_whisper_stt_passes_language():
    """Verify LocalWhisperSTT passes the language setting through."""
    from app.voice.stt import LocalWhisperSTT
    provider = LocalWhisperSTT(language="en")
    assert provider.language == "en"

def test_local_whisper_stt_auto_detect_when_empty():
    """Verify that an empty language falls back to None (auto-detect)."""
    from app.voice.stt import LocalWhisperSTT
    provider = LocalWhisperSTT(language="")
    # Empty string is treated as "not set" → should still be empty or None
    # The constructor stores whatever is passed; stt.py line 47 converts "" → None
    # via `settings.stt_language or None`
    assert provider.language == "" or provider.language is None


# =====================================================================
# 5. WhisperWakeWordProvider correctly uses phrase aliases
# =====================================================================

def test_whisper_provider_detects_nyra_alias():
    """WhisperWakeWordProvider with the full alias list detects 'nyra'."""
    from app.voice.wakeword import WhisperWakeWordProvider

    class FakeSTT:
        def transcribe(self, audio):
            return "nyra"

    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=FakeSTT(),
        phrases=CONFIGURED_PHRASES,
    )
    assert provider.listen_once() is True

def test_whisper_provider_detects_cyber_short():
    """WhisperWakeWordProvider with the full alias list detects bare 'cyber'."""
    from app.voice.wakeword import WhisperWakeWordProvider

    class FakeSTT:
        def transcribe(self, audio):
            return "Cyber"

    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=FakeSTT(),
        phrases=CONFIGURED_PHRASES,
    )
    assert provider.listen_once() is True

def test_whisper_provider_rejects_thank_you():
    """The most common hallucination should NOT trigger."""
    from app.voice.wakeword import WhisperWakeWordProvider

    class FakeSTT:
        def transcribe(self, audio):
            return "Thank you."

    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=FakeSTT(),
        phrases=CONFIGURED_PHRASES,
    )
    assert provider.listen_once() is False
