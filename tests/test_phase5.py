"""
Phase 5 tests: the six new allowlisted "open X" app commands, the two
new read-only battery/resource status commands, the expanded
APP_ALLOWLIST's shell-safety guarantees, the corrected WAKE_PHRASE
config default, and permission-level enforcement for every new command.

Uses the exact same fake/injection pattern as tests/test_phase4.py — no
real application launches, no real subprocess calls, no real hardware.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import datetime as _dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, CommandContext, normalize  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402
import app.windows.launcher as launcher  # noqa: E402


# --------------------------- fakes (mirrors test_phase4.py) ---------------------------

class FakeContext:
    def __init__(self, status=None, now_value=None, downloads="/fake/Downloads"):
        self.opened_apps = []
        self.opened_urls = []
        self.opened_folders = []
        self._status = status if status is not None else {
            "cpu_percent": 12.0, "ram_percent": 34.0, "disk_percent": 56.0,
        }
        self._now = now_value
        self._downloads = downloads

    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)

    def open_folder(self, path):
        self.opened_folders.append(path)

    def downloads_path(self):
        return self._downloads

    def get_system_status(self):
        return self._status

    def now(self):
        import datetime as _dt
        return self._now or _dt.datetime(2026, 1, 1, 9, 5)


NEW_APP_COMMANDS = [
    ("open vs code", "open_vscode", "vscode", "Opening Visual Studio Code."),
    ("open visual studio code", "open_vscode", "vscode", "Opening Visual Studio Code."),
    ("open vscode", "open_vscode", "vscode", "Opening Visual Studio Code."),
    ("open notepad", "open_notepad", "notepad", "Opening Notepad."),
    ("open calculator", "open_calculator", "calculator", "Opening Calculator."),
    ("open file explorer", "open_file_explorer", "file_explorer", "Opening File Explorer."),
    ("open explorer", "open_file_explorer", "file_explorer", "Opening File Explorer."),
    ("open terminal", "open_terminal", "terminal", "Opening Windows Terminal."),
    ("open windows terminal", "open_terminal", "terminal", "Opening Windows Terminal."),
    ("open settings", "open_settings", "settings", "Opening Settings."),
]

NEW_STATUS_COMMANDS = [
    ("battery status", "battery_status"),
    ("battery level", "battery_status"),
    ("battery percentage", "battery_status"),
    ("battery", "battery_status"),
    ("cpu status", "resource_status"),
    ("ram status", "resource_status"),
    ("memory status", "resource_status"),
    ("storage status", "resource_status"),
    ("disk status", "resource_status"),
    ("resource status", "resource_status"),
]

ALL_NEW_COMMAND_NAMES = sorted(
    {name for _, name, *_ in NEW_APP_COMMANDS} | {name for _, name in NEW_STATUS_COMMANDS}
)


# --------------------------- command matching ---------------------------

@pytest.mark.parametrize("transcript,expected_name,_key,_response", NEW_APP_COMMANDS)
def test_new_app_commands_match_expected_command(transcript, expected_name, _key, _response):
    command, match = find_command(transcript)
    assert command is not None, f"expected {expected_name!r} to match {transcript!r}"
    assert command.name == expected_name
    assert match is not None


@pytest.mark.parametrize("transcript,expected_name", NEW_STATUS_COMMANDS)
def test_new_status_commands_match_expected_command(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"expected {expected_name!r} to match {transcript!r}"
    assert command.name == expected_name


def test_system_status_still_wins_over_resource_status_for_full_phrase():
    """'system status' must still resolve to the existing combined
    system_status command, not the new resource_status command -- the
    two must not fight over the same phrase."""
    command, _ = find_command("system status")
    assert command.name == "system_status"


@pytest.mark.parametrize(
    "transcript",
    [
        "shut down the computer",
        "restart the pc",
        "sleep now",
        "delete everything",
        "format the drive",
        "power off",
    ],
)
def test_no_destructive_power_commands_exist_yet(transcript):
    """Phase 5 explicitly defers shutdown/restart/sleep/delete/format --
    none of that speech should match anything in the registry."""
    command, match = find_command(transcript)
    assert command is None
    assert match is None


# --------------------------- individual handlers ---------------------------

@pytest.mark.parametrize("transcript,_name,allowlist_key,expected_response", NEW_APP_COMMANDS)
def test_new_app_handler_calls_open_application_with_correct_key(
    transcript, _name, allowlist_key, expected_response
):
    ctx = FakeContext()
    result = execute_command(transcript, context=ctx)
    assert result.ok is True
    assert result.response == expected_response
    assert ctx.opened_apps == [allowlist_key]
    assert ctx.opened_urls == []
    assert ctx.opened_folders == []


def test_battery_status_handler_reports_percent_and_plugged_in():
    ctx = FakeContext(
        status={"cpu_percent": 1.0, "ram_percent": 2.0, "disk_percent": 3.0,
                "battery": {"percent": 76.0, "plugged_in": True}}
    )
    result = execute_command("battery status", context=ctx)
    assert result.ok is True
    assert "76 percent" in result.response
    assert "plugged in" in result.response
    assert ctx.opened_apps == []


def test_battery_status_handler_reports_not_plugged_in():
    ctx = FakeContext(
        status={"battery": {"percent": 40.0, "plugged_in": False}}
    )
    result = execute_command("battery status", context=ctx)
    assert "40 percent" in result.response
    assert "not plugged in" in result.response


def test_battery_status_handler_reports_no_battery_clearly():
    ctx = FakeContext(status={"cpu_percent": 1.0, "ram_percent": 2.0, "disk_percent": 3.0, "battery": None})
    result = execute_command("battery status", context=ctx)
    assert result.ok is True
    assert "no battery" in result.response.lower()


def test_resource_status_handler_reports_cpu_ram_storage():
    ctx = FakeContext(status={"cpu_percent": 11.0, "ram_percent": 22.0, "disk_percent": 33.0})
    result = execute_command("cpu status", context=ctx)
    assert result.ok is True
    assert "CPU at 11 percent" in result.response
    assert "RAM at 22 percent" in result.response
    assert "storage at 33 percent" in result.response


def test_resource_status_handler_never_mentions_battery_even_if_present():
    """resource_status is deliberately CPU/RAM/storage only -- battery_status
    and system_status already cover battery, this one must not duplicate it."""
    ctx = FakeContext(
        status={"cpu_percent": 5.0, "ram_percent": 6.0, "disk_percent": 7.0,
                "battery": {"percent": 99.0, "plugged_in": True}}
    )
    result = execute_command("storage status", context=ctx)
    assert "battery" not in result.response.lower()
    assert "99" not in result.response


# --------------------------- permission levels ---------------------------

def test_every_new_command_is_registered_with_safe_permission():
    by_name = {c.name: c for c in COMMAND_REGISTRY}
    for name in ALL_NEW_COMMAND_NAMES:
        assert name in by_name, f"{name} missing from COMMAND_REGISTRY"
        assert by_name[name].permission == PermissionLevel.SAFE, (
            f"{name} must stay SAFE in Phase 5 -- no CONFIRM_REQUIRED/HIGH_RISK yet"
        )


def test_every_new_command_is_safe_in_default_tool_levels():
    for name in ALL_NEW_COMMAND_NAMES:
        assert name in DEFAULT_TOOL_LEVELS, f"{name} missing from DEFAULT_TOOL_LEVELS"
        assert DEFAULT_TOOL_LEVELS[name] == PermissionLevel.SAFE


def test_no_new_command_requires_confirmation():
    for name in ALL_NEW_COMMAND_NAMES:
        assert not DEFAULT_TOOL_LEVELS[name].requires_confirmation


# --------------------------- allowlist / no-shell-execution guarantees ---------------------------

def test_app_allowlist_contains_exactly_the_expected_seven_keys():
    # "davinci" added by the post-Phase-26 real-world JARVIS control
    # layer (app/windows/launcher.py) -- same fixed-allowlist launch
    # pattern as every key here, deliberately extended, never a
    # voice-derived path.
    assert set(launcher.APP_ALLOWLIST.keys()) == {
        "chrome", "vscode", "notepad", "calculator",
        "file_explorer", "terminal", "settings", "davinci",
        "spotify", "explorer",
    }


@pytest.mark.parametrize(
    "key", ["chrome", "vscode", "notepad", "calculator", "file_explorer", "terminal", "settings"]
)
def test_open_application_never_uses_shell_true_for_any_allowlisted_app(key, monkeypatch):
    """Regression guard, extended from Phase 4's single-app check to
    every Phase 5 allowlist entry: shell=False, list argv, always."""
    calls = []

    def fake_popen(argv, shell=False, **kwargs):
        calls.append((argv, shell))

        class _P:
            pass
        return _P()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    launcher.open_application(key)
    assert len(calls) == 1
    argv, shell = calls[0]
    assert shell is False
    assert isinstance(argv, list)
    assert all(isinstance(part, str) for part in argv)


def test_settings_argv_is_a_fixed_uri_never_built_from_input(monkeypatch):
    calls = []

    def fake_popen(argv, shell=False, **kwargs):
        calls.append(argv)

        class _P:
            pass
        return _P()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    launcher.open_application("settings")
    assert calls == [["explorer.exe", "ms-settings:"]]


def test_vscode_argv_uses_configured_vscode_path(monkeypatch):
    # settings is a frozen dataclass instance, so its fields can't be
    # patched directly -- rebind the module-level `settings` name in
    # launcher.py to a modified copy instead (dataclasses.replace()).
    import dataclasses
    fake_settings = dataclasses.replace(launcher.settings, vscode_path="C:\\tools\\code.exe")
    monkeypatch.setattr(launcher, "settings", fake_settings)

    calls = []

    def fake_popen(argv, shell=False, **kwargs):
        calls.append(argv)

        class _P:
            pass
        return _P()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    launcher.open_application("vscode")
    assert calls == [["C:\\tools\\code.exe"]]


def test_open_application_still_rejects_unknown_and_dangerous_names():
    with pytest.raises(launcher.LaunchError):
        launcher.open_application("powershell")
    with pytest.raises(launcher.LaunchError):
        launcher.open_application("cmd")
    with pytest.raises(launcher.LaunchError):
        launcher.open_application("wt.exe & del /f /s /q C:\\")


# --------------------------- wake-phrase default drift fix ---------------------------

def test_wake_phrase_default_is_cyber_wake_up(monkeypatch):
    monkeypatch.delenv("WAKE_PHRASE", raising=False)
    assert Settings().wake_phrase == "cyber wake up"


def test_wake_phrase_explicit_override_still_wins(monkeypatch):
    monkeypatch.setenv("WAKE_PHRASE", "hey cyber,hello cyber")
    assert Settings().wake_phrase == "hey cyber,hello cyber"
    monkeypatch.delenv("WAKE_PHRASE", raising=False)


def test_wake_phrase_blank_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("WAKE_PHRASE", "")
    assert Settings().wake_phrase == "cyber wake up"
    monkeypatch.delenv("WAKE_PHRASE", raising=False)


# --------------------------- Phase 1-4 behavior must be unchanged ---------------------------

def test_phase4_commands_still_present_and_unchanged():
    by_name = {c.name: c for c in COMMAND_REGISTRY}
    for name in ("open_chrome", "open_youtube", "open_downloads", "tell_time",
                 "system_status", "open_url"):
        assert name in by_name

    ctx = FakeContext()
    result = execute_command("open chrome", context=ctx)
    assert result.ok is True
    assert result.response == "Opening Chrome."
    assert ctx.opened_apps == ["chrome"]


def test_unrecognized_speech_still_never_executes_anything():
    ctx = FakeContext()
    result = execute_command("please open my secret vault", context=ctx)
    assert result.ok is False
    assert ctx.opened_apps == [] and ctx.opened_urls == [] and ctx.opened_folders == []


def test_command_context_dataclass_shape_unchanged():
    """Phase 5 must not need any new CommandContext field -- every new
    handler works purely through open_application()/get_system_status(),
    both of which already existed in Phase 4. (Phase 6 legitimately adds
    browser_* fields for browser automation -- see
    tests/test_phase6.py::test_command_context_gained_exactly_the_phase6_browser_fields
    for the up-to-date shape check; every Phase 4/5 field asserted here
    is still present, unchanged, and required.)"""
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    phase4_5_fields = {
        "open_application", "open_url", "open_folder",
        "downloads_path", "get_system_status", "now",
    }
    assert phase4_5_fields <= field_names


# --------------------------- Chrome launcher fix (post-Phase-5 patch) ---------------------------
#
# Real-hardware testing found `subprocess.Popen(["chrome"], shell=False)`
# fails with `[WinError 2] The system cannot find the file specified` --
# "chrome" isn't on PATH on a stock Windows install. These tests cover
# app.windows.launcher._resolve_chrome_executable()'s deterministic,
# non-shell resolution: CHROME_PATH override -> DEFAULT_BROWSER as an
# absolute path -> standard Program Files locations -> per-user
# LOCALAPPDATA install -> bare-name last resort. No real application is
# ever launched; subprocess.Popen is always monkeypatched or never
# reached, and file existence is checked against real temp files
# (tmp_path), not real Chrome installs.

def _settings_with(**overrides):
    """A frozen-dataclass-safe way to get a modified copy of the real
    settings object for a single test (dataclasses.replace() keeps
    every other field's already-computed value)."""
    return dataclasses.replace(launcher.settings, **overrides)


def test_resolve_chrome_uses_configured_chrome_path_when_it_exists(tmp_path, monkeypatch):
    fake_chrome = tmp_path / "chrome.exe"
    fake_chrome.write_text("fake")
    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path=str(fake_chrome)))

    assert launcher._resolve_chrome_executable() == str(fake_chrome)


