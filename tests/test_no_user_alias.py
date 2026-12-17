"""Regression: Cyber must never address the user by the retired alias."""
import re

import pytest

from app.ai import brain
from app.ai.gemini_agent import SYSTEM_INSTRUCTION
from app.voice.tts import humanize_for_speech, scrub_user_alias

ALIAS_RE = re.compile(r"ਪਰਮ(?![\u0A00-\u0A7F])|परम(?![\u0900-\u0963\u0966-\u097F])|(?i:\bparam\b(?!\s+world))")


@pytest.mark.parametrize("text,expected", [
    ("ਦੱਸੋ ਪਰਮ", "ਦੱਸੋ ਮਨਜੋਤ"),
    ("ਠੀਕ ਹੈ ਪਰਮ।", "ਠੀਕ ਹੈ ਮਨਜੋਤ।"),
    ("ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ ਮਨਜੋਤ ਸਿੰਘ ਪਰਮ ਜੀ!", "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ ਮਨਜੋਤ ਸਿੰਘ ਜੀ!"),
    ("हाँ जी परम।", "हाँ जी मनजोत।"),
    ("Okay Param.", "Okay Manjot."),
])
def test_scrub_replaces_alias(text, expected):
    assert scrub_user_alias(text) == expected


@pytest.mark.parametrize("text", ["ਪਰਮਾਤਮਾ ਮਿਹਰ ਕਰੇ", "परमात्मा", "parameter set", "Param World AI (@paramworldai)"])
def test_scrub_leaves_other_words(text):
    assert scrub_user_alias(text) == text


def test_humanize_scrubs_even_when_disabled(monkeypatch):
    import dataclasses
    import app.voice.tts as tts
    monkeypatch.setattr(tts, "settings", dataclasses.replace(tts.settings, tts_humanize=False))
    assert "ਪਰਮ" not in humanize_for_speech("ਦੱਸੋ ਪਰਮ")


def test_prompts_and_local_replies_never_use_alias_as_name():
    for prompt in (brain.CYBER_PERSONA, SYSTEM_INSTRUCTION):
        assert "Manjot" in prompt
        # The only allowed mention is the explicit "never call them ..." guardrail line.
        for line in prompt.splitlines():
            if ALIAS_RE.search(line):
                assert "Never call" in line, line
    for q in ("who am i", "Manjot Singh bare dasso", "kiddan", "time ki hoya", "tu kaun hai", "ajj ki kariye"):
        reply = brain.build_local_punjabi_brain_reply(q)
        assert not ALIAS_RE.search(reply), (q, reply)
