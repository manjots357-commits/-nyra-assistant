"""Tests for app/ai/gemini_agent.py -- every OS / winget / browser call is mocked."""

from __future__ import annotations

import types as pytypes
from pathlib import Path

import pytest

from app.ai import gemini_agent as ga
from app.security.confirmation import get_confirmation_store, reset_confirmation_store


@pytest.fixture(autouse=True)
def _sandbox(monkeypatch, tmp_path):
    reset_confirmation_store()
    monkeypatch.setattr(ga, "_HISTORY", [])  # agent chat memory must not leak between tests
    home = tmp_path / "home"
    for name in ("Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos"):
        (home / name).mkdir(parents=True)
    monkeypatch.setattr(ga, "_home", lambda: home)
    opened: list[str] = []
    popen: list[list[str]] = []
    runs: list[list[str]] = []
    monkeypatch.setattr(ga, "_startfile", lambda p: opened.append(p))
    monkeypatch.setattr(ga, "_popen", lambda argv, **kw: popen.append(list(argv)))

    def fake_run(argv, **kw):
        runs.append(list(argv))
        return pytypes.SimpleNamespace(returncode=0, stdout="Name Id Version\nVLC media player VideoLAN.VLC 3.0\n", stderr="")

    monkeypatch.setattr(ga, "_run", fake_run)
    monkeypatch.setattr(ga, "_spawn_background", lambda fn: fn())
    announced: list[str] = []
    monkeypatch.setattr(ga, "_announce", lambda t: announced.append(t))
    yield pytypes.SimpleNamespace(home=home, opened=opened, popen=popen, runs=runs, announced=announced)
    reset_confirmation_store()


def _confirm(yes: bool = True):
    from app.ai.orchestrator import resolve_pending_confirmation
    return resolve_pending_confirmation(yes)


# ---------------------------------------------------------------- paths
@pytest.mark.parametrize("text,expected", [("D", "D:\\"), ("d drive", "D:\\"), ("E:", "E:\\"), ("c drive", "C:\\")])
def test_resolve_location_drive_letters(text, expected):
    assert str(ga.resolve_location(text)) == expected


def test_resolve_location_known_folders(_sandbox):
    assert ga.resolve_location("Downloads") == _sandbox.home / "Downloads"
    assert ga.resolve_location("documents folder") == _sandbox.home / "Documents"
    assert ga.resolve_location("random words") is None


def test_search_path_finds_nested_and_skips_node_modules(tmp_path):
    (tmp_path / "a" / "node_modules" / "Invoices").mkdir(parents=True)
    (tmp_path / "a" / "b" / "Client Invoices").mkdir(parents=True)
    (tmp_path / "x" / "y" / "Invoices").mkdir(parents=True)
    found = ga.search_path("invoices", [tmp_path])
    assert found == tmp_path / "x" / "y" / "Invoices"  # exact name beats partial, node_modules skipped


def test_find_and_open_path_in_root(_sandbox, tmp_path):
    target = tmp_path / "Ddrive" / "Work" / "Projects"
    target.mkdir(parents=True)
    res = ga.find_and_open_path("projects", drive_or_root=str(tmp_path / "Ddrive"))
    assert res["ok"] and _sandbox.opened == [str(target)]


def test_find_and_open_known_folder_directly(_sandbox):
    res = ga.find_and_open_path("Downloads")
    assert res["ok"] and _sandbox.opened == [str(_sandbox.home / "Downloads")]


def test_find_and_open_path_not_found(_sandbox, tmp_path):
    res = ga.find_and_open_path("nothing-here-xyz", drive_or_root=str(tmp_path))
    assert not res["ok"] and _sandbox.opened == []


def test_list_directory(_sandbox):
    (_sandbox.home / "Documents" / "cv.pdf").write_text("x")
    res = ga.list_directory("Documents")
    assert res["ok"] and res["entries"] == ["cv.pdf"]
    assert not ga.list_directory("Z:\\nope\\nope")["ok"]