def test_resolve_chrome_ignores_configured_chrome_path_when_file_missing(tmp_path, monkeypatch):
    missing = tmp_path / "does-not-exist" / "chrome.exe"
    fallback_candidate = tmp_path / "ProgramFiles" / "chrome.exe"
    fallback_candidate.parent.mkdir(parents=True)
    fallback_candidate.write_text("fake")

    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path=str(missing)))
    monkeypatch.setattr(launcher, "_CHROME_INSTALL_CANDIDATES", [str(fallback_candidate)])
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert launcher._resolve_chrome_executable() == str(fallback_candidate)


def test_resolve_chrome_uses_default_browser_when_it_is_an_existing_absolute_path(tmp_path, monkeypatch):
    fake_chrome = tmp_path / "custom-chrome.exe"
    fake_chrome.write_text("fake")
    monkeypatch.setattr(
        launcher, "settings", _settings_with(chrome_path="", default_browser=str(fake_chrome))
    )
    monkeypatch.setattr(launcher, "_CHROME_INSTALL_CANDIDATES", [])
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert launcher._resolve_chrome_executable() == str(fake_chrome)


def test_resolve_chrome_does_not_treat_the_bare_word_chrome_as_a_path(monkeypatch):
    """The literal string 'chrome' (DEFAULT_BROWSER's own default) must
    never be passed to Path(...).is_file() as if it were a real path --
    that's exactly the pre-fix bug. With no install candidates and no
    LOCALAPPDATA, resolution must fall through cleanly to the bare-name
    last resort instead of raising or misbehaving."""
    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path="", default_browser="chrome"))
    monkeypatch.setattr(launcher, "_CHROME_INSTALL_CANDIDATES", [])
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert launcher._resolve_chrome_executable() == "chrome"


