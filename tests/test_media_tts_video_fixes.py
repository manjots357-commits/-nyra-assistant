"""Media play/pause key, bare-Cyber reply, TTS pronunciation, Gurmukhi replies,
and video-only social uploads."""
import os
from pathlib import Path

import pytest

from app.ai import gemini_agent as ga
from app.ai.commands import COMMAND_REGISTRY
from app.ai.conversation import CAPABILITIES_REPLY
from app.ai.orchestrator import WAKE_ACK_REPLY, execute_command, is_bare_wake_word
from app.files import deep_indexer
from app.voice.tts import fix_pronunciation, humanize_for_speech, normalize_for_speech_output
from app.windows import launcher


@pytest.fixture
def no_gemini(monkeypatch):
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: pytest.fail("Gemini must not route this"))
    ga.clear_history()
    yield
    ga.clear_history()


def _registry_hit(phrase):
    return next((c.name for c in COMMAND_REGISTRY if c.match(phrase)), None)


# ---- 1. media play/pause ----------------------------------------------------

MEDIA_PHRASES = ["pause song", "SONG PAUSE KRO", "gaana roko", "play song", "resume song",
                 "pause", "resume", "Cyber, pause song", "ਗਾਣਾ ਰੋਕੋ", "music pause karo"]


@pytest.mark.parametrize("phrase", MEDIA_PHRASES)
def test_media_phrases_route_to_play_pause(phrase):
    assert _registry_hit(phrase) == "media_play_pause"


@pytest.mark.parametrize("phrase,name", [
    ("spotify pause", "spotify_pause"), ("mute", "mute_audio"), ("open spotify", "open_spotify"),
])
def test_other_audio_phrases_unchanged(phrase, name):
    assert _registry_hit(phrase) == name


@pytest.mark.parametrize("phrase,reply", [
    ("pause song", "ਗਾਣਾ ਰੋਕ ਦਿੱਤਾ।"), ("SONG PAUSE KRO", "ਗਾਣਾ ਰੋਕ ਦਿੱਤਾ।"),
    ("gaana roko", "ਗਾਣਾ ਰੋਕ ਦਿੱਤਾ।"), ("play song", "ਗਾਣਾ ਚਲਾ ਦਿੱਤਾ।"),
    ("resume song", "ਗਾਣਾ ਚਲਾ ਦਿੱਤਾ।"), ("pause", "ਮੀਡੀਆ ਰੋਕ ਦਿੱਤਾ।"),
])
def test_media_key_sent_not_mute(phrase, reply, no_gemini, monkeypatch):
    sent = []
    monkeypatch.setattr(launcher, "send_media_play_pause", lambda: sent.append(1))
    monkeypatch.setattr(launcher, "mute_audio", lambda *a, **k: pytest.fail("must not mute"), raising=False)
    r = execute_command(phrase, speak=False)
    assert r.ok and r.command_name == "media_play_pause"
    assert r.response == reply and sent == [1]


def test_media_key_uses_vk_media_play_pause(monkeypatch):
    calls = []

    class _U32:
        def keybd_event(self, vk, scan, flags, extra):
            calls.append((vk, flags))

    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(launcher, "_user32", lambda: _U32())
    launcher.send_media_play_pause()
    assert calls == [(0xB3, 0), (0xB3, 0x2)]


# ---- 2. bare wake word --------------------------------------------------------

@pytest.mark.parametrize("phrase", ["Cyber", "Cyber", "Cyber!", "hey cyber", "ਸਾਈਬਰ"])
def test_bare_wake_word_gets_listening_reply(phrase, no_gemini):
    assert is_bare_wake_word(phrase)
    r = execute_command(phrase, speak=False)
    assert r.ok and r.response == WAKE_ACK_REPLY == "ਹਾਂਜੀ ਦੱਸੋ, ਮੈਂ ਸੁਣ ਰਹੀ ਹਾਂ।"
    assert "Sorry" not in r.response


@pytest.mark.parametrize("phrase", ["cyber youtube kholo", "hello", "Cyber Singh"])
def test_wake_word_with_command_is_not_bare(phrase):
    assert not is_bare_wake_word(phrase)


# ---- 3. TTS pronunciation + Gurmukhi replies ------------------------------------

@pytest.mark.parametrize("text", ["VS Code ਖੋਲ੍ਹ ਦਿੱਤਾ", "vscode ਖੋਲ੍ਹ ਦਿੱਤਾ", "versus code ਖੋਲ੍ਹ ਦਿੱਤਾ"])
def test_vs_code_spoken_in_gurmukhi(text):
    for fn in (fix_pronunciation, humanize_for_speech, normalize_for_speech_output):
        out = fn(text)
        assert "ਵੀ ਐੱਸ ਕੋਡ" in out and "versus" not in out.lower()


@pytest.mark.parametrize("text", ["screenshot ਲੈ ਲਿਆ", "ਸਕਰੀਨ ਸ਼ਾਟ ਲੈ ਲਿਆ", "ਸਕਰੀਨਸ਼ਾਟ ਲੈ ਲਿਆ"])
def test_screenshot_spoken_correctly(text):
    assert "ਸਕ੍ਰੀਨਸ਼ਾਟ" in fix_pronunciation(text)