# ---------------------------------------------------------------- apps
def test_open_app_via_start_menu_shortcut(_sandbox, monkeypatch, tmp_path):
    sm = tmp_path / "StartMenu"
    (sm / "VideoLAN").mkdir(parents=True)
    (sm / "VideoLAN" / "VLC media player.lnk").write_text("")
    (sm / "VideoLAN" / "Uninstall VLC.lnk").write_text("")
    monkeypatch.setattr(ga, "_start_menu_dirs", lambda: [sm])
    res = ga.manage_application("open", "vlc")
    assert res["ok"] and _sandbox.opened == [str(sm / "VideoLAN" / "VLC media player.lnk")]


def test_open_app_not_installed(_sandbox, monkeypatch):
    monkeypatch.setattr(ga, "_start_menu_dirs", lambda: [])
    monkeypatch.setattr(ga, "_find_store_app", lambda n: None)
    monkeypatch.setattr(ga.shutil, "which", lambda n: None)
    assert not ga.manage_application("open", "nonexistentapp")["ok"]


def test_close_app_uses_alias_and_never_kills_protected(monkeypatch):
    killed = []

    class P:
        def __init__(self, pid, name):
            self.info = {"pid": pid, "name": name}

        def terminate(self):
            killed.append(self.info["name"])

    fake = pytypes.SimpleNamespace(
        process_iter=lambda attrs: [P(1, "WINWORD.EXE"), P(2, "svchost.exe"), P(3, "explorer.exe"), P(4, "chrome.exe")],
        NoSuchProcess=Exception, AccessDenied=Exception,
    )
    monkeypatch.setitem(__import__("sys").modules, "psutil", fake)
    assert ga.manage_application("close", "word")["ok"] and killed == ["WINWORD.EXE"]
    killed.clear()
    assert not ga.manage_application("close", "svchost")["ok"] and killed == []


def test_winget_install_requires_confirmation(_sandbox):
    res = ga.execute_tool("manage_application", {"action": "install", "app_name": "VideoLAN.VLC"})
    assert res["needs_confirmation"] and _sandbox.runs == []
    assert get_confirmation_store().get().command.name == "agent_manage_application"
    out = _confirm(True)
    assert out.ok
    assert _sandbox.runs == [["winget", "install", "--id", "VideoLAN.VLC", "-e", "--silent",
                              "--accept-package-agreements", "--accept-source-agreements"]]
    assert _sandbox.announced and "ਪੂਰੀ ਹੋ ਗਈ" in _sandbox.announced[0]


def test_winget_uninstall_cancel_runs_nothing(_sandbox):
    ga.execute_tool("manage_application", {"action": "uninstall", "app_name": "Zoom"})
    _confirm(False)
    assert _sandbox.runs == [] and get_confirmation_store().get() is None


def test_winget_search_runs_directly(_sandbox):
    res = ga.manage_application("search", "vlc")
    assert res["ok"] and _sandbox.runs[0][:3] == ["winget", "search", "vlc"]


# ---------------------------------------------------------------- files
def test_file_create_rename_copy_move(_sandbox):
    docs = _sandbox.home / "Documents"
    assert ga.file_operation("create_folder", "Reports", "Documents")["ok"]
    assert (docs / "Reports").is_dir()
    (docs / "a.txt").write_text("hi")
    assert ga.file_operation("rename", str(docs / "a.txt"), "b.txt")["ok"]
    assert (docs / "b.txt").exists() and not (docs / "a.txt").exists()
    assert ga.file_operation("copy", str(docs / "b.txt"), "Desktop")["ok"]
    assert (_sandbox.home / "Desktop" / "b.txt").exists()
    # move refuses to overwrite the existing Desktop copy
    assert not ga.file_operation("move", str(docs / "b.txt"), "Desktop")["ok"]
    assert ga.file_operation("move", str(docs / "b.txt"), str(docs / "Reports"))["ok"]
    assert (docs / "Reports" / "b.txt").exists()


