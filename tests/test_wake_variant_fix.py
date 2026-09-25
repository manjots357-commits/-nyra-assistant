"""
Robust wake-word recognition fix -- focused tests.

Background: a live diagnostic (logs/cyber-ai.log) showed wake-word
matching producing ZERO matched=True events over an extended real
session, despite the user repeatedly saying the wake word. Reviewing
EVERY wake-word transcript ever logged on this machine showed:
  - "cyber"/"hey cyber"/"cyber wake up" transcribed correctly every
    single time they were actually said -- no real mishearing pattern.
  - "nyra" was repeatedly mis-transcribed by Whisper as "naira" or
    "myra" (real examples: "Naira, good morning.", "YouTube, Kolo,
    Naira", "Myra?").

This fix adds ONLY those two evidence-based variants
(app.voice.wakeword.VARIANT_PHRASES), matched via a separate, stricter,
still fully deterministic pass (_variant_detected(): whole-word match,
transcript capped at VARIANT_MAX_WORDS words) -- never unrestricted
fuzzy/edit-distance matching, and never a new voice system. The
original phrase_detected(transcript, phrases) 2-argument call keeps
its exact original behavior (variant checking is opt-in via a third,
optional argument), so every pre-existing caller/test is unaffected.

All SIX required wake phrases ("Nyra", "Hey Nyra", "Nyra wake up",
"Cyber", "Hey Cyber", "Cyber wake up") were ALREADY matched by the
existing app.voice.wakeword.phrase_detected() substring logic before
this fix (the bare "cyber"/"nyra" phrase entries already in
WAKE_PHRASE cover the "Hey ..." forms as substrings) -- this file
proves that explicitly, alongside the new variant coverage.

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

# The real, configured phrase list (matches .env's WAKE_PHRASE exactly).
CONFIGURED_PHRASES = [
    "cyber wake up",
    "hey cyber",
    "cyber",
    "nyra",
    "nyra wake up",
]

# The six phrases the fix must activate from, per the request.
SIX_REQUIRED_PHRASES = [
    "Nyra",
    "Hey Nyra",
    "Nyra wake up",
    "Cyber",
    "Hey Cyber",
    "Cyber wake up",
]


# =====================================================================
# 1/12. All SIX exact wake phrases activate, simultaneously, none exclusive
# =====================================================================

@pytest.mark.parametrize("phrase", SIX_REQUIRED_PHRASES)
def test_all_six_required_phrases_activate(phrase):
    assert phrase_detected(phrase, CONFIGURED_PHRASES, VARIANT_PHRASES) is True


@pytest.mark.parametrize("phrase", SIX_REQUIRED_PHRASES)
def test_all_six_required_phrases_activate_without_variants_too(phrase):
    """None of the six needs the NEW variant mechanism at all -- they
    already worked via the existing phrase list alone. Proves the fix
    is purely additive and doesn't depend on the variant pass for the
    six primary phrases."""
    assert phrase_detected(phrase, CONFIGURED_PHRASES) is True


def test_all_six_phrases_active_simultaneously_not_exclusive():
    """No phrase's presence suppresses another -- every one of the six
    matches independently in the same call."""
    results = {p: phrase_detected(p, CONFIGURED_PHRASES, VARIANT_PHRASES) for p in SIX_REQUIRED_PHRASES}
    assert all(results.values()), results


@pytest.mark.parametrize("transcript", [
    "nyra", "Nyra", "NYRA", "nyra.", "nyra!", "nyra,",
    "hey nyra", "Hey Nyra", "hey, nyra!",
    "nyra wake up", "Nyra Wake Up", "nyra, wake up!", "nyra wakeup",
    "cyber", "Cyber", "CYBER", "cyber.",
    "hey cyber", "Hey Cyber", "hey, cyber!",
    "cyber wake up", "Cyber Wake Up", "cyber, wake up!", "cyber wakeup",
    "cyber   wake   up",  # irregular whitespace
])
def test_case_punctuation_whitespace_variations_of_the_six_still_match(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is True


# =====================================================================
# 2/13. Real Whisper variants actually found in the logs
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "Naira",
    "naira",
    "Naira, good morning.",
    "YouTube, Kolo, Naira",
    "Myra?",
    "myra",
    "Myra",
    "Maira?",
    "maira",
    "Unaira",
    "unaira",
])
def test_real_logged_nyra_variants_now_activate(transcript):
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is True


def test_variants_do_not_activate_without_opting_in():
    """The stricter variant pass is opt-in (third argument) -- callers
    that don't pass it (e.g. any pre-existing call site) get the exact
    original, unchanged behavior."""
    assert phrase_detected("Naira, good morning.", CONFIGURED_PHRASES) is False
    assert phrase_detected("Myra?", CONFIGURED_PHRASES) is False


def test_no_fabricated_cyber_variant_is_present():
    """Exhaustive review of the real logs found no mishearing pattern
    for "Cyber" -- so no speculative "Syber"/"Saiber"-style entry was
    added. This test pins that deliberate choice; it must fail loudly
    if someone adds an unfounded variant later without evidence."""
    assert VARIANT_PHRASES == ["naira", "myra", "maira", "unaira"]
    for v in VARIANT_PHRASES:
        assert "cyber" not in v and "syber" not in v and "saiber" not in v


# =====================================================================
# 3/14. Unrelated speech does NOT activate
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
# 4/9/15. False-positive protection for the risky variant words
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "the naira fell against the dollar in todays lengthy market report on currency exchange rates",
    "Nigeria devalued the naira again this year according to several major financial news outlets",
    "my cousin's name is Myra and she lives in a completely different city from us entirely",
    "I was reading an article about the naira and how it compares to other African currencies today",
])
def test_variant_words_do_not_trigger_inside_long_unrelated_sentences(transcript):
    """The whole point of the false-positive guard: a long, clearly
    unrelated sentence that happens to mention "naira"/"myra" must NOT
    wake the assistant."""
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is False


def test_variant_length_guard_boundary_exact_max_words():
    short = " ".join(["word"] * (VARIANT_MAX_WORDS - 1) + ["naira"])
    assert len(short.split(" ")) == VARIANT_MAX_WORDS
    assert phrase_detected(short, CONFIGURED_PHRASES, VARIANT_PHRASES) is True


def test_variant_length_guard_boundary_one_over_max_words():
    long_ = " ".join(["word"] * VARIANT_MAX_WORDS + ["naira"])
    assert len(long_.split(" ")) == VARIANT_MAX_WORDS + 1
    assert phrase_detected(long_, CONFIGURED_PHRASES, VARIANT_PHRASES) is False


def test_variant_requires_whole_word_not_substring():
    """"naira" embedded inside a different word must not match --
    stricter than the main phrase list's substring rule, by design."""
    assert _variant_detected(_normalize("mynairathing"), VARIANT_PHRASES) is False
    assert _variant_detected(_normalize("naira"), VARIANT_PHRASES) is True