def test_resolve_chrome_finds_standard_program_files_candidate(tmp_path, monkeypatch):
    candidate = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    candidate.parent.mkdir(parents=True)
    candidate.write_text("fake")

    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path="", default_browser="chrome"))
    monkeypatch.setattr(launcher, "_CHROME_INSTALL_CANDIDATES", [str(candidate)])
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert launcher._resolve_chrome_executable() == str(candidate)


def test_resolve_chrome_finds_local_appdata_per_user_install(tmp_path, monkeypatch):
    local_appdata = tmp_path / "LocalAppData"
    candidate = local_appdata / "Google" / "Chrome" / "Application" / "chrome.exe"
    candidate.parent.mkdir(parents=True)
    candidate.write_text("fake")

    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path="", default_browser="chrome"))
    monkeypatch.setattr(launcher, "_CHROME_INSTALL_CANDIDATES", [])  # no Program Files match
    monkeypatch.setenv("LOCALAPPDATA", str(local_appdata))

    assert launcher._resolve_chrome_executable() == str(candidate)


def test_resolve_chrome_falls_back_to_bare_name_when_nothing_is_found(monkeypatch):
    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path="", default_browser="chrome"))
    monkeypatch.setattr(launcher, "_CHROME_INSTALL_CANDIDATES", [])
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert launcher._resolve_chrome_executable() == "chrome"


