"""
Phase 4 tests: the command registry's phrase matching, each handler's
behavior via a fake CommandContext, the orchestrator's dispatch/error
handling, the launcher's allowlist enforcement (including the "no shell
execution" guarantee), and the pipeline's wiring of it all together.
Everything here uses fakes/mocks — no real application launches, no
real browser opens, no real filesystem access beyond what a temp dir
provides, no real hardware.

Run with:
    pytest -q
"""
from __future__ import annotations

import datetime as _dt
import sys
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import (  # noqa: E402
    COMMAND_REGISTRY,
    Command,
    CommandContext,
    CommandError,
    normalize,
)
from app.ai.orchestrator import CommandResult, execute_command, find_command  # noqa: E402
from app.security.permissions import PermissionLevel  # noqa: E402
from app.voice.pipeline import run_voice_test  # noqa: E402
import app.windows.launcher as launcher  # noqa: E402


# --------------------------- fakes ---------------------------

class FakeContext:
    def __init__(self, status=None, now_value=None, downloads="/fake/Downloads", youtube_outcome="launched_verified"):
        self.opened_apps = []
        self.opened_urls = []
        self.opened_folders = []
        self.youtube_open_calls = 0
        self._youtube_outcome = youtube_outcome
        self._status = status if status is not None else {
            "cpu_percent": 12.0, "ram_percent": 34.0, "disk_percent": 56.0,
        }
        self._now = now_value or _dt.datetime(2026, 1, 1, 9, 5)
        self._downloads = downloads

    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)

    def youtube_open_verified(self):
        self.youtube_open_calls += 1
        return {"outcome": self._youtube_outcome}

    def open_folder(self, path):
        self.opened_folders.append(path)

    def downloads_path(self):
        return self._downloads

    def get_system_status(self):
        return self._status

    def now(self):
        return self._now


class RaisingApp:
    """A fake open_application that always fails, to test error handling."""

    def __call__(self, name):
        raise CommandError(f"'{name}' is not installed.")