def test_variant_detected_helper_rejects_empty_input():
    assert _variant_detected("", VARIANT_PHRASES) is False
    assert _variant_detected("naira", []) is False
    assert _variant_detected("naira", None) is False


# =====================================================================
# No unrestricted fuzzy matching -- deterministic, closed-vocabulary only
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "hydra", "libra", "spider", "cider", "diva", "sabre", "sever", "fiber",
])
def test_phonetically_adjacent_but_unlisted_words_do_not_trigger(transcript):
    """No edit-distance/fuzzy matching -- only the exact, evidence-based
    VARIANT_PHRASES list can trigger via the variant pass."""
    assert phrase_detected(transcript, CONFIGURED_PHRASES, VARIANT_PHRASES) is False


def test_phrase_detected_backward_compatible_two_arg_signature():
    """Every pre-existing call site (and test_wake_alias_fix.py) calls
    phrase_detected(transcript, phrases) with exactly two arguments --
    must keep working identically."""
    assert phrase_detected("nyra", CONFIGURED_PHRASES) is True
    assert phrase_detected("Thank you.", CONFIGURED_PHRASES) is False


# =====================================================================
# WhisperWakeWordProvider integration -- end-to-end with the real
# default (variant protection ON by default in production)
# =====================================================================

class _FakeSTT:
    def __init__(self, transcript):
        self._transcript = transcript

    def transcribe(self, audio):
        return self._transcript


def _make_provider(transcript, phrases=None, variant_phrases=None):
    return WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=_FakeSTT(transcript),
        phrases=phrases if phrases is not None else CONFIGURED_PHRASES,
        variant_phrases=variant_phrases,
    )


@pytest.mark.parametrize("transcript", SIX_REQUIRED_PHRASES)
def test_provider_detects_all_six_phrases(transcript):
    assert _make_provider(transcript).listen_once() is True


def test_provider_detects_naira_variant_by_default():
    """variant_phrases=None (the constructor's default) means the
    provider uses VARIANT_PHRASES automatically -- matching real
    production behavior via get_wake_word_provider()."""
    assert _make_provider("Naira, good morning.").listen_once() is True


def test_provider_detects_myra_variant_by_default():
    assert _make_provider("Myra?").listen_once() is True


def test_provider_rejects_thank_you_hallucination():
    assert _make_provider("Thank you.").listen_once() is False


def test_provider_rejects_long_naira_sentence():
    long_sentence = "the naira fell against the dollar in todays lengthy market report on currency"
    assert _make_provider(long_sentence).listen_once() is False


def test_provider_variant_detection_can_be_explicitly_disabled():
    """variant_phrases=[] (explicit empty list, not None) opts out --
    proves the mechanism is a genuine opt-in/opt-out layer, not hidden
    inside phrase_detected() unconditionally."""
    provider = _make_provider("Naira, good morning.", variant_phrases=[])
    assert provider.listen_once() is False


def test_provider_default_variant_phrases_match_module_constant():
    provider = WhisperWakeWordProvider(
        record_fn=lambda dur, device_index=None, on_progress=None: b"chunk",
        stt_provider=_FakeSTT("nyra"),
    )
    assert provider.variant_phrases == VARIANT_PHRASES


# =====================================================================
# Real production wiring -- get_wake_word_provider() picks up the fix
# =====================================================================

def test_get_wake_word_provider_whisper_engine_has_variant_protection():
    """Settings is a frozen dataclass -- rather than mutate it, use a
    dataclasses.replace()'d copy swapped in on the wakeword module,
    matching this project's established pattern for testing config-
    dependent code (see tests/test_phase5.py's _settings_with())."""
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