def test_chrome_argv_wraps_resolved_executable_in_a_single_element_list(monkeypatch):
    monkeypatch.setattr(launcher, "_resolve_chrome_executable", lambda: r"C:\some\chrome.exe")
    assert launcher._chrome_argv() == [r"C:\some\chrome.exe"]


def test_open_application_chrome_uses_the_resolved_path_not_shell(tmp_path, monkeypatch):
    """End-to-end regression for the reported WinError 2: open_application
    must launch the RESOLVED absolute path, still with shell=False and a
    list argv -- never a bare 'chrome' string when a real path was found,
    and never a shell."""
    fake_chrome = tmp_path / "chrome.exe"
    fake_chrome.write_text("fake")
    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path=str(fake_chrome)))

    calls = []

    def fake_popen(argv, shell=False, **kwargs):
        calls.append((argv, shell))

        class _P:
            pass
        return _P()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    launcher.open_application("chrome")

    assert calls == [([str(fake_chrome)], False)]


def test_open_application_chrome_raises_launch_error_on_missing_executable(monkeypatch):
    """If subprocess still can't start the resolved/fallback executable
    (e.g. it genuinely isn't installed anywhere), open_application must
    still convert that into a clean LaunchError -- never an unhandled
    WinError bubbling out of the voice pipeline."""
    monkeypatch.setattr(launcher, "settings", _settings_with(chrome_path="", default_browser="chrome"))
    monkeypatch.setattr(launcher, "_CHROME_INSTALL_CANDIDATES", [])
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    def raising_popen(argv, shell=False, **kwargs):
        raise FileNotFoundError(2, "The system cannot find the file specified")

    monkeypatch.setattr(launcher.subprocess, "Popen", raising_popen)

    with pytest.raises(launcher.LaunchError):
        launcher.open_application("chrome")


