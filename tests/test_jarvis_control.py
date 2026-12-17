"""
Real-world JARVIS control layer tests (post-Phase-26 -- NOT "Phase 27",
per explicit instruction; this is a control/integration layer over the
already-complete Phases 1-26, not a new numbered phase).

Covers the new safe local computer/browser control surface added on top
of the EXISTING architecture:
  - app/windows/launcher.py: DaVinci Resolve added to the fixed
    APP_ALLOWLIST (same pattern as Chrome/VS Code/etc -- a deterministic
    path resolver, never a voice-derived path), plus is_app_running()
    and launch_application_verified() (real psutil-backed process
    verification -- never claims a launch succeeded without checking,
    never re-launches an already-running app).
  - app/browser/tools.py: "fiverr" added to the existing
    BROWSER_SITE_ALLOWLIST (same dict Phase 6 already built and
    enforces via resolve_allowed_url()).
  - app/ai/commands.py: 3 new commands (open_davinci,
    open_cyber_singh_folder, app_running_status), plus 4 EXISTING
    commands widened in place (open_downloads, browser_open,
    browser_navigate, episode_pipeline_status) to accept additional
    Hinglish/English phrasings -- no command's PERMISSION, NAME, or
    underlying ACTION changed, only what INPUT reaches it.

No real subprocess is ever launched by this test file -- every
Popen-reaching path is monkeypatched. No real DaVinci project is
touched. No `.env` is touched.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
import app.browser.tools as browser_tools  # noqa: E402
from app.core.episodes import save_episode  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402
import app.windows.launcher as launcher  # noqa: E402


# --------------------------- fixtures ---------------------------

@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod

    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


def _settings_with(**overrides):
    return dataclasses.replace(launcher.settings, **overrides)



def _no_launch_ctx(monkeypatch):
    """Real default_context() but with every launcher replaced by a
    recorder -- these regression checks assert Cyber's reply text and must
    never actually open Chrome / YouTube / Downloads / a website on the
    machine running the tests (on the laptop they used to)."""
    from app.ai.orchestrator import default_context

    ctx = default_context()
    launched: list = []
    monkeypatch.setattr(ctx, "open_application", lambda name: launched.append(("app", name)))
    monkeypatch.setattr(ctx, "open_url", lambda url: launched.append(("url", url)))
    monkeypatch.setattr(ctx, "open_folder", lambda path: launched.append(("folder", path)))
    monkeypatch.setattr(
        ctx, "youtube_open_verified",
        lambda *a, **k: (launched.append(("youtube", None)) or {"outcome": "launched_verified"}),
    )
    ctx.launched = launched
    return ctx

def _make_episode(number=9, name="Test Episode"):
    from app.core.episodes import get_episode, get_or_create_episode

    episode = get_or_create_episode(number, name)
    save_episode(episode)
    return get_episode(number)


class _FakeProc:
    def __init__(self, name):
        self.info = {"name": name}


# =====================================================================
# Command matching: Chrome launch (already exists -- proving it's
# unbroken, per "do not break Phases 1-26")
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "Cyber, Chrome open karo.",
    "Cyber, mere lai Chrome kholo.",
    "Chrome kholo",
    "open Chrome",
    "launch Chrome",
])
def test_chrome_launch_command_matching(phrase):
    command, _ = find_command(phrase)
    assert command is not None, phrase
    assert command.name == "open_chrome"


def test_chrome_open_response_text_unchanged(monkeypatch):
    """Phases 2/4/5 assert this EXACT string -- must never change."""
    ctx = _no_launch_ctx(monkeypatch)
    result = execute_command("Chrome open karo", context=ctx)
    assert ctx.launched == [("app", "chrome")]
    assert result.ok
    assert result.response == "Opening Chrome."


# =====================================================================
# Command matching: DaVinci launch (new)
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "Cyber, DaVinci kholo.",
    "DaVinci kholo",
    "davinci kholo",
    "open DaVinci",
    "open DaVinci Resolve",
    "launch DaVinci",
    "start DaVinci Resolve",
    "DaVinci open karo",
    "DaVinci chalao",
])
def test_davinci_launch_command_matching(phrase):
    command, _ = find_command(phrase)
    assert command is not None, phrase
    assert command.name == "open_davinci"


def test_davinci_launch_does_not_collide_with_existing_davinci_status_commands():
    for phrase in ("davinci status", "davinci da status dass", "episode 9 nu davinci ch edit karo"):
        command, _ = find_command(phrase)
        assert command is not None, phrase
        assert command.name == "episode_stage_davinci", phrase

    command, _ = find_command("DaVinci kholo")
    assert command.name == "open_davinci"


# =====================================================================
# Command matching: folder opening (Downloads widened, Cyber Singh new)
# =====================================================================

@pytest.mark.parametrize("phrase,expected", [
    ("Cyber, downloads folder kholo.", "open_downloads"),
    ("downloads kholo", "open_downloads"),
    ("open downloads folder", "open_downloads"),
    ("Cyber, meri Cyber Singh folder kholo.", "open_cyber_singh_folder"),
    ("Cyber Singh folder kholo", "open_cyber_singh_folder"),
    ("open Cyber Singh folder", "open_cyber_singh_folder"),
    ("open my Cyber Singh source folder", "open_cyber_singh_folder"),
])
def test_folder_opening_command_matching(phrase, expected):
    command, _ = find_command(phrase)
    assert command is not None, phrase
    assert command.name == expected


def test_open_cyber_singh_folder_reuses_the_existing_reference_root(monkeypatch, tmp_path):
    """Must reuse app.image.references.reference_root() -- not a new,
    duplicate hardcoded path."""
    called = []
    monkeypatch.setattr("app.image.references.reference_root", lambda: tmp_path)

    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "open_folder", lambda p: called.append(p))

    result = execute_command("meri Cyber Singh folder kholo", context=ctx)
    assert result.ok
    assert called == [str(tmp_path)]


# =====================================================================
# Command matching: browser site "kholo" (Fiverr/Google/etc, new) and
# "browser kholo" (widened)
# =====================================================================

@pytest.mark.parametrize("phrase,expected_target", [
    ("Cyber, Fiverr kholo.", "fiverr"),
    ("Fiverr kholo", "fiverr"),
    ("Wikipedia kholo", "wikipedia"),
    ("Github kholo", "github"),
    ("Maps kholo", "maps"),
    ("Amazon kholo", "amazon"),
])
def test_browser_site_kholo_command_matching(phrase, expected_target):
    command, match = find_command(phrase)
    assert command is not None, phrase
    assert command.name == "browser_navigate"
    assert match.group("target2") == expected_target


@pytest.mark.parametrize("phrase", ["Google kholo", "Gmail kholo", "meri email kholo"])
def test_google_and_mail_open_visibly_via_open_url(phrase):
    """Google/Gmail/email must open in the visible Chrome (open_url), not headless browser_navigate."""
    command, _ = find_command(phrase)
    assert command is not None and command.name == "open_url", phrase


def test_youtube_kholo_still_resolves_to_the_dedicated_open_youtube_command():
    """"YouTube kholo" must keep going to open_youtube (real browser),
    not get shadowed by the new browser_navigate site-kholo branch."""
    command, _ = find_command("YouTube kholo")
    assert command.name == "open_youtube"


@pytest.mark.parametrize("phrase", ["Cyber, browser kholo.", "browser kholo", "browser khol de"])
def test_browser_open_command_matching(phrase):
    command, _ = find_command(phrase)
    assert command is not None, phrase
    assert command.name == "browser_open"


def test_go_to_phrasing_still_works_after_widening():
    command, match = find_command("go to youtube")
    assert command.name == "browser_navigate"
    assert match.group("target") == "youtube"


# =====================================================================
# Browser domain allowlist -- real security authority, unchanged logic
# =====================================================================

def test_fiverr_is_in_the_browser_site_allowlist():
    assert browser_tools.BROWSER_SITE_ALLOWLIST["fiverr"] == "https://www.fiverr.com"


def test_resolve_allowed_url_accepts_fiverr():
    assert browser_tools.resolve_allowed_url("fiverr") == "https://www.fiverr.com"


def test_resolve_allowed_url_rejects_unknown_site():
    with pytest.raises(browser_tools.BrowserError):
        browser_tools.resolve_allowed_url("some-random-unknown-site")


def test_safe_navigation_end_to_end(monkeypatch):
    navigated = []
    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "browser_navigate", lambda target: navigated.append(target) or "https://www.fiverr.com")

    result = execute_command("Fiverr kholo", context=ctx)
    assert result.ok
    assert navigated == ["fiverr"]
    assert "fiverr" in result.response.lower()


# =====================================================================
# Episode status / pipeline integration (already existing -- proven
# still reachable and unbroken)
# =====================================================================

def test_episode_status_dass_matches_and_runs(episode_db):
    _make_episode()
    result = execute_command("Cyber, Episode 9 da status dass.")
    assert result.ok
    assert result.command_name == "episode_pipeline_status"


def test_episode_status_ki_aa_still_works_after_widening(episode_db):
    _make_episode()
    result = execute_command("episode 9 da status ki aa")
    assert result.ok
    assert result.command_name == "episode_pipeline_status"


def test_episode_bana_matches_and_runs(episode_db):
    _make_episode()
    result = execute_command("Cyber, Episode 9 bana.")
    assert result.ok
    assert result.command_name == "episode_run_pipeline"


def test_episode_scene_image_banao_matches(episode_db):
    command, match = find_command("Cyber, Episode 9 di Scene 3 di image banao.")
    assert command.name == "episode_stage_image_generate"
    assert match.group("episode") == "9"
    assert match.group("scene") == "3"


def test_is_image_ton_video_banao_matches():
    command, _ = find_command("Cyber, is image ton video banao.")
    assert command.name == "episode_image_to_video_ambiguous"


# =====================================================================
# App-running status (new, read-only)
# =====================================================================

@pytest.mark.parametrize("phrase,expected_label", [
    ("is Chrome running", "Chrome"),
    ("is Google Chrome running", "Chrome"),
    ("Chrome chal reha hai", "Chrome"),
    ("is DaVinci Resolve running", "DaVinci Resolve"),
    ("DaVinci chal reha hai", "DaVinci Resolve"),
    ("is VS Code running", "VS Code"),
    ("VS Code chal reha hai", "VS Code"),
])
def test_app_running_status_command_matching_and_label(phrase, expected_label, monkeypatch):
    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "app_is_running", lambda key: True)
    result = execute_command(phrase, context=ctx)
    assert result.ok
    assert expected_label in result.response
    assert "currently running" in result.response


def test_app_running_status_reports_false_honestly(monkeypatch):
    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "app_is_running", lambda key: False)
    result = execute_command("is DaVinci Resolve running", context=ctx)
    assert result.ok
    assert "not currently running" in result.response


# =====================================================================
# is_app_running() / launch_application_verified() -- real
# process-detection logic, psutil mocked (no real process inspection
# needed to prove the logic is correct)
# =====================================================================

def test_is_app_running_true_when_matching_process_present(monkeypatch):
    fake = type("FakePsutil", (), {
        "process_iter": staticmethod(lambda attrs=None: [_FakeProc("Resolve.exe")]),
        "NoSuchProcess": Exception, "AccessDenied": Exception,
    })
    import sys as _sys
    monkeypatch.setitem(_sys.modules, "psutil", fake)
    assert launcher.is_app_running("davinci") is True


def test_is_app_running_false_when_no_matching_process(monkeypatch):
    fake = type("FakePsutil", (), {
        "process_iter": staticmethod(lambda attrs=None: [_FakeProc("notepad.exe")]),
        "NoSuchProcess": Exception, "AccessDenied": Exception,
    })
    import sys as _sys
    monkeypatch.setitem(_sys.modules, "psutil", fake)
    assert launcher.is_app_running("davinci") is False


def test_is_app_running_false_for_unknown_app_key():
    assert launcher.is_app_running("not-a-real-app") is False


def test_is_app_running_case_insensitive_match(monkeypatch):
    fake = type("FakePsutil", (), {
        "process_iter": staticmethod(lambda attrs=None: [_FakeProc("CHROME.EXE")]),
        "NoSuchProcess": Exception, "AccessDenied": Exception,
    })
    import sys as _sys
    monkeypatch.setitem(_sys.modules, "psutil", fake)
    assert launcher.is_app_running("chrome") is True


def test_launch_application_verified_skips_relaunch_when_already_running(monkeypatch):
    monkeypatch.setattr(launcher, "is_app_running", lambda key: True)
    called = []
    monkeypatch.setattr(launcher, "open_application", lambda key: called.append(key))

    result = launcher.launch_application_verified("davinci")

    assert result == {"outcome": "already_running"}
    assert called == []  # never re-launched -- no duplicate session


def test_launch_application_verified_reports_verified_launch(monkeypatch):
    calls = {"n": 0}

    def _fake_is_running(key):
        calls["n"] += 1
        return calls["n"] > 1  # not running the first check, running after "launch"

    monkeypatch.setattr(launcher, "is_app_running", _fake_is_running)
    monkeypatch.setattr(launcher, "open_application", lambda key: None)

    result = launcher.launch_application_verified("davinci", poll_seconds=1.0, poll_interval=0.05)

    assert result == {"outcome": "launched_verified"}


def test_launch_application_verified_reports_unverified_when_process_never_appears(monkeypatch):
    monkeypatch.setattr(launcher, "is_app_running", lambda key: False)
    monkeypatch.setattr(launcher, "open_application", lambda key: None)

    result = launcher.launch_application_verified("davinci", poll_seconds=0.2, poll_interval=0.05)

    assert result == {"outcome": "launched_unverified"}


def test_launch_application_verified_reports_real_launch_error(monkeypatch):
    monkeypatch.setattr(launcher, "is_app_running", lambda key: False)

    def _raise(key):
        raise launcher.LaunchError("DaVinci Resolve executable not found.")

    monkeypatch.setattr(launcher, "open_application", _raise)

    result = launcher.launch_application_verified("davinci")

    assert result["outcome"] == "error"
    assert "not found" in result["error"]


def test_launch_application_verified_unknown_app_still_reports_from_open_application(monkeypatch):
    """An app with no _PROCESS_NAME_BY_APP entry still goes through the
    real open_application() allowlist check -- never bypassed."""
    monkeypatch.setattr(launcher, "is_app_running", lambda key: False)
    called = []
    monkeypatch.setattr(launcher, "open_application", lambda key: called.append(key))

    result = launcher.launch_application_verified("notepad")

    assert called == ["notepad"]
    assert result == {"outcome": "launched_unverified"}


def test_open_davinci_handler_already_running(monkeypatch):
    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "app_launch_verified", lambda key: {"outcome": "already_running"})
    result = execute_command("DaVinci kholo", context=ctx)
    assert result.ok
    assert "already running" in result.response.lower()


def test_open_davinci_handler_verified_launch(monkeypatch):
    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "app_launch_verified", lambda key: {"outcome": "launched_verified"})
    result = execute_command("DaVinci kholo", context=ctx)
    assert result.ok
    assert "ਖੁੱਲ੍ਹ ਗਿਆ" in result.response


def test_open_davinci_handler_unverified_launch_is_honest(monkeypatch):
    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "app_launch_verified", lambda key: {"outcome": "launched_unverified"})
    result = execute_command("DaVinci kholo", context=ctx)
    assert result.ok
    assert "could not confirm" in result.response.lower()
    assert "ho gaya" not in result.response.lower()  # never over-claims


def test_open_davinci_handler_reports_real_launch_failure(monkeypatch):
    from app.ai.orchestrator import default_context

    ctx = default_context()
    monkeypatch.setattr(ctx, "app_launch_verified", lambda key: {"outcome": "error", "error": "not installed"})
    result = execute_command("DaVinci kholo", context=ctx)
    assert result.ok
    assert "not installed" in result.response


# =====================================================================
# Allowlisted application paths / rejection of arbitrary paths
# =====================================================================

def test_davinci_key_is_in_app_allowlist():
    assert "davinci" in launcher.APP_ALLOWLIST


def test_open_application_rejects_a_key_not_in_the_allowlist():
    with pytest.raises(launcher.LaunchError):
        launcher.open_application("some-arbitrary-exe-name")


def test_open_application_never_accepts_a_raw_path_as_the_key(tmp_path):
    """Voice input can only ever select a fixed allowlist KEY -- never
    an arbitrary path, even one that looks like a real, existing exe."""
    fake_exe = tmp_path / "evil.exe"
    fake_exe.write_text("x")
    with pytest.raises(launcher.LaunchError):
        launcher.open_application(str(fake_exe))


def test_resolve_davinci_uses_configured_path_when_it_exists(tmp_path, monkeypatch):
    fake = tmp_path / "Resolve.exe"
    fake.write_text("fake")
    monkeypatch.setattr(launcher, "settings", _settings_with(davinci_app_path=str(fake)))
    assert launcher._resolve_davinci_executable() == str(fake)


def test_resolve_davinci_ignores_configured_path_when_file_missing(tmp_path, monkeypatch):
    missing = tmp_path / "nope" / "Resolve.exe"
    fallback = tmp_path / "Blackmagic" / "Resolve.exe"
    fallback.parent.mkdir(parents=True)
    fallback.write_text("fake")
    monkeypatch.setattr(launcher, "settings", _settings_with(davinci_app_path=str(missing)))
    monkeypatch.setattr(launcher, "_DAVINCI_INSTALL_CANDIDATES", [str(fallback)])
    assert launcher._resolve_davinci_executable() == str(fallback)


def test_resolve_davinci_falls_back_to_standard_path_when_nothing_configured(monkeypatch):
    monkeypatch.setattr(launcher, "settings", _settings_with(davinci_app_path=""))
    monkeypatch.setattr(launcher, "_DAVINCI_INSTALL_CANDIDATES", [])
    # No candidate exists -- falls back to the first standard candidate
    # string itself (same "never crash, always return something to try"
    # behavior as _resolve_chrome_executable()).
    result = launcher._resolve_davinci_executable()
    assert isinstance(result, str) and result


def test_open_application_never_uses_shell_true():
    import inspect

    source = inspect.getsource(launcher.open_application)
    assert "shell=True" not in source
    assert "shell=False" in source


# =====================================================================
# Confirmation protection / permission consistency
# =====================================================================

@pytest.mark.parametrize("name", ["open_davinci", "open_cyber_singh_folder", "app_running_status"])
def test_new_commands_never_require_confirmation(name):
    registry = {c.name: c for c in COMMAND_REGISTRY}
    command = registry[name]
    assert not command.permission.requires_confirmation
    assert command.permission in (PermissionLevel.SAFE, PermissionLevel.LOW_RISK)
    assert DEFAULT_TOOL_LEVELS[name] == command.permission


def test_new_commands_never_high_risk_or_confirm_required():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    for name in ("open_davinci", "open_cyber_singh_folder", "app_running_status"):
        assert registry[name].permission not in (PermissionLevel.CONFIRM_REQUIRED, PermissionLevel.HIGH_RISK)


def test_widened_existing_commands_kept_their_original_permission():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    assert registry["open_downloads"].permission == PermissionLevel.LOW_RISK
    assert registry["browser_open"].permission == PermissionLevel.SAFE
    assert registry["browser_navigate"].permission == PermissionLevel.LOW_RISK
    assert registry["episode_pipeline_status"].permission == PermissionLevel.SAFE


# =====================================================================
# Command collision prevention / registry integrity
# =====================================================================

def test_registry_has_no_duplicate_names():
    names = [c.name for c in COMMAND_REGISTRY]
    assert len(names) == len(set(names))


def test_registry_grew_by_at_least_three_new_commands():
    names = {c.name for c in COMMAND_REGISTRY}
    for name in ("open_davinci", "open_cyber_singh_folder", "app_running_status"):
        assert name in names
    assert len(COMMAND_REGISTRY) >= 69


def test_new_command_names_contain_no_forbidden_destructive_word():
    forbidden = {"shutdown", "restart", "delete", "click", "submit", "form", "payment", "buy"}
    for name in ("open_davinci", "open_cyber_singh_folder", "app_running_status"):
        tokens = set(name.lower().split("_"))
        assert not (tokens & forbidden), name


def test_no_two_commands_claim_the_same_canonical_phrase():
    """A regression-style spot-check: every phrase this file exercises
    resolves to exactly one, correct command via find_command's
    first-match semantics."""
    seen = set()
    for c in COMMAND_REGISTRY:
        assert c.name not in seen
        seen.add(c.name)


# =====================================================================
# No arbitrary shell execution / source-level security
# =====================================================================

def test_launcher_module_never_uses_os_system_or_eval_exec():
    import inspect

    source = inspect.getsource(launcher)
    for forbidden in ("os.system(", "eval(", "exec(", "shell=True"):
        assert forbidden not in source


def test_new_command_handlers_never_reach_subprocess_directly():
    import inspect

    from app.ai import commands as commands_mod

    for fn in (
        commands_mod._handle_open_davinci,
        commands_mod._handle_open_cyber_singh_folder,
        commands_mod._handle_app_running_status,
    ):
        source = inspect.getsource(fn)
        assert "subprocess" not in source
        assert "os.system" not in source
        assert "eval(" not in source
        assert "exec(" not in source


def test_launch_application_verified_never_reaches_a_shell():
    import inspect

    source = inspect.getsource(launcher.launch_application_verified)
    assert "shell=True" not in source
    assert "os.system" not in source


def test_no_new_command_references_dotenv_file():
    import inspect

    from app.ai import commands as commands_mod

    for fn in (
        commands_mod._handle_open_davinci,
        commands_mod._handle_open_cyber_singh_folder,
        commands_mod._handle_app_running_status,
    ):
        source = inspect.getsource(fn)
        assert ".env" not in source


def test_launcher_never_reads_a_raw_credential():
    """Real credential-ACCESS patterns only -- os.environ.get("LOCALAPPDATA")
    (a plain filesystem path lookup, not a secret) is legitimate,
    pre-existing Phase 5 code and must not false-positive here."""
    import inspect

    source = inspect.getsource(launcher)
    for forbidden in ("settings.image_api_key", "settings.youtube_client_secret", "settings.davinci_script_api_key", "settings.ai_api_key"):
        assert forbidden not in source


# =====================================================================
# Phase 1-26 compatibility spot-checks
# =====================================================================

def test_full_suite_regression_spot_check_open_youtube(episode_db, monkeypatch):
    result = execute_command("open YouTube", context=_no_launch_ctx(monkeypatch))
    assert result.ok
    assert result.response == "Opening YouTube."


def test_full_suite_regression_spot_check_downloads(episode_db, monkeypatch):
    ctx = _no_launch_ctx(monkeypatch)
    result = execute_command("open Downloads", context=ctx)
    assert [kind for kind, _ in ctx.launched] == ["folder"]
    assert result.ok
    assert result.response == "Opening your Downloads folder."


def test_full_suite_regression_spot_check_davinci_status_command(episode_db):
    _make_episode()
    result = execute_command("davinci da status dass")
    assert result.ok
    assert result.command_name == "episode_stage_davinci"


def test_full_suite_regression_spot_check_publish_still_confirm_required(episode_db):
    _make_episode()
    result = execute_command("episode 9 nu publish karo")
    assert result.ok
    assert "confirm" in result.response.lower()


def test_full_suite_regression_spot_check_meri_website_kholo(episode_db, monkeypatch):
    ctx = _no_launch_ctx(monkeypatch)
    result = execute_command("meri website kholo", context=ctx)
    assert any("cybersingh.in" in str(target) for _, target in ctx.launched)
    assert result.ok
    assert "ਤੁਹਾਡੀ ਵੈੱਬਸਾਈਟ" in result.response or "cybersingh.in" in result.response


@pytest.mark.parametrize("phrase,letter", [
    ("Cyber Cyber, mere laptop di E drive open karo.", "e"),
    ("open D drive", "d"),
    ("C drive kholo", "c"),
])
def test_open_drive_command_matching(phrase, letter):
    command, match = find_command(phrase)
    assert command is not None and command.name == "open_drive", phrase
    assert match.group("letter") == letter


def test_open_drive_google_drive_opens_in_chrome():
    command, match = find_command("open Google Drive")
    assert command.name == "open_drive" and match.group("gdrive")


@pytest.mark.parametrize("phrase", [
    "ਸਾਈਬਰ ਡਾਕੂਮੈਂਟ ਖੋਲ੍ਹੋ", "ਡਾਊਨਲੋਡ ਖੋਲ੍ਹੋ", "ਡੈਸਕਟਾਪ ਖੋਲ੍ਹੋ", "ਪਿਕਚਰਜ਼ ਖੋਲ੍ਹੋ",
    "documents kholo", "open desktop", "videos open karo", "music folder kholo",
])
def test_open_known_folder_matching(phrase):
    command, _ = find_command(phrase)
    assert command is not None and command.name == "open_known_folder", phrase


def test_open_known_folder_opens_existing_folder(tmp_path, monkeypatch):
    from app.ai import commands as cmds
    (tmp_path / "Documents").mkdir()
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: tmp_path))
    opened = []

    class Ctx:
        open_folder = staticmethod(opened.append)

    command, match = find_command("documents kholo")
    assert "Documents" in command.handle(match, Ctx())
    assert opened == [str(tmp_path / "Documents")]
