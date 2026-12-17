"""Targeted regression tests for the 3 Cyber voice-command bug fixes:

1. No "Cyber" hallucination in STT prompts + wake words ("Cyber"/"Cyber") are
   never treated as YouTube search queries (open https://www.youtube.com/ instead).
2. STT normalization ("versus code" / "vs code" -> "VS Code") and Windows
   VS Code executable path resolution (%LOCALAPPDATA%, Program Files, PATH).
3. Simple commands & general conversation route cleanly to gemini-3.5-flash-lite
   with gemini-3.8-flash fallback.
"""
from __future__ import annotations

import dataclasses
import types as pytypes
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import numpy as np
import pytest

from app.ai import commands as cmd_mod
from app.ai import gemini_agent as ga
from app.ai import os_router
from app.ai import providers
from app.ai.conversation import ConversationIntent, classify_intent
from app.ai.orchestrator import execute_command, find_command
from app.core.config import Settings
from app.voice import stt as stt_mod
from app.windows import launcher


# ---------------------------------------------------------------------------
# 1. Remove "Cyber" Hallucination from STT & YouTube wake-word guard
# ---------------------------------------------------------------------------

def test_stt_prompts_name_cyber_cleanly():
    for prompt_name, prompt in (
        ("GEMINI_STT_PROMPT", stt_mod.GEMINI_STT_PROMPT),
        ("COMMAND_STT_PROMPT", stt_mod.COMMAND_STT_PROMPT),
    ):
        assert "Cyber" in prompt, f"{prompt_name} must name Cyber"
        assert ("n" + "yra") not in prompt.lower(), f"{prompt_name} must not mention legacy assistant name"
    assert "ONLY" in stt_mod.GEMINI_STT_PROMPT


@pytest.mark.parametrize("phrase", [
    "Cyber YouTube kholo",
    "Cyber YouTube open karo",
    "Cyber YouTube open kar do",
    "Cyber YouTube open karo",
    "Hey Cyber, YouTube kholo",
    "open YouTube",
])
def test_youtube_open_phrases_route_to_open_youtube_not_search(phrase):
    cmd, _ = find_command(phrase)
    assert cmd is not None, phrase
    assert cmd.name == "open_youtube"


@pytest.mark.parametrize("raw,expected", [
    ("cyber", ""),
    ("Cyber", ""),
    ("cyber", ""),
    ("Cyber", ""),
    ("hey cyber", ""),
    ("saiber", ""),
    ("cyber cyber singh", "cyber singh"),
    ("cyber singh episode", "cyber singh episode"),
    ("cyber punjabi songs", "punjabi songs"),
])
def test_clean_spoken_query_strips_bare_wake_words_but_keeps_cyber_singh(raw, expected):
    assert cmd_mod._clean_spoken_query(raw) == expected


@pytest.mark.parametrize("phrase", [
    "youtube search cyber",
    "youtube search cyber",
    "youtube search hey cyber",
    "cyber youtube te search karo",
    "cyber youtube te chalaa",
])
def test_commands_youtube_search_with_only_wake_word_opens_homepage(phrase):
    opened_home = []
    opened_urls = []

    class _Ctx:
        def youtube_open_verified(self):
            opened_home.append("https://www.youtube.com/")
            return {"outcome": "request_sent"}

        def open_url(self, url):
            opened_urls.append(url)

        def __getattr__(self, name):
            return lambda *a, **k: None

    res = execute_command(phrase, context=_Ctx(), use_agent=False)
    assert res.ok
    assert opened_home == ["https://www.youtube.com/"]
    assert opened_urls == []


def test_commands_youtube_search_keeps_real_cyber_singh_query():
    opened_urls = []

    class _Ctx:
        def open_url(self, url):
            opened_urls.append(url)

        def __getattr__(self, name):
            return lambda *a, **k: None

    res = execute_command("Cyber YouTube te Cyber Singh search karo", context=_Ctx(), use_agent=False)
    assert res.ok
    assert len(opened_urls) == 1
    parsed = urlparse(opened_urls[0])
    assert (parsed.netloc, parsed.path) == ("www.youtube.com", "/results")
    assert parse_qs(parsed.query)["search_query"] == ["cyber singh"]


@pytest.mark.parametrize("action,target", [
    ("youtube_search", "Cyber"),
    ("youtube_search", "Cyber"),
    ("youtube_search", "Hey Cyber"),
    ("youtube_search", "YouTube"),
    ("youtube_play", "Cyber"),
    ("open_website", "Cyber YouTube"),
    ("open_website", "Cyber YouTube"),
])
def test_gemini_agent_browser_control_never_searches_wake_word_on_youtube(monkeypatch, action, target):
    urls = []
    monkeypatch.setattr(launcher, "open_url", lambda u: urls.append(u))
    res = ga.browser_control(action, target)
    assert res["ok"]
    assert urls == ["https://www.youtube.com/"]