# --------------------------- natural-language tolerance (post-Phase-5 NLU patch) ---------------------------
#
# Real-world use showed CYBER often said "I didn't understand that
# command" for simple, natural phrasings ("Please open Chrome", "Launch
# Chrome", "Start Chrome"). commands.py's normalize() now strips a fixed
# set of politeness filler phrases and turns stray punctuation into
# spaces (instead of deleting it, which used to glue words together);
# the "open X" commands additionally accept "launch"/"start" as
# interchangeable trigger verbs and an optional "up". None of this
# introduces fuzzy/typo matching of app names -- every target word is
# still matched exactly -- and no LLM is involved anywhere in this path.

def test_normalize_strips_common_filler_phrases():
    assert normalize("please open chrome") == "open chrome"
    assert normalize("Can you open Chrome") == "open chrome"
    assert normalize("Could you open Chrome") == "open chrome"
    assert normalize("would you open chrome") == "open chrome"
    assert normalize("could you please launch chrome") == "launch chrome"


def test_normalize_turns_stray_punctuation_into_spaces_not_glue():
    """Regression guard: punctuation must never delete into nothing and
    accidentally weld two words into one unmatchable token."""
    assert normalize("open,chrome") == "open chrome"
    assert normalize("open;chrome") == "open chrome"
    assert normalize("Open Chrome!!") == "open chrome"


