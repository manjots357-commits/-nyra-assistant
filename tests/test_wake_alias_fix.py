"""
Wake-word alias & STT language fix — focused tests.

Validates:
1. Strict wake-phrase aliases trigger phrase_detected().
2. Standalone short forms ("nyra", "cyber", "hey nyra") are rejected.
3. "nyra wake up" matches.
4. Non-matches still correctly reject.
5. STT_LANGUAGE=en is read and forwarded to Whisper.

Run with:
    pytest tests/test_wake_alias_fix.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.voice.wakeword import phrase_detected, _normalize, _squash  # noqa: E402

# The strict wake phrase list configured in .env after this fix:
CONFIGURED_PHRASES = [
    "nyra wake up",
    "cyber wake up",
]


# =====================================================================
# 1. Configured wake-up aliases trigger on an exact or near-exact match
# =====================================================================

@pytest.mark.parametrize("transcript", [
    # --- "cyber wake up" (preserved) ---
    "cyber wake up",
    "Cyber Wake Up",
    "CYBER WAKE UP",
    "cyber, wake up!",
    "cyber wakeup",           # squashed variant Whisper sometimes emits
    "cyber   wake   up",     # irregular whitespace
    "hmm cyber wake up please",  # embedded in longer speech
    # --- "nyra wake up" (strict canonical) ---
    "nyra wake up",
    "Nyra Wake Up",
    "nyra, wake up!",
    "nyra wakeup",            # squashed variant
    "nyra   wake   up",
    "hello nyra wake up please",
])
def test_all_aliases_trigger(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES) is True


# =====================================================================
# 2. Non-matches and standalone names still correctly reject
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
    # Standalone non-wake phrases
    "nyra",
    "Nyra",
    "NYRA",
    "hey nyra",
    "nyra please",
    "cyber",
    "Cyber",
    "CYBER",
    "cyber.",
    "okay cyber",
    "hey cyber",
    "Hey Cyber",
    "hey, cyber!",
    "verify my voice",
    "verify my",
])
def test_non_matches_still_reject(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES) is False


# =====================================================================
# 3. Normalize and squash helpers work correctly on alias-relevant input
# =====================================================================

def test_normalize_strips_punctuation_preserves_words():
    assert _normalize("Nyra, wake up!") == "nyra wake up"
    assert _normalize("  cyber   wake   up  ") == "cyber wake up"
    assert _normalize("CYBER WAKE UP") == "cyber wake up"
    assert _normalize("hey, cyber!") == "hey cyber"


def test_squash_removes_all_whitespace():
    assert _squash("nyra wake up") == "nyrawakeup"
    assert _squash("cyber wake up") == "cyberwakeup"
    assert _squash("hey cyber") == "heycyber"


# =====================================================================
# 4. STT language setting is forwarded to the underlying transcriber
# =====================================================================

def test_stt_language_defaults_to_en_and_is_configurable(monkeypatch):
    """STT_LANGUAGE is configurable and used by LocalWhisperSTT."""
    from app.core.config import Settings
    from app.voice.stt import LocalWhisperSTT

    monkeypatch.setenv("STT_LANGUAGE", "en")
    s = Settings()
    assert s.stt_language == "en"

    stt = LocalWhisperSTT()
    assert stt.language == "en"


# =====================================================================
# 5. WhisperWakeWordProvider correctly uses strict wake phrases
# =====================================================================

def test_whisper_provider_detects_nyra_wake_up_alias():
    """WhisperWakeWordProvider with the strict phrase list detects 'nyra wake up'."""
    from app.voice.wakeword import WhisperWakeWordProvider

    class FakeSTT:
        def transcribe(self, audio, initial_prompt=None):
            return "nyra wake up"

    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=FakeSTT(),
        phrases=CONFIGURED_PHRASES,
    )
    assert provider.listen_once() is True


def test_whisper_provider_rejects_standalone_nyra():
    """WhisperWakeWordProvider rejects bare 'nyra' without 'wake up'."""
    from app.voice.wakeword import WhisperWakeWordProvider

    class FakeSTT:
        def transcribe(self, audio, initial_prompt=None):
            return "nyra"

    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=FakeSTT(),
        phrases=CONFIGURED_PHRASES,
    )
    assert provider.listen_once() is False


def test_whisper_provider_rejects_thank_you():
    """The most common hallucination should NOT trigger."""
    from app.voice.wakeword import WhisperWakeWordProvider

    class FakeSTT:
        def transcribe(self, audio, initial_prompt=None):
            return "Thank you."

    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=FakeSTT(),
        phrases=CONFIGURED_PHRASES,
    )
    assert provider.listen_once() is False