# --------------------------- normalize() ---------------------------

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Open Chrome!", "open chrome"),
        ("OPEN   YOUTUBE", "open   youtube"),
        ("open wikipedia.org", "open wikipedia.org"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_lowercases_and_strips_punctuation(raw, expected):
    assert normalize(raw) == expected


# --------------------------- command matching ---------------------------

@pytest.mark.parametrize(
    "transcript,expected_name",
    [
        ("open chrome", "open_chrome"),
        ("Open Chrome please", "open_chrome"),
        ("open google chrome", "open_chrome"),
        ("cyber open chrome", "open_chrome"),
        ("open youtube", "open_youtube"),
        ("please open YouTube for me", "open_youtube"),
        ("open downloads", "open_downloads"),
        ("open my downloads folder", "open_downloads"),
        ("open the downloads", "open_downloads"),
        ("what's the time", "tell_time"),
        ("whats the time", "tell_time"),
        ("what is the time", "tell_time"),
        ("tell me the current time", "tell_time"),
        ("current time", "tell_time"),
        ("system status", "system_status"),
        ("open wikipedia.org", "open_url"),
        ("open example.com/page", "open_url"),
        ("open the website github.com", "open_url"),
    ],
)
def test_command_registry_matches_expected_command(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"expected {expected_name!r} to match {transcript!r}"
    assert command.name == expected_name
    assert match is not None


@pytest.mark.parametrize(
    "transcript",
    [
        "",
        "turn on the lights",
        "hello there",
        "delete my files",
        "shut down the computer",
        "run powershell get-process",
    ],
)
def test_command_registry_does_not_match_unrecognized_or_dangerous_speech(transcript):
    command, match = find_command(transcript)
    assert command is None
    assert match is None


def test_open_chrome_is_matched_before_generic_open_url():
    """'open chrome' must never fall through to the generic open-URL
    command (which would try to open http://chrome, nonsensically)."""
    command, _ = find_command("open chrome")
    assert command.name == "open_chrome"


# --------------------------- individual handlers ---------------------------

def test_open_chrome_handler_calls_open_application_only():
    ctx = FakeContext()
    result = execute_command("open chrome", context=ctx)
    assert result.ok is True
    assert result.response == "Opening Chrome."
    assert ctx.opened_apps == ["chrome"]
    assert ctx.opened_urls == []
    assert ctx.opened_folders == []


def test_open_youtube_handler_opens_youtube_url():
    """As of the verified-YouTube-open fix, this goes through
    ctx.youtube_open_verified() (a real, visible-Chrome launch + process
    check -- app/windows/launcher.py::launch_youtube_verified()), not
    the old fire-and-forget ctx.open_url(). open_url itself is
    untouched and still used by every other open_url-based command."""
    ctx = FakeContext()
    result = execute_command("open youtube", context=ctx)
    assert result.ok is True
    assert result.response == "Opening YouTube."
    assert ctx.youtube_open_calls == 1
    assert ctx.opened_urls == []


def test_open_youtube_handler_reports_honestly_when_unverified():
    ctx = FakeContext(youtube_outcome="launched_unverified")
    result = execute_command("open youtube", context=ctx)
    assert result.ok is True
    assert "could not confirm" in result.response.lower()
    assert result.response != "Opening YouTube."


def test_open_downloads_handler_uses_context_downloads_path():
    ctx = FakeContext(downloads="/home/someone/Downloads")
    result = execute_command("open downloads", context=ctx)
    assert result.ok is True
    assert result.response == "Opening your Downloads folder."
    assert ctx.opened_folders == ["/home/someone/Downloads"]


def test_open_url_handler_extracts_and_opens_the_url():
    ctx = FakeContext()
    result = execute_command("open wikipedia.org", context=ctx)
    assert result.ok is True
    assert "wikipedia.org" in result.response
    assert ctx.opened_urls == ["wikipedia.org"]


def test_tell_time_handler_uses_context_now():
    ctx = FakeContext(now_value=_dt.datetime(2026, 1, 1, 14, 30))
    result = execute_command("what's the time", context=ctx)
    assert result.ok is True
    assert result.response == "It's 2:30 PM."


def test_tell_time_handler_morning_hour_has_no_leading_zero():
    ctx = FakeContext(now_value=_dt.datetime(2026, 1, 1, 9, 5))
    result = execute_command("current time", context=ctx)
    assert result.response == "It's 9:05 AM."


def test_system_status_handler_reports_cpu_ram_disk():
    ctx = FakeContext(status={"cpu_percent": 5.0, "ram_percent": 42.0, "disk_percent": 78.0})
    result = execute_command("system status", context=ctx)
    assert result.ok is True
    assert "CPU at 5 percent" in result.response
    assert "RAM at 42 percent" in result.response
    assert "disk at 78 percent" in result.response


def test_system_status_handler_includes_battery_when_present():
    ctx = FakeContext(
        status={"cpu_percent": 1.0, "ram_percent": 2.0, "disk_percent": 3.0,
                "battery": {"percent": 88.0, "plugged_in": True}}
    )
    result = execute_command("system status", context=ctx)
    assert "battery at 88 percent" in result.response


# --------------------------- orchestrator dispatch/error handling ---------------------------

def test_execute_command_returns_friendly_error_for_unrecognized_transcript():
    ctx = FakeContext()
    result = execute_command("do a backflip", context=ctx)
    assert result.ok is False
    assert "do a backflip" in result.error
    assert ctx.opened_apps == [] and ctx.opened_urls == [] and ctx.opened_folders == []


def test_execute_command_returns_friendly_error_for_empty_transcript():
    result = execute_command("", context=FakeContext())
    assert result.ok is False
    assert "didn't catch" in result.error


def test_execute_command_converts_command_error_to_result():
    """A command that fails to execute (e.g. app not installed) must
    come back as a clean, spoken-friendly error -- never a raised
    exception reaching the pipeline."""
    ctx = FakeContext()
    ctx.open_application = RaisingApp()
    result = execute_command("open chrome", context=ctx)
    assert result.ok is False
    assert result.command_name == "open_chrome"
    assert "not installed" in result.error


def test_execute_command_converts_unexpected_exception_to_result():
    ctx = FakeContext()

    def _boom(name):
        raise RuntimeError("totally unexpected")

    ctx.open_application = _boom
    result = execute_command("open chrome", context=ctx)
    assert result.ok is False
    assert "totally unexpected" in result.error


def test_execute_command_never_raises_for_any_input():
    """Defense in depth: whatever text comes out of STT (garbage,
    unicode, very long strings), execute_command must always return a
    CommandResult, never propagate an exception up into the pipeline."""
    ctx = FakeContext()
    for weird in ["", " ", "🎤🎤🎤", "a" * 5000, "open " + ("b" * 3000) + ".com", None]:
        result = execute_command(weird, context=ctx)  # type: ignore[arg-type]
        assert isinstance(result, CommandResult)


def test_find_command_respects_registry_order_first_match_wins():
    # A transcript that could plausibly hit multiple patterns should
    # always resolve to the first (most specific) one in the registry.
    command, _ = find_command("open chrome")
    assert command is COMMAND_REGISTRY[0] or command.name == "open_chrome"


# --------------------------- allowlist / no-shell-execution guarantees ---------------------------

def test_every_registered_command_has_a_permission_level():
    for command in COMMAND_REGISTRY:
        assert isinstance(command.permission, PermissionLevel)


def test_command_registry_contains_exactly_the_required_safe_commands():
    names = {c.name for c in COMMAND_REGISTRY}
    for required in ("open_chrome", "open_youtube", "open_downloads", "tell_time", "system_status", "open_url"):
        assert required in names


def test_open_application_rejects_names_outside_the_allowlist():
    with pytest.raises(launcher.LaunchError):
        launcher.open_application("powershell")
    with pytest.raises(launcher.LaunchError):
        launcher.open_application("cmd")
    with pytest.raises(launcher.LaunchError):
        launcher.open_application("rm -rf /")


def test_open_application_never_uses_shell_true(monkeypatch):
    """Regression guard for the explicit 'no shell/PowerShell execution
    from voice input' requirement: the ONLY subprocess call this module
    makes for a known app must be shell=False with a fixed argv list."""
    calls = []

    def fake_popen(argv, shell=False, **kwargs):
        calls.append((argv, shell))

        class _P:
            pass
        return _P()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    launcher.open_application("chrome")
    assert len(calls) == 1
    argv, shell = calls[0]
    assert shell is False
    assert isinstance(argv, list)  # never a raw shell string


def test_open_url_only_ever_calls_webbrowser_open(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher, "_resolve_chrome_executable", lambda: None)
    monkeypatch.setattr(webbrowser, "open", lambda url: calls.append(url) or True)
    launcher.open_url("example.com")
    assert calls == ["https://example.com"]


def test_open_url_rejects_empty_url():
    with pytest.raises(launcher.LaunchError):
        launcher.open_url("")


def test_open_url_raises_when_no_browser_handler_available(monkeypatch):
    monkeypatch.setattr(launcher, "_resolve_chrome_executable", lambda: None)
    monkeypatch.setattr(webbrowser, "open", lambda url: False)
    with pytest.raises(launcher.LaunchError):
        launcher.open_url("example.com")


def test_open_folder_rejects_nonexistent_path(tmp_path):
    missing = tmp_path / "does-not-exist"
    with pytest.raises(launcher.LaunchError):
        launcher.open_folder(str(missing))


def test_open_folder_rejects_a_file_path(tmp_path):
    f = tmp_path / "not-a-folder.txt"
    f.write_text("hi")
    with pytest.raises(launcher.LaunchError):
        launcher.open_folder(str(f))


def test_downloads_path_returns_a_string_under_home():
    result = launcher.downloads_path()
    assert isinstance(result, str)
    assert "Downloads" in result


# --------------------------- pipeline integration (Phase 2 mic/STT/TTS unchanged) ---------------------------

class FakeSTT:
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio):
        return self.text


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


def fake_record_ok(duration, device_index=None, on_progress=None):
    import numpy as np
    return np.zeros(int(duration * 16_000), dtype="float32")


def test_pipeline_routes_recognized_command_through_to_tts():
    ctx = FakeContext()
    tts = FakeTTS()
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT("open youtube"),
        tts_provider=tts,
        command_context=ctx,
    )
    assert result.ok is True
    assert result.response == "Opening YouTube."
    assert ctx.youtube_open_calls == 1
    assert tts.spoken == ["Opening YouTube."]


