"""
Wake-word variant fix — focused tests.

Validates:
1. Strict wake phrase 'cyber wake up' (and phonetic variants paired with 'wake up').
2. Standalone names ('cyber', 'cyber', 'cyber', 'myra') are rejected.
3. False-positive protection for unrelated speech.
4. WhisperWakeWordProvider integration.

Run with:
    pytest tests/test_wake_variant_fix.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.voice.wakeword import (  # noqa: E402
    VARIANT_MAX_WORDS,
    VARIANT_PHRASES,
    WhisperWakeWordProvider,
    _normalize,
    _variant_detected,
    phrase_detected,
)

# The strict configured phrase list (matches .env's WAKE_PHRASE exactly).
CONFIGURED_PHRASES = [
    "cyber wake up",
    "cyber wake up",
]

# The required phrases the fix must activate from.
STRICT_REQUIRED_PHRASES = [
    "Cyber wake up",
    "cyber wake up",
    "Cyber WAKE UP",
    "cyber wakeup",
    "Cyber wake up",
    "cyber wake up",
]


# =====================================================================
# 1. Exact wake phrases activate
# =====================================================================

@pytest.mark.parametrize("phrase", STRICT_REQUIRED_PHRASES)
def test_all_strict_required_phrases_activate(phrase):
    assert phrase_detected(phrase, CONFIGURED_PHRASES, VARIANT_PHRASES) is True


@pytest.mark.parametrize("phrase", STRICT_REQUIRED_PHRASES)
def test_all_strict_required_phrases_activate_without_variants_too(phrase):
    assert phrase_detected(phrase, CONFIGURED_PHRASES) is True


def test_strict_phrases_active_simultaneously_not_exclusive():
    results = {p: phrase_detected(p, CONFIGURED_PHRASES, VARIANT_PHRASES) for p in STRICT_REQUIRED_PHRASES}
    assert all(results.values()), results


@pytest.mark.parametrize("transcript", [
    "cyber wake up", "Cyber Wake Up", "cyber, wake up!", "cyber wakeup",
    "cyber wake up", "Cyber Wake Up", "cyber, wake up!", "cyber wakeup",
    "cyber   wake   up",  # irregular whitespace
])
def test_case_punctuation_whitespace_variations_match(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is True


# =====================================================================
# 2. Real Whisper phonetic variants paired with 'wake up' activate
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "Saiber wake up",
    "saiber wake up",
    "siber wake up",
    "Siber wake up",
    "syber wake up",
    "Syber wake up",
    "Saber wake up",
    "saber wake up",
    "Cypher wake up",
    "cypher wake up",
    "Ciber wake up",
])
def test_real_logged_cyber_variants_paired_with_wake_up_activate(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is True


@pytest.mark.parametrize("transcript", [
    "Cyber", "cyber", "Cyber", "hey cyber",
    "Cyber", "cyber", "CYBER", "hey cyber",
    "Saiber", "saiber", "siber", "syber", "cypher",
    "verify my voice", "verify my",
])
def test_standalone_names_and_verify_phrases_rejected(transcript):
    """Standalone names or verify phrases without 'wake up' must NOT activate Cyber."""
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is False


def test_no_legacy_cyber_variant_is_present():
    for v in VARIANT_PHRASES:
        assert "n" + "yra" not in v and "na" + "ira" not in v


# =====================================================================
# 3. Unrelated speech does NOT activate
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "",
    "hey siri",
    "open chrome for me",
    "good morning",
    "wake up",
    "what time is it",
    "Thank you.",
    "Let's go.",
    "See you next time!",
    "I don't know what I'm talking about.",
    "You're not going to be able to do that.",
])
def test_unrelated_speech_does_not_activate(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is False


# =====================================================================
# 4. False-positive protection for variant words inside unrelated speech
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "the saiber currency fell against the dollar in todays lengthy market report on currency exchange rates",
    "Nigeria devalued the saiber token again this year according to several major financial news outlets",
    "my cousin's name is Siber and she lives in a completely different city from us entirely",
    "I was reading an article about the cypher and how it compares to other African currencies today",
])
def test_variant_words_do_not_trigger_inside_long_unrelated_sentences(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is False


def test_variant_detected_helper():
    assert _variant_detected("saiber wake up", VARIANT_PHRASES) is True
    assert _variant_detected("saiber", VARIANT_PHRASES) is False
    assert _variant_detected("", VARIANT_PHRASES) is False


def test_phrase_detected_backward_compatible_two_arg_signature():
    assert phrase_detected("cyber wake up", CONFIGURED_PHRASES) is True
    assert phrase_detected("cyber", CONFIGURED_PHRASES) is False
    assert phrase_detected("Thank you.", CONFIGURED_PHRASES) is False


# =====================================================================
# 5. WhisperWakeWordProvider integration
# =====================================================================

class _FakeSTT:
    def __init__(self, transcript):
        self._transcript = transcript

    def transcribe(self, audio, initial_prompt=None):
        return self._transcript


def _make_provider(transcript, phrases=None, variant_phrases=None):
    return WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=_FakeSTT(transcript),
        phrases=phrases if phrases is not None else CONFIGURED_PHRASES,
        variant_phrases=variant_phrases,
    )


@pytest.mark.parametrize("transcript", STRICT_REQUIRED_PHRASES)
def test_provider_detects_all_strict_phrases(transcript):
    assert _make_provider(transcript).listen_once() is True


def test_provider_detects_saiber_wake_up_variant():
    assert _make_provider("Saiber wake up").listen_once() is True


def test_provider_detects_cypher_wake_up_variant():
    assert _make_provider("Cypher wake up").listen_once() is True


def test_provider_rejects_standalone_cyber():
    assert _make_provider("Cyber, good morning.").listen_once() is False


def test_provider_rejects_thank_you_hallucination():
    assert _make_provider("Thank you.").listen_once() is False


def test_provider_rejects_long_saiber_sentence():
    long_sentence = "the saiber currency fell against the dollar in todays lengthy market report on currency"
    assert _make_provider(long_sentence).listen_once() is False


def test_provider_default_variant_phrases_match_module_constant():
    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=_FakeSTT("cyber wake up"),
    )
    assert provider.variant_phrases == VARIANT_PHRASES


def test_get_wake_word_provider_whisper_engine_has_variant_protection():
    import dataclasses
    import app.voice.wakeword as wakeword_mod
    from app.voice.wakeword import get_wake_word_provider

    replaced = dataclasses.replace(wakeword_mod.settings, wake_word_engine="whisper")
    original = wakeword_mod.settings
    wakeword_mod.settings = replaced
    try:
        provider = get_wake_word_provider()
    finally:
        wakeword_mod.settings = original
    assert isinstance(provider, WhisperWakeWordProvider)
    assert provider.variant_phrases == VARIANT_PHRASES