def test_normalize_still_collapses_contractions_without_a_space():
    """Apostrophes are the one exception -- they must still delete
    outright (not become a space) so contractions stay one word, e.g.
    "what's" -> "whats", matching the existing tell_time pattern."""
    assert normalize("What's the time") == "whats the time"
    assert normalize("what's the time") == "whats the time"


def test_normalize_does_not_collapse_preexisting_whitespace_runs():
    """Must not regress the original whitespace-preserving behavior
    tests/test_phase4.py already relies on."""
    assert normalize("OPEN   YOUTUBE") == "open   youtube"


NATURAL_LANGUAGE_VARIATIONS = [
    ("Open Chrome", "open_chrome"),
    ("Please open Chrome", "open_chrome"),
    ("Can you open Chrome", "open_chrome"),
    ("Could you open Chrome", "open_chrome"),
    ("Would you open Chrome", "open_chrome"),
    ("Launch Chrome", "open_chrome"),
    ("Start Chrome", "open_chrome"),
    ("Open Google Chrome", "open_chrome"),
    ("Open up Chrome", "open_chrome"),
    ("Open the Chrome browser", "open_chrome"),
    ("Can you please launch Chrome", "open_chrome"),
    ("Launch Notepad", "open_notepad"),
    ("Start Notepad", "open_notepad"),
    ("Could you open Notepad", "open_notepad"),
    ("please launch calculator", "open_calculator"),
    ("start the calculator", "open_calculator"),
    ("can you start the terminal", "open_terminal"),
    ("launch windows terminal", "open_terminal"),
    ("could you open settings", "open_settings"),
    ("start settings", "open_settings"),
    ("launch vs code", "open_vscode"),
    ("start visual studio code", "open_vscode"),
    ("please open vscode", "open_vscode"),
    ("please open youtube", "open_youtube"),
    ("launch youtube", "open_youtube"),
    ("can you open my downloads folder", "open_downloads"),
    ("start file explorer", "open_file_explorer"),
    ("launch the file explorer", "open_file_explorer"),
]


