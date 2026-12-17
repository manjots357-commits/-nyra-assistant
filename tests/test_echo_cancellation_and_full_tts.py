"""
Test Suite for:
1. Full Spoken TTS Output (No 1-sentence premature truncation of folder/account listings).
   - Tests clean_text_for_speech via app.voice.text_chunker and app.core.text_chunker.
   - Tests SINGLE_PASS_MAX_CHARS allowing single-pass playback up to 1200 chars.
2. Self-Echo Loop Cancellation (Acoustic and Wispr Flow feedback suppression).
   - Tests detection of character prompt echo ("Is a six-three, one hundred").
   - Tests detection of Instagram accounts echo ("मेरे फेव जी, तुम्हारे Instagram दे कुल दो अधिकारत accounts हैं: ਇੱਕ @saibersingh.official").
   - Tests 1.5s backend playback cooldown in PlaybackController.is_playing().
   - Tests that legitimate user commands are NOT suppressed.
3. 'Singha di reference image desktop ton labho.' media finder routing.
   - Tests regex and alias expansion to Cyber_Singh_Episode6_Hero_Reference.png.
"""
from __future__ import annotations

import time
import pytest
from unittest.mock import patch
from app.voice.text_chunker import clean_text_for_speech
from app.core.playback_controller import get_playback_controller, SINGLE_PASS_MAX_CHARS
from app.voice.echo_guard import is_self_echo, record_assistant_reply, clear_assistant_replies
from app.ai.orchestrator import find_command, execute_command


@pytest.fixture(autouse=True)
def _clean_replies():
    clear_assistant_replies()
    yield
    clear_assistant_replies()


def test_clean_text_for_speech_preserves_full_folder_listing():
    """Verify clean_text_for_speech does not truncate the folder listing after 1 sentence."""
    listing_sample = (
        "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੇ PC ਦੇ E ਡਰਾਈਵ / ਫੋਲਡਰ ਵਿੱਚ ਕੁੱਲ 15 ਆਈਟਮਾਂ ਮੌਜੂਦ ਹਨ। "
        "ਮੁੱਖ ਫੋਲਡਰ ਅਤੇ ਫਾਈਲਾਂ ਹਨ: 1. api (ਫੋਲਡਰ), 2. BUILDER CRUSOR (ਫੋਲਡਰ), 3. claude (ਫੋਲਡਰ), "
        "4. CRYPTO (ਫੋਲਡਰ), 5. CYBER SINGH (ਫੋਲਡਰ), 6. cyber vr chat (ਫੋਲਡਰ), 7. FEVER AND PROMPTBASE (ਫੋਲਡਰ), "
        "8. gemini corses (ਫੋਲਡਰ), 9. kiran mobile phone (ਫੋਲਡਰ), 10. Cyber SOCIAL OPERATOR (ਫੋਲਡਰ)। "
        "ਜੇਕਰ ਤੁਸੀਂ ਕਹੋ ਤਾਂ ਮੈਂ ਇਹਨਾਂ ਵਿੱਚੋਂ ਕੋਈ ਵੀ ਫੋਲਡਰ ਜਾਂ ਫਾਈਲ ਸਕ੍ਰੀਨ 'ਤੇ ਖੋਲ੍ਹ ਸਕਦੀ ਹਾਂ।"
    )

    cleaned = clean_text_for_speech(listing_sample)
    # Check that all numbered items are present in the spoken output
    assert "1. api" in cleaned
    assert "2. BUILDER CRUSOR" in cleaned
    assert "5. CYBER SINGH" in cleaned
    assert "7. FEVER AND PROMPTBASE" in cleaned
    assert "10. Cyber SOCIAL OPERATOR" in cleaned
    assert "ਕੁੱਲ 15 ਆਈਟਮਾਂ ਮੌਜੂਦ ਹਨ" in cleaned
    assert SINGLE_PASS_MAX_CHARS >= 1100