def test_delete_requires_confirmation_and_uses_recycle_bin(_sandbox, monkeypatch):
    victim = _sandbox.home / "Desktop" / "old.txt"
    victim.write_text("x")
    recycled = []
    monkeypatch.setattr(ga, "_recycle_fn", lambda p: recycled.append(p))
    res = ga.execute_tool("file_operation", {"action": "delete", "source": str(victim)})
    assert res["needs_confirmation"] and recycled == []
    assert _confirm(True).ok and recycled == [victim]


def test_delete_cancelled(_sandbox, monkeypatch):
    victim = _sandbox.home / "Desktop" / "keep.txt"
    victim.write_text("x")
    recycled = []
    monkeypatch.setattr(ga, "_recycle_fn", lambda p: recycled.append(p))
    ga.execute_tool("file_operation", {"action": "delete", "source": str(victim)})
    _confirm(False)
    assert recycled == [] and victim.exists()


def test_protected_paths_refused(monkeypatch):
    monkeypatch.setattr(ga, "_recycle_fn", lambda p: pytest.fail("must not delete"))
    for p in ("C:\\Windows", "C:\\Program Files", "D:\\"):
        assert ga._protected(Path(p))
    if Path("C:\\Windows").exists():
        assert not ga.file_operation("delete", "C:\\Windows")["ok"]
    assert get_confirmation_store().get() is None


# ---------------------------------------------------------------- browser
def test_browser_control_urls(monkeypatch):
    from app.windows import launcher
    urls = []
    monkeypatch.setattr(launcher, "open_url", lambda u: urls.append(u))
    monkeypatch.setattr(ga, "_first_youtube_video", lambda q: "https://www.youtube.com/watch?v=abcdefghijk")
    assert ga.browser_control("open_website", "gmail")["ok"]
    assert ga.browser_control("open_website", "example.com")["ok"]
    assert ga.browser_control("google_search", "punjab weather")["ok"]
    assert ga.browser_control("youtube_search", "sidhu moose wala")["ok"]
    assert ga.browser_control("youtube_play", "sidhu moose wala")["ok"]
    assert urls == [
        "https://mail.google.com/", "https://example.com",
        "https://www.google.com/search?q=punjab+weather",
        "https://www.youtube.com/results?search_query=sidhu+moose+wala",
        "https://www.youtube.com/watch?v=abcdefghijk",
    ]


# ---------------------------------------------------------------- system
def test_system_volume_brightness_and_launchers(_sandbox, monkeypatch):
    from app.system import hardware
    monkeypatch.setattr(hardware, "change_volume", lambda d: 50 + d)
    monkeypatch.setattr(hardware, "set_volume", lambda p: p)
    monkeypatch.setattr(hardware, "change_brightness", lambda d: 40 + d)
    assert "60" in ga.system_control("volume_up")["message"]
    assert "30" in ga.system_control("volume_set", "30")["message"]
    assert "20" in ga.system_control("brightness_down", 20)["message"]
    assert ga.system_control("task_manager")["ok"] and _sandbox.opened == ["taskmgr.exe"]
    assert not ga.system_control("format_disk")["ok"]


def test_screenshot_saved(_sandbox, monkeypatch):
    import app.vision.capture as cap
    monkeypatch.setattr(cap, "capture_screen_jpeg", lambda monitor_index=0: b"jpg")
    res = ga.system_control("screenshot")
    assert res["ok"] and Path(res["path"]).read_bytes() == b"jpg"


def test_shutdown_requires_confirmation(_sandbox):
    res = ga.execute_tool("system_control", {"action": "shutdown"})
    assert res["needs_confirmation"] and _sandbox.popen == []
    assert _confirm(True).ok
    assert _sandbox.popen == [["shutdown", "/s", "/t", "10"]]