def test_gemini_agent_browser_control_keeps_real_cyber_singh_search(monkeypatch):
    urls = []
    monkeypatch.setattr(launcher, "open_url", lambda u: urls.append(u))
    res = ga.browser_control("youtube_search", "Cyber Cyber Singh")
    assert res["ok"]
    assert urls == ["https://www.youtube.com/results?search_query=Cyber+Singh"]


def test_gemini_agent_strips_wake_prefix_and_ignores_bare_wake_words():
    calls = []

    class _Models:
        def generate_content(self, model, contents, config):
            calls.append((model, contents[0].parts[0].text))
            return pytypes.SimpleNamespace(
                function_calls=None,
                text="NO_ACTION",
                candidates=[],
            )

    client = pytypes.SimpleNamespace(models=_Models())
    assert ga.run_agent("Cyber", client=client, models=["gemini-3.5-flash-lite"]) is None
    assert ga.run_agent("Hey Cyber", client=client, models=["gemini-3.5-flash-lite"]) is None
    assert calls == []

    ga.run_agent("Hey Cyber, YouTube kholo", client=client, models=["gemini-3.5-flash-lite"])
    assert calls == [("gemini-3.5-flash-lite", "YouTube kholo")]


def test_bare_cyber_cyber_is_ambiguous_not_conversation():
    assert classify_intent("Cyber") is ConversationIntent.AMBIGUOUS
    assert classify_intent("Hey Cyber") is ConversationIntent.AMBIGUOUS


def test_os_router_never_rewrites_wake_word_as_youtube_search(monkeypatch):
    monkeypatch.setattr(os_router, "rewrite", lambda t: "search youtube for cyber")
    cmd, _ = os_router.route("cyber youtube", cmd_mod.COMMAND_REGISTRY)
    assert cmd is not None and cmd.name == "open_youtube"


# ---------------------------------------------------------------------------
# 2. App Launching & Transcription Normalization (VS Code)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("versus code kholo", "VS Code kholo"),
    ("Cyber open versus code", "Cyber open VS Code"),
    ("open vs code", "open VS Code"),
    ("v.s. code open karo", "VS Code open karo"),
    ("v s code khol de", "VS Code khol de"),
    ("vscode kholo", "VS Code kholo"),
    ("Chrome kholo", "Chrome kholo"),
])
def test_normalize_stt_transcript_fixes_vs_code_mishears(raw, expected):
    assert stt_mod.normalize_stt_transcript(raw) == expected


@patch("httpx.Client")
def test_gemini_stt_normalizes_versus_code_output(mock_client_cls):
    client = MagicMock()
    mock_client_cls.return_value.__enter__.return_value = client
    client.post.return_value = pytypes.SimpleNamespace(
        status_code=200,
        text="",
        json=lambda: {"candidates": [{"content": {"parts": [{"text": "Cyber versus code kholo"}]}}]},
    )
    stt = stt_mod.GeminiSTT(api_key="k", model="gemini-3.5-flash-lite")
    t = np.arange(16000) / 16000.0
    speech = (0.1 * np.sin(2 * np.pi * 220 * t)).astype("float32")
    assert stt.transcribe(speech) == "Cyber VS Code kholo"


@pytest.mark.parametrize("phrase", [
    "versus code kholo",
    "Cyber open versus code",
    "v.s. code open karo",
    "VS Code open kar do",
    "open vs code",
])
def test_commands_and_router_match_versus_code_to_open_vscode(phrase):
    cmd, _ = find_command(phrase)
    assert cmd is not None and cmd.name == "open_vscode"


def test_os_router_deterministic_matches_versus_code():
    assert os_router.deterministic_rewrite("versus code kholo") == "open vscode"
    assert os_router.deterministic_rewrite("v.s. code open karo") == "open vscode"


def test_resolve_vscode_checks_localappdata_install_path(monkeypatch, tmp_path):
    code_exe = tmp_path / "Programs" / "Microsoft VS Code" / "Code.exe"
    code_exe.parent.mkdir(parents=True)
    code_exe.write_text("exe")

    fake_settings = dataclasses.replace(launcher.settings, vscode_path="code")
    monkeypatch.setattr(launcher, "settings", fake_settings)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(launcher, "_VSCODE_INSTALL_CANDIDATES", [])
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)

    assert launcher._resolve_vscode_executable() == str(code_exe)
    assert launcher._vscode_argv() == [str(code_exe)]