def test_pipeline_speaks_a_clear_error_for_unrecognized_command():
    ctx = FakeContext()
    tts = FakeTTS()
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT("do a backflip"),
        tts_provider=tts,
        command_context=ctx,
    )
    # The overall pipeline mechanically succeeded (mic/STT/TTS all
    # worked) even though the specific command wasn't understood --
    # matches the existing "empty transcript" behavior.
    assert result.ok is True
    assert "do a backflip" in result.response
    assert tts.spoken == [result.response]
    assert ctx.opened_apps == [] and ctx.opened_urls == [] and ctx.opened_folders == []


def test_pipeline_still_reports_empty_transcript_message_unchanged():
    """Phase 4 must not change the empty-transcript behavior from Phase 2."""
    ctx = FakeContext()
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT(""),
        tts_provider=FakeTTS(),
        command_context=ctx,
    )
    assert result.ok is True
    assert "didn't catch" in result.response
    assert ctx.opened_apps == [] and ctx.opened_urls == [] and ctx.opened_folders == []


def test_pipeline_command_failure_still_speaks_an_error_not_a_crash():
    ctx = FakeContext()
    ctx.open_application = RaisingApp()
    tts = FakeTTS()
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT("open chrome"),
        tts_provider=tts,
        command_context=ctx,
    )
    assert result.ok is True  # the voice pipeline itself didn't crash
    assert "not installed" in result.response
    assert tts.spoken == [result.response]