def test_unknown_tool_and_bad_args():
    assert not ga.execute_tool("format_c", {})["ok"]
    assert not ga.execute_tool("list_directory", {"bogus": 1})["ok"]


# ---------------------------------------------------------------- agent loop
class _FakeModels:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append((model, list(contents)))
        return self.responses.pop(0)


def _resp(calls=None, text=""):
    from google.genai import types as gt
    fcs = [pytypes.SimpleNamespace(name=n, args=a) for n, a in (calls or [])]
    content = gt.Content(role="model", parts=[gt.Part.from_function_call(name=n, args=a) for n, a in (calls or [])]
                         or [gt.Part.from_text(text=text or "x")])
    return pytypes.SimpleNamespace(function_calls=fcs or None, text=text,
                                   candidates=[pytypes.SimpleNamespace(content=content)])


def test_run_agent_multi_step(_sandbox):
    (_sandbox.home / "Documents" / "Taxes").mkdir()
    models = _FakeModels([
        _resp([("list_directory", {"path": "Documents"})]),
        _resp([("find_and_open_path", {"query": "Taxes", "drive_or_root": "Documents"})]),
        _resp(text="Taxes folder khol ditta."),
    ])
    reply = ga.run_agent("documents vich taxes wala folder kholo", client=pytypes.SimpleNamespace(models=models),
                         models=["fake-model"])
    assert reply.ok and reply.text == "Taxes folder khol ditta."
    assert [c[0] for c in reply.tool_calls] == ["list_directory", "find_and_open_path"]
    assert _sandbox.opened == [str(_sandbox.home / "Documents" / "Taxes")]
    assert len(models.calls) == 3


def test_run_agent_no_action_returns_none():
    models = _FakeModels([_resp(text="NO_ACTION")])
    assert ga.run_agent("ki haal aa", client=pytypes.SimpleNamespace(models=models), models=["m"]) is None


def test_run_agent_stops_at_confirmation(_sandbox):
    models = _FakeModels([_resp([("system_control", {"action": "restart"})])])
    reply = ga.run_agent("laptop restart karo", client=pytypes.SimpleNamespace(models=models), models=["m"])
    assert reply.needs_confirmation and "ਪੱਕਾ" in reply.text and _sandbox.popen == []


def test_run_agent_api_failure_returns_none():
    class Boom:
        def generate_content(self, **kw):
            raise RuntimeError("quota")

    assert ga.run_agent("D drive kholo", client=pytypes.SimpleNamespace(models=Boom()), models=["m"]) is None


def test_agent_disabled_under_pytest():
    assert ga.agent_enabled() is False
    assert ga.run_agent("D drive kholo") is None


# ---------------------------------------------------------------- orchestrator routing
def test_orchestrator_uses_agent_then_falls_back(monkeypatch):
    from app.ai import orchestrator
    monkeypatch.setattr(ga, "run_agent", lambda t: ga.AgentReply(
        ok=True, text="D drive khol ditti.", tool_calls=[("find_and_open_path", {"query": "D"}, {"ok": True})]))
    res = orchestrator.execute_command("D drive kholo")
    assert res.ok and res.command_name == "agent:find_and_open_path" and res.response == "D drive khol ditti."

    seen = []
    monkeypatch.setattr(ga, "run_agent", lambda t: seen.append(t) or None)
    res = orchestrator.execute_command("volume up")  # legacy fallback still works
    assert seen == ["volume up"] and res.command_name != "agent:"


def test_orchestrator_punjabi_yes_resolves_pending(_sandbox, monkeypatch):
    from app.ai import orchestrator
    monkeypatch.setattr(ga, "run_agent", lambda t: pytest.fail("agent must not run for yes/no"))
    ga.execute_tool("system_control", {"action": "restart"})
    res = orchestrator.execute_command("haan ji")
    assert res.ok and _sandbox.popen == [["shutdown", "/r", "/t", "10"]]
    ga.execute_tool("system_control", {"action": "shutdown"})
    orchestrator.execute_command("ਨਹੀਂ")
    assert _sandbox.popen == [["shutdown", "/r", "/t", "10"]] and get_confirmation_store().get() is None