def test_resolve_vscode_checks_program_files_when_localappdata_missing(monkeypatch, tmp_path):
    pf_exe = tmp_path / "Program Files" / "Microsoft VS Code" / "Code.exe"
    pf_exe.parent.mkdir(parents=True)
    pf_exe.write_text("exe")

    fake_settings = dataclasses.replace(launcher.settings, vscode_path="code")
    monkeypatch.setattr(launcher, "settings", fake_settings)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "no_local"))
    monkeypatch.setattr(launcher, "_VSCODE_INSTALL_CANDIDATES", [str(pf_exe)])
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)

    assert launcher._resolve_vscode_executable() == str(pf_exe)


def test_resolve_vscode_prefers_sibling_exe_when_path_points_to_code_cmd(monkeypatch, tmp_path):
    root = tmp_path / "Microsoft VS Code"
    (root / "bin").mkdir(parents=True)
    code_exe = root / "Code.exe"
    code_cmd = root / "bin" / "code.cmd"
    code_exe.write_text("exe")
    code_cmd.write_text("@echo off")

    fake_settings = dataclasses.replace(launcher.settings, vscode_path="code")
    monkeypatch.setattr(launcher, "settings", fake_settings)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "missing"))
    monkeypatch.setattr(launcher, "_VSCODE_INSTALL_CANDIDATES", [])
    monkeypatch.setattr(launcher.shutil, "which", lambda name: str(code_cmd) if name == "code" else None)

    assert launcher._resolve_vscode_executable() == str(code_exe)


def test_gemini_agent_open_versus_code_uses_resolved_vscode(monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(launcher, "open_application", lambda key: launched.append(key))
    res = ga.manage_application("open", "versus code")
    assert res["ok"]
    assert launched == ["vscode"]


# ---------------------------------------------------------------------------
# 3. Clean routing to gemini-3.5-flash-lite with gemini-3.8-flash fallback
# ---------------------------------------------------------------------------

def test_default_models_are_3_5_flash_lite_with_3_8_flash_fallback(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("CYBER_AGENT_MODEL", raising=False)
    assert Settings().gemini_model == "gemini-3.5-flash-lite"
    assert ga.DEFAULT_AGENT_MODEL == "gemini-3.5-flash-lite"
    assert ga.FALLBACK_AGENT_MODELS == ("gemini-3.8-flash",)
    assert ga._models() == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]


def test_gemini_agent_falls_back_from_3_5_flash_lite_to_3_8_flash(monkeypatch):
    ga._model_cooldown.clear()
    tried = []

    class _Err(Exception):
        def __init__(self, code):
            super().__init__(f"HTTP {code}")
            self.code = code

    class _Models:
        def generate_content(self, model, contents, config):
            tried.append(model)
            if model == "gemini-3.5-flash-lite":
                raise _Err(503)
            from google.genai import types as gt
            content = gt.Content(role="model", parts=[gt.Part.from_text(text="YouTube khol ditta.")])
            return pytypes.SimpleNamespace(
                function_calls=None,
                text="YouTube khol ditta.",
                candidates=[pytypes.SimpleNamespace(content=content)],
            )

    monkeypatch.delenv("CYBER_AGENT_MODEL", raising=False)
    reply = ga.run_agent("Cyber YouTube kholo", client=pytypes.SimpleNamespace(models=_Models()))
    assert reply is not None and reply.ok
    assert tried == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    ga._model_cooldown.clear()


def test_gemini_sdk_provider_uses_3_5_flash_lite_with_3_8_flash_fallback(monkeypatch):
    calls = []

    class _Err(Exception):
        def __init__(self, code):
            super().__init__(f"HTTP {code}")
            self.code = code

    def fake_generate(model, contents, config):
        calls.append(model)
        if model == "gemini-3.5-flash-lite":
            raise _Err(503)
        return pytypes.SimpleNamespace(
            text="Sat Sri Akal ji!",
            usage_metadata=pytypes.SimpleNamespace(
                prompt_token_count=2, candidates_token_count=4, total_token_count=6
            ),
        )

    fake_client = pytypes.SimpleNamespace(models=pytypes.SimpleNamespace(generate_content=fake_generate))
    monkeypatch.setattr(providers, "GEMINI_USE_SDK", True)
    monkeypatch.setattr(providers, "_genai_client", lambda key: fake_client)
    providers._gemini_cooldown.clear()

    provider = providers.GeminiProvider(api_key="test-key")
    assert provider.model == "gemini-3.5-flash-lite"
    res = provider.generate("ki haal aa")
    assert res.ok
    assert res.data["model"] == "gemini-3.8-flash"
    assert calls == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    providers._gemini_cooldown.clear()
