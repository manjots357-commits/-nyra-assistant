"""
Test suite for NYRA's Universal Website Opener, Social Media Integration, and Domain Security.

Verifies:
1. Specific target URL opening: Facebook, Instagram, YouTube, Personal Website (cybersingh.in),
   Gmail, Google, WhatsApp Web, GitHub, TradingView, Twitter/X, LinkedIn, Behance, Beacons,
   Fiverr, Spotify, ChatGPT.
2. English voice triggers for each target.
3. Punjabi/Hinglish voice triggers for each target.
4. "open my website", "meri website kholo", "open my portfolio", "mera portfolio kholo" -> https://cybersingh.in.
5. "open website cybersingh.in", "cybersingh.in kholo" -> https://cybersingh.in.
6. Generic domain without protocol: "open reddit.com" -> https://reddit.com.
7. Generic domain with https: "open https://news.ycombinator.com" -> opens correctly.
8. Generic domain Punjabi: "wikipedia.org kholo" -> https://wikipedia.org.
9. Generic domain with "website" prefix: "open website bbc.com" -> https://bbc.com.
10. Punjabi generic with "website": "website stackoverflow.com kholo" -> https://stackoverflow.com.
11. Complex paths/subdomains: "open sub.example.co.uk/path/to/page".
12. Security rejection: "open javascript:alert(1)", "open file:///etc/passwd", "open data:text/html,...".
13. Invalid/malformed domain rejection: "open not_a_domain", empty inputs.
14. Spoken confirmation in Gurmukhi Punjabi for each named website.
15. Spoken confirmation in Gurmukhi Punjabi for generic websites.
16. Spoken confirmation in Gurmukhi Punjabi for errors.
17. Preservation of existing handlers (open_spotify, open_chatgpt, open_fiverr).
"""
from __future__ import annotations

import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai.commands import (
    COMMAND_REGISTRY,
    WEBSITE_URL_MAP,
    open_named_website,
    open_generic_website,
)
from app.ai.orchestrator import default_context, execute_command, find_command
import app.windows.launcher as launcher


@pytest.fixture
def fake_ctx(monkeypatch):
    """CommandContext with open_url recorded instead of launching real browsers."""
    ctx = default_context()
    opened = []
    monkeypatch.setattr(ctx, "open_url", lambda url: opened.append(url))
    ctx.opened_urls = opened
    return ctx


# =====================================================================
# 1. Specific Target URLs Mapped
# =====================================================================

def test_1_specific_target_urls_mapped(fake_ctx):
    expected_urls = {
        "personal_website": "https://cybersingh.in",
        "instagram": "https://www.instagram.com/cyber_singh.official/",
        "youtube": "https://www.youtube.com/",
        "facebook": "https://www.facebook.com/",
        "gmail": "https://mail.google.com/",
        "google": "https://www.google.com/",
        "whatsapp": "https://web.whatsapp.com/",
        "github": "https://github.com/",
        "tradingview": "https://www.tradingview.com/",
        "twitter": "https://x.com/",
        "x": "https://x.com/",
        "linkedin": "https://www.linkedin.com/",
        "behance": "https://www.behance.net/",
        "beacons": "https://beacons.ai/",
        "fiverr": "https://www.fiverr.com/",
        "spotify": "https://open.spotify.com/",
        "chatgpt": "https://chatgpt.com/",
    }

    for key, expected_url in expected_urls.items():
        assert key in WEBSITE_URL_MAP, f"Missing {key} in WEBSITE_URL_MAP"
        assert WEBSITE_URL_MAP[key]["url"] == expected_url, f"URL mismatch for {key}"
        ok, url, spoken = open_named_website(key, fake_ctx)
        assert ok is True
        assert url == expected_url
        assert len(spoken) > 0


# =====================================================================
# 2. English Voice Triggers
# =====================================================================