def test_clean_text_for_speech_strips_markdown_syntax_but_keeps_content():
    """Verify tables and markdown formatting are stripped while keeping words."""
    md_sample = (
        "ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੇ ਸਾਰੇ 27 ਅਕਾਊਂਟਸ ਸਕ੍ਰੀਨ ਉੱਤੇ ਹਨ।\n\n"
        "### 📧 Master Email Accounts\n"
        "| Email | Connected Platforms |\n"
        "|---|---|\n"
        "| manjots357@gmail.com | Google Flow, Gemini, AWS |\n"
        "| cybersinghai0506@gmail.com | Fiverr, Vercel, Twitter |\n"
    )

    cleaned = clean_text_for_speech(md_sample)
    assert "|" not in cleaned
    assert "###" not in cleaned
    assert "ਮਨਜੋਤ ਜੀ" in cleaned


def test_playback_controller_has_1_5s_cooldown():
    """Verify is_playing() remains True during 1.5s post-playback cooldown."""
    ctrl = get_playback_controller()
    ctrl._is_speaking = False
    ctrl._last_playback_end_time = time.monotonic()
    assert ctrl.is_playing() is True
    assert ctrl.is_speaking() is True

    ctrl._last_playback_end_time = time.monotonic() - 2.0
    assert ctrl.is_playing() is False


def test_self_echo_loop_detection_and_blocking():
    """Verify acoustic and Wispr Flow echoes of Cyber's own speech are suppressed."""
    # Scenario A: Cyber spoke character prompt, mic heard "Is a six-three, one hundred"
    record_assistant_reply(
        "Cyber Singh is a 6'3\" (190 cm), broad-shouldered, powerfully athletic Sikh futuristic superhero..."
    )
    assert is_self_echo("Is a six-three, one hundred") is True

    # Scenario B: Cyber spoke Instagram accounts, Wispr typed Hindi echo
    record_assistant_reply(
        "ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੇ Instagram ਦੇ ਕੁੱਲ 2 ਅਧਿਕਾਰਤ ਅਕਾਊਂਟਸ ਹਨ: 1. @cyber_singh.official — Cyber Singh Official..."
    )
    assert is_self_echo(
        "मेरे फेव जी, तुम्हारे Instagram दे कुल दो अधिकारत accounts हैं: ਇੱਕ @saibersingh.official"
    ) is True

    # Scenario C: Real user commands are NOT blocked
    assert is_self_echo("Chrome khol de") is False
    assert is_self_echo("E folder ch kehdiyan files ne?") is False
    assert is_self_echo("Instagram de kede accounts han?") is False


def test_server_endpoint_blocks_self_echo():
    """Verify execute_command returns empty/suppressed response when echo is fed."""
    record_assistant_reply(
        "ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੇ Instagram ਦੇ ਕੁੱਲ 2 ਅਧਿਕਾਰਤ ਅਕਾਊਂਟਸ ਹਨ: 1. @cyber_singh.official..."
    )
    echo_input = "मेरे फेव जी, तुम्हारे Instagram दे कुल दो अधिकारत accounts हैं: ਇੱਕ @saibersingh.official"
    res = execute_command(echo_input, speak=False)
    assert res.ok is True
    assert res.response == ""


def test_singha_reference_image_opens_correct_media(tmp_path):
    """Verify 'Singha di reference image desktop ton labho.' matches find_image and finds reference image."""
    cmd, match = find_command("Singha di reference image desktop ton labho.")
    assert cmd is not None
    assert cmd.name == "find_image"

    # Hermetic: don't depend on the real image still being on this laptop's Desktop.
    img = tmp_path / "Cyber_Singh_Episode6_Hero_Reference.png"
    img.write_bytes(b"png")
    hit = {"name": img.name, "full_path": str(img), "path": str(img), "category": "image"}
    from app.files.deep_indexer import get_deep_indexer

    with patch.object(get_deep_indexer(), "search", return_value=[hit]), \
         patch("os.startfile", create=True) as mock_startfile:
        res = execute_command("Singha di reference image desktop ton labho.", speak=False)
        assert res.ok is True
        assert "Cyber_Singh_Episode6_Hero_Reference.png" in res.response or "HERO.png" in res.response
        mock_startfile.assert_called_once()