def test_orchestrator_capability_intro_bypasses_agent(monkeypatch):
    from app.ai import orchestrator
    monkeypatch.setattr(ga, "run_agent", lambda t: pytest.fail("agent must not run"))
    res = orchestrator.execute_command("tusi mere layi ki kar sakde ho")
    assert res.ok and res.command_name == "capabilities_intro"


# ---- "D drive kholo" opens D:\ itself, never a 'data' folder -----------------

@pytest.fixture
def drives(monkeypatch):
    """Pretend C:, D:, E: exist; a fuzzy search would find D:\\data first."""
    real_exists = Path.exists
    present = {"C:\\", "D:\\", "E:\\", "D:\\data"}
    monkeypatch.setattr(Path, "exists", lambda self: str(self) in present or real_exists(self))
    monkeypatch.setattr(ga, "search_path", lambda q, roots, **kw: Path("D:\\data"))
    monkeypatch.setattr(ga, "_launch_focused", lambda launch, **focus: launch())


@pytest.mark.parametrize("text,letter", [
    ("D", "D"), ("D:", "D"), ("D:\\", "D"), ("D drive", "D"), ("D drive kholo", "D"),
    ("d drive open karo", "D"), ("D folder", "D"), ("ਡੀ ਡਰਾਈਵ", "D"), ("C drive kholo", "C"),
    ("E drive", "E"), ("mere laptop di E drive open karo.", "E"),
])
def test_drive_letter_detected(text, letter):
    assert ga.drive_letter_in(text) == letter


@pytest.mark.parametrize("text", ["data", "Downloads", "data folder kholo", "D drive vich data folder", "Desktop"])
def test_folder_names_are_not_drive_letters(text):
    assert ga.drive_letter_in(text) is None


@pytest.mark.parametrize("query,root,letter", [
    ("D", "D", "D"), ("D drive kholo", None, "D"), ("D drive", "D", "D"),
    ("", "E", "E"), ("C drive kholo", None, "C"), ("ਡੀ ਡਰਾਈਵ", None, "D"),
])
def test_find_and_open_path_drive_opens_drive_root_not_data(query, root, letter, drives, _sandbox):
    res = ga.find_and_open_path(query, root)
    assert res["ok"] and res["message"] == f"{letter} ਡਰਾਈਵ ਖੋਲ੍ਹ ਦਿੱਤੀ।"
    assert _sandbox.opened == [f"{letter}:\\"]
    assert "data" not in res["message"].lower()


def test_tool_call_with_drive_args_opens_d_root(drives, _sandbox):
    res = ga.execute_tool("find_and_open_path", {"query": "D", "drive_or_root": "D"})
    assert res["ok"] and res["message"] == "D ਡਰਾਈਵ ਖੋਲ੍ਹ ਦਿੱਤੀ।" and _sandbox.opened == ["D:\\"]


def test_missing_drive_says_so_in_gurmukhi(drives, _sandbox):
    res = ga.find_and_open_path("Z drive kholo")
    assert not res["ok"] and res["message"] == "Z ਡਰਾਈਵ laptop ਤੇ ਨਹੀਂ ਲੱਭੀ।" and _sandbox.opened == []


def test_named_folder_inside_drive_still_searched(drives, _sandbox):
    res = ga.find_and_open_path("data", "D")
    assert res["ok"] and _sandbox.opened == ["D:\\data"]


def test_open_drive_command_replies_in_gurmukhi(drives):
    from app.ai.orchestrator import find_command
    command, match = find_command("D drive kholo")
    opened: list[str] = []
    reply = command.handle(match, pytypes.SimpleNamespace(open_folder=opened.append))
    assert reply == "D ਡਰਾਈਵ ਖੋਲ੍ਹ ਦਿੱਤੀ।" and opened == ["D:\\"]