@pytest.mark.parametrize("phrase,expected_url", [
    ("open Facebook", "https://www.facebook.com/"),
    ("launch Facebook", "https://www.facebook.com/"),
    ("open Instagram", "https://www.instagram.com/cyber_singh.official/"),
    ("start Instagram", "https://www.instagram.com/cyber_singh.official/"),
    ("open my website", "https://cybersingh.in"),
    ("open my portfolio", "https://cybersingh.in"),
    ("open website cybersingh.in", "https://cybersingh.in"),
    ("open Gmail", "https://mail.google.com/"),
    ("open Google", "https://www.google.com/"),
    ("open WhatsApp", "https://web.whatsapp.com/"),
    ("open WhatsApp Web", "https://web.whatsapp.com/"),
    ("open GitHub", "https://github.com/"),
    ("open TradingView", "https://www.tradingview.com/"),
    ("open Twitter", "https://x.com/"),
    ("open X", "https://x.com/"),
    ("open LinkedIn", "https://www.linkedin.com/"),
    ("open Behance", "https://www.behance.net/"),
    ("open Beacons", "https://beacons.ai/"),
])
def test_2_english_voice_triggers(phrase, expected_url, fake_ctx):
    cmd, match = find_command(phrase)
    assert cmd is not None, f"Failed to match: {phrase}"
    assert cmd.name == "open_url"
    res = execute_command(phrase, context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == expected_url


# =====================================================================
# 3. Punjabi / Hinglish Voice Triggers
# =====================================================================

@pytest.mark.parametrize("phrase,expected_url", [
    ("Facebook open karo", "https://www.facebook.com/"),
    ("Facebook kholo", "https://www.facebook.com/"),
    ("Facebook chalao", "https://www.facebook.com/"),
    ("Instagram kholo", "https://www.instagram.com/cyber_singh.official/"),
    ("Instagram open karo", "https://www.instagram.com/cyber_singh.official/"),
    ("Instagram chalao", "https://www.instagram.com/cyber_singh.official/"),
    ("meri website kholo", "https://cybersingh.in"),
    ("mera portfolio kholo", "https://cybersingh.in"),
    ("cybersingh.in kholo", "https://cybersingh.in"),
    ("WhatsApp kholo", "https://web.whatsapp.com/"),
    ("WhatsApp open karo", "https://web.whatsapp.com/"),
    ("TradingView kholo", "https://www.tradingview.com/"),
    ("Twitter kholo", "https://x.com/"),
    ("X kholo", "https://x.com/"),
    ("LinkedIn kholo", "https://www.linkedin.com/"),
    ("Behance kholo", "https://www.behance.net/"),
    ("Beacons kholo", "https://beacons.ai/"),
])
def test_3_punjabi_hinglish_voice_triggers(phrase, expected_url, fake_ctx):
    cmd, match = find_command(phrase)
    assert cmd is not None, f"Failed to match: {phrase}"
    assert cmd.name == "open_url"
    res = execute_command(phrase, context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == expected_url


# =====================================================================
# 4. Personal Website & Portfolio Triggers
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "open my website",
    "meri website kholo",
    "open my portfolio",
    "mera portfolio kholo",
    "Cyber meri website kholo",
])
def test_4_personal_website_triggers(phrase, fake_ctx):
    res = execute_command(phrase, context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == "https://cybersingh.in"
    assert "ਤੁਹਾਡੀ ਵੈੱਬਸਾਈਟ" in res.response


# =====================================================================
# 5. cybersingh.in Direct Triggers
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "open website cybersingh.in",
    "cybersingh.in kholo",
    "open cybersingh.in",
    "website cybersingh.in kholo",
])
def test_5_cybersingh_in_triggers(phrase, fake_ctx):
    res = execute_command(phrase, context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == "https://cybersingh.in"
    assert "ਤੁਹਾਡੀ ਵੈੱਬਸਾਈਟ" in res.response


# =====================================================================
# 6. Generic Domain without Protocol
# =====================================================================

def test_6_generic_domain_without_protocol(fake_ctx):
    res = execute_command("open reddit.com", context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == "reddit.com"
    assert "reddit.com" in res.response
    assert "ਵੈੱਬਸਾਈਟ ਖੋਲ੍ਹਣ ਦੀ ਕੋਸ਼ਿਸ਼ ਕੀਤੀ ਹੈ" in res.response


# =====================================================================
# 7. Generic Domain with HTTPS
# =====================================================================

def test_7_generic_domain_with_https(fake_ctx):
    res = execute_command("open https://news.ycombinator.com", context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == "https://news.ycombinator.com"
    assert "news.ycombinator.com" in res.response


# =====================================================================
# 8. Generic Domain Punjabi
# =====================================================================

def test_8_generic_domain_punjabi(fake_ctx):
    res = execute_command("wikipedia.org kholo", context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == "wikipedia.org"
    assert "wikipedia.org" in res.response


# =====================================================================
# 9. Generic Domain with "website" Prefix
# =====================================================================

def test_9_generic_domain_with_website_prefix(fake_ctx):
    res = execute_command("open website bbc.com", context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == "bbc.com"
    assert "bbc.com" in res.response


# =====================================================================
# 10. Punjabi Generic with "website" Prefix
# =====================================================================

def test_10_punjabi_generic_with_website_prefix(fake_ctx):
    res = execute_command("website stackoverflow.com kholo", context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == "stackoverflow.com"
    assert "stackoverflow.com" in res.response


# =====================================================================
# 11. Complex Paths and Subdomains
# =====================================================================

def test_11_complex_paths_and_subdomains(fake_ctx):
    target = "sub.example.co.uk/path/to/page"
    res = execute_command(f"open {target}", context=fake_ctx)
    assert res.ok is True
    assert fake_ctx.opened_urls[-1] == target
    assert "sub.example.co.uk" in res.response


# =====================================================================
# 12. Security Rejection (Dangerous Schemes)
# =====================================================================

@pytest.mark.parametrize("dangerous_phrase", [
    "open javascript:alert(1)",
    "open file:///etc/passwd",
    "open data:text/html,<h1>test</h1>",
    "open vbscript:msgbox(1)",
    "open about:blank",
])
def test_12_security_rejection_dangerous_schemes(dangerous_phrase, fake_ctx):
    res = execute_command(dangerous_phrase, context=fake_ctx)
    assert len(fake_ctx.opened_urls) == 0
    assert "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।" in res.response


# =====================================================================
# 13. Invalid / Malformed Domain Rejection
# =====================================================================

@pytest.mark.parametrize("invalid_phrase", [
    "open not_a_domain",
    "open website not_a_domain",
])
def test_13_invalid_malformed_domain_rejection(invalid_phrase, fake_ctx):
    res = execute_command(invalid_phrase, context=fake_ctx)
    assert len(fake_ctx.opened_urls) == 0
    assert "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।" in res.response


def test_13_empty_input_rejected(fake_ctx):
    ok, norm, err = open_generic_website("", fake_ctx)
    assert ok is False
    assert len(fake_ctx.opened_urls) == 0
    assert "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।" in err


# =====================================================================
# 14. Spoken Confirmation in Gurmukhi Punjabi for Named Websites
# =====================================================================

def test_14_spoken_confirmation_for_named_websites(fake_ctx):
    cases = [
        ("open Facebook", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਫੇਸਬੁੱਕ ਖੋਲ੍ਹ ਦਿੱਤੀ ਹੈ।"),
        ("open Instagram", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਇੰਸਟਾਗ੍ਰਾਮ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open my website", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੀ ਵੈੱਬਸਾਈਟ ਖੋਲ੍ਹ ਦਿੱਤੀ ਹੈ।"),
        ("open Gmail", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਜੀਮੇਲ ਖੋਲ੍ਹ ਦਿੱਤੀ ਹੈ।"),
        ("open Google", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਗੂਗਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open WhatsApp", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਵਟਸਐਪ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open GitHub", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਗਿੱਟਹੱਬ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open TradingView", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਟ੍ਰੇਡਿੰਗਵਿਊ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open Twitter", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਟਵਿੱਟਰ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open X", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਐਕਸ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open LinkedIn", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਲਿੰਕਡਇਨ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open Behance", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਬੀਹਾਂਸ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
        ("open Beacons", "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਬੀਕਨਜ਼ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
    ]
    for phrase, expected_speech in cases:
        res = execute_command(phrase, context=fake_ctx)
        assert res.ok is True
        assert res.response == expected_speech


# =====================================================================
# 15. Spoken Confirmation in Gurmukhi Punjabi for Generic Websites
# =====================================================================

def test_15_spoken_confirmation_for_generic_websites(fake_ctx):
    res = execute_command("open example.com", context=fake_ctx)
    assert res.ok is True
    assert "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਖੋਲ੍ਹਣ ਦੀ ਕੋਸ਼ਿਸ਼ ਕੀਤੀ ਹੈ" in res.response


# =====================================================================
# 16. Spoken Confirmation in Gurmukhi Punjabi for Errors
# =====================================================================

def test_16_spoken_confirmation_for_errors(fake_ctx, monkeypatch):
    # When launcher raises
    monkeypatch.setattr(fake_ctx, "open_url", lambda url: (_ for _ in ()).throw(RuntimeError("Browser crash")))
    res = execute_command("open Facebook", context=fake_ctx)
    assert "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।" in res.response


# =====================================================================
# 17. Preservation of Existing Handlers (Spotify, ChatGPT, Fiverr)
# =====================================================================

def test_17_preservation_of_existing_handlers():
    cmd_spotify, _ = find_command("open spotify")
    assert cmd_spotify is not None
    assert cmd_spotify.name == "open_spotify"

    cmd_chatgpt, _ = find_command("open chatgpt")
    assert cmd_chatgpt is not None
    assert cmd_chatgpt.name == "open_chatgpt"

    cmd_fiverr, _ = find_command("open fiverr")
    assert cmd_fiverr is not None
    assert cmd_fiverr.name == "open_fiverr"