@pytest.mark.parametrize("transcript,expected_name", NATURAL_LANGUAGE_VARIATIONS)
def test_natural_language_variation_matches_expected_command(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"expected {expected_name!r} to match {transcript!r}"
    assert command.name == expected_name
    assert match is not None


def test_natural_language_variation_actually_executes_the_right_app():
    """End-to-end: a polite/synonym phrasing must reach the SAME
    allowlisted app key as the plain "open X" phrasing -- confirms the
    tolerance is purely about recognizing the command, not a new/looser
    execution path."""
    ctx = FakeContext()
    result = execute_command("Can you please launch Chrome", context=ctx)
    assert result.ok is True
    assert result.response == "Opening Chrome."
    assert ctx.opened_apps == ["chrome"]


@pytest.mark.parametrize(
    "transcript",
    [
        "please",
        "could you",
        "can you help me",
        "please turn on the lights",
        "could you please shut down the computer",
        "can you delete all my files",
        "would you format the drive",
        "launch a virus",
    ],
)
def test_natural_language_tolerance_does_not_widen_what_can_match(transcript):
    """The verb/filler tolerance must not turn into unrestricted fuzzy
    matching: politely-phrased unknown or dangerous-sounding requests
    still match nothing and still get "didn't understand", not a
    guessed/executed command."""
    command, match = find_command(transcript)
    assert command is None
    assert match is None


def test_natural_language_tolerance_still_matches_open_chrome_before_generic_url():
    """'launch chrome' must still resolve to the specific open_chrome
    command, never the generic open_url pattern (which now also accepts
    launch/start) -- registry order still wins."""
    command, _ = find_command("launch chrome")
    assert command.name == "open_chrome"


def test_generic_open_url_also_accepts_launch_and_start_verbs():
    ctx = FakeContext()
    result = execute_command("launch wikipedia.org", context=ctx)
    assert result.ok is True
    assert ctx.opened_urls == ["wikipedia.org"]


# --------------------------- Hinglish / Punjabi tolerance (further NLU patch) ---------------------------
#
# Real-hardware testing found Whisper sometimes mis-transcribes Punjabi/
# Hinglish speech in ways that don't match anything, giving "No command
# matched" even for simple requests. commands.py's open_* patterns now
# also accept Punjabi/Hindi object-first phrasing ("Chrome kholo",
# "Chrome open karo", "Chrome chalao", "Chrome khol de", optionally with
# the "nu" object marker) via a small, fixed, shared suffix alternation
# (_HINGLISH_OPEN_SUFFIX) -- not fuzzy/typo matching, and the target
# word itself is still matched exactly. tell_time additionally accepts
# "Time dass" / "Time ki aa". system_status and battery_status needed
# no code change (already substring-matched regardless of trailing
# words) -- verified directly below.

HINGLISH_APP_VARIATIONS = [
    ("Chrome kholo", "open_chrome"),
    ("chrome kholo", "open_chrome"),
    ("Chrome open karo", "open_chrome"),
    ("Chrome chalao", "open_chrome"),
    ("Chrome khol de", "open_chrome"),
    ("Chrome khol", "open_chrome"),
    ("YouTube kholo", "open_youtube"),
    ("Calculator kholo", "open_calculator"),
    ("Downloads kholo", "open_downloads"),
    ("VS Code kholo", "open_vscode"),
    ("Notepad kholo", "open_notepad"),
    ("Terminal kholo", "open_terminal"),
    ("Settings kholo", "open_settings"),
    ("Explorer kholo", "open_file_explorer"),
]

HINGLISH_MIXED_VARIATIONS = [
    ("Please Chrome kholo", "open_chrome"),
    ("Cyber, Chrome open karo", "open_chrome"),
    ("Chrome nu open karo", "open_chrome"),
    ("Chrome nu kholo", "open_chrome"),
]

HINGLISH_TIME_STATUS_VARIATIONS = [
    ("Time dass", "tell_time"),
    ("time dass", "tell_time"),
    ("Time ki aa", "tell_time"),
    ("System status dass", "system_status"),
    ("Battery kinne percent aa", "battery_status"),
]


@pytest.mark.parametrize("transcript,expected_name", HINGLISH_APP_VARIATIONS)
def test_hinglish_app_variation_matches_expected_command(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"expected {expected_name!r} to match {transcript!r}"
    assert command.name == expected_name
    assert match is not None


@pytest.mark.parametrize("transcript,expected_name", HINGLISH_MIXED_VARIATIONS)
def test_mixed_hinglish_english_variation_matches_expected_command(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"expected {expected_name!r} to match {transcript!r}"
    assert command.name == expected_name


@pytest.mark.parametrize("transcript,expected_name", HINGLISH_TIME_STATUS_VARIATIONS)
def test_hinglish_time_and_status_variation_matches_expected_command(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"expected {expected_name!r} to match {transcript!r}"
    assert command.name == expected_name


def test_hinglish_system_status_dass_already_matches_unchanged_pattern():
    """system_status's regex was NOT changed for this patch -- .search()
    already matches "system status" as a substring regardless of
    trailing words. This test guards against that pattern ever becoming
    anchored/stricter in a way that would silently break this phrase."""
    command, _ = find_command("System status dass")
    assert command is not None
    assert command.name == "system_status"


def test_hinglish_battery_kinne_percent_aa_already_matches_unchanged_pattern():
    """Same guard as above for battery_status -- its trailing group was
    already optional, so "Battery kinne percent aa" matched via the bare
    "battery" substring before this patch touched anything."""
    command, _ = find_command("Battery kinne percent aa")
    assert command is not None
    assert command.name == "battery_status"


def test_hinglish_variation_actually_executes_the_right_app():
    """End-to-end: a Hinglish phrasing must reach the SAME allowlisted
    app key as the plain English phrasing -- same execution path, only
    the recognized phrasing widened."""
    ctx = FakeContext()
    result = execute_command("Chrome kholo", context=ctx)
    assert result.ok is True
    assert result.response == "Opening Chrome."
    assert ctx.opened_apps == ["chrome"]

    ctx2 = FakeContext()
    result2 = execute_command("Chrome nu open karo", context=ctx2)
    assert result2.ok is True
    assert ctx2.opened_apps == ["chrome"]


def test_hinglish_time_and_battery_handlers_execute_correctly():
    ctx = FakeContext(now_value=_dt.datetime(2026, 1, 1, 9, 5))
    result = execute_command("Time dass", context=ctx)
    assert result.ok is True
    assert result.response == "It's 9:05 AM."

    ctx2 = FakeContext(status={"battery": {"percent": 55.0, "plugged_in": True}})
    result2 = execute_command("Battery kinne percent aa", context=ctx2)
    assert result2.ok is True
    assert "55 percent" in result2.response


@pytest.mark.parametrize(
    "transcript",
    [
        # Ordinary Punjabi/Hinglish sentences that happen to mention an
        # app name or a generic verb, but with no recognized trigger
        # word immediately adjacent to the target -- these must NOT be
        # mistaken for a command. This is the core safety requirement:
        # the tolerance must not turn into unrestricted fuzzy matching.
        "Chrome de baare gal karo",       # "talk about Chrome"
        "main chrome use karda haan",     # "I use chrome"
        "mainu chrome pasand hai",        # "I like chrome"
        "karo kuch vi",                   # "do something" (bare verb, no target)
        "aaj mausam kinna vadiya hai",    # "the weather is nice today" (unrelated "kinna")
        "chrome bahut vadiya app hai",    # "chrome is a very good app"
        "kal chrome kholna reminder karo",  # target and verb present but NOT adjacent
    ],
)
def test_hinglish_tolerance_does_not_widen_what_can_match(transcript):
    """The core safety requirement: ordinary Punjabi speech that merely
    mentions an app name, or uses a generic verb with no adjacent
    target, must still match nothing and still fall through to "I
    didn't understand that command" -- never guessed/executed."""
    command, match = find_command(transcript)
    assert command is None
    assert match is None


def test_hinglish_open_karo_requires_the_word_open_not_bare_karo():
    """'karo' alone (a generic "do") must not trigger an app open --
    only the specific compound "open karo" does. This keeps the Hinglish
    branch precise rather than treating a generic verb as a trigger."""
    command, match = find_command("Chrome karo")
    assert command is None
    assert match is None


def test_hinglish_tolerance_still_resolves_open_chrome_before_generic_url():
    """'Chrome kholo' must still resolve to the specific open_chrome
    command, not accidentally fall through to a different/generic
    command -- registry order and target-specificity still apply."""
    command, _ = find_command("Chrome kholo")
    assert command.name == "open_chrome"