def test_capabilities_reply_pronounceable():
    assert "ਵੀ ਐੱਸ ਕੋਡ" in CAPABILITIES_REPLY and "ਸਕ੍ਰੀਨਸ਼ਾਟ" in CAPABILITIES_REPLY
    assert "VS Code" not in CAPABILITIES_REPLY and "ਸਕਰੀਨ ਸਾਠ" not in CAPABILITIES_REPLY


def test_command_replies_have_no_romanized_punjabi():
    src = Path("app/ai/commands.py").read_text(encoding="utf-8")
    for old in ("Email address dasso", "Query dasso", "File da naam dasso", "Event da detail dasso",
                "Gaane da naam dasso", "Phone number dasso", "Message dasso", "Task ID dasso",
                "pehla hi band hai", "band ho gaya.", "Telegram bot chal reha"):
        assert old not in src, old


# ---- 4. video (not image) upload from D drive ---------------------------------

UPLOAD = "CYBER SINGH ek video D drive chhun ke Facebook te upload karo"


@pytest.mark.parametrize("phrase", [UPLOAD, "ek video facebook te upload karo",
                                    "ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਵੀਡੀਓ ਡੀ ਡਰਾਈਵ ਚੋਂ ਫੇਸਬੁੱਕ ਤੇ ਅਪਲੋਡ ਕਰੋ"])
def test_video_upload_phrases_route(phrase):
    assert _registry_hit(phrase) == "social_video_upload"


def test_old_upload_and_open_phrases_unchanged():
    assert _registry_hit("instagram te video upload karo") == "social_media_upload"
    assert _registry_hit("D drive kholo") == "open_drive"


def test_find_video_file_never_returns_image(tmp_path, monkeypatch):
    desk = tmp_path / "Desktop"
    desk.mkdir()
    for name in ("CYBERSINGH.png", "cyber_singh_ep1.mp4", "random.mov", "notes.txt", "CYBER SINGH.jpg"):
        (desk / name).write_text("x")
    idx = deep_indexer.DeepLaptopIndexer(db_path=tmp_path / "idx.db", home_dir=tmp_path)
    monkeypatch.setattr(idx, "search", lambda **k: [
        {"full_path": str(desk / "CYBERSINGH.png"), "category": "image"}])
    item = idx.find_video_file("cyber singh", "desktop")
    assert item and item["name"] == "cyber_singh_ep1.mp4" and item["category"] == "video"
    assert idx.find_video_file("", "desktop")["name"].endswith((".mp4", ".mov"))


@pytest.fixture
def upload_env(monkeypatch):
    calls = {"find": [], "explorer": [], "opened": [], "clip": []}

    class _Idx:
        def __init__(self, item):
            self.item = item

        def find_video_file(self, query, loc):
            calls["find"].append((query, loc))
            return self.item

    import subprocess
    from app.automation import chrome_bridge, whatsapp_sender
    monkeypatch.setattr(subprocess, "Popen", lambda args, *a, **k: calls["explorer"].append(args))
    monkeypatch.setattr(chrome_bridge, "open_social_platform",
                        lambda name: (calls["opened"].append(name), (True, "ok"))[1])
    monkeypatch.setattr(whatsapp_sender, "copy_file_to_windows_clipboard",
                        lambda p: (calls["clip"].append(p), True)[1])
    monkeypatch.setattr(os, "startfile", lambda *a: pytest.fail("must not open a file"), raising=False)

    def _use(item):
        monkeypatch.setattr(deep_indexer, "get_deep_indexer", lambda: _Idx(item))
        return calls
    return _use


def test_voice_video_upload_finds_video_and_explains(upload_env, no_gemini):
    vid = r"D:\Cyber Singh\cyber_singh_ep3.mp4"
    calls = upload_env({"name": "cyber_singh_ep3.mp4", "path": vid, "category": "video"})
    r = execute_command(UPLOAD, speak=False)
    assert r.ok and r.command_name == "social_video_upload"
    assert calls["find"] == [("cyber singh", "d")]
    assert calls["explorer"] == [["explorer", f"/select,{vid}"]]
    assert calls["opened"] == ["facebook"] and calls["clip"] == [vid]
    assert "D ਡਰਾਈਵ" in r.response and "cyber_singh_ep3.mp4" in r.response
    assert "ਫੇਸਬੁੱਕ ਖੋਲ੍ਹ ਦਿੱਤੀ" in r.response and "ਪੋਸਟ" in r.response
    assert ".png" not in r.response


def test_voice_video_upload_without_video_says_so(upload_env, no_gemini):
    calls = upload_env(None)
    r = execute_command(UPLOAD, speak=False)
    assert r.command_name == "social_video_upload"
    assert "ਕੋਈ ਵੀਡੀਓ" in r.response and "ਨਹੀਂ ਮਿਲੀ" in r.response
    assert calls["opened"] == [] and calls["explorer"] == []
