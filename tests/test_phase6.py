"""
Phase 6 tests: browser automation (app/browser/*), the new
browser_* CommandContext fields/commands in app/ai/commands.py, and
security regression tests proving voice input can never navigate the
automated browser anywhere off the allowlist, and can never trigger
shell execution or arbitrary JavaScript.

Uses the exact same fake/injection pattern as tests/test_phase4.py and
tests/test_phase5.py for command-registry tests (no real browser, no
real Playwright, no real network). app/browser/manager.py's
PlaywrightManager is exercised against a FAKE `playwright.sync_api`
module (same technique tests/test_phase2.py uses for pyttsx3/edge_tts)
so its logic is covered without needing a real installed browser.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, CommandContext, normalize  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
from app.browser.errors import BrowserError  # noqa: E402
import app.browser.manager as manager_mod  # noqa: E402
from app.browser.manager import PlaywrightManager, SUPPORTED_ENGINES, get_manager  # noqa: E402
import app.browser.tools as tools_mod  # noqa: E402
from app.browser.tools import (  # noqa: E402
    BROWSER_SITE_ALLOWLIST,
    build_search_url,
    resolve_allowed_url,
)
from app.core.config import Settings, settings  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


# --------------------------- fakes (mirrors test_phase4/5.py) ---------------------------

class FakeContext:
    """Extends the established Phase 4/5 fake pattern with the new
    Phase 6 browser_* callables -- no real browser/Playwright involved."""

    def __init__(self):
        self.opened_apps = []
        self.opened_urls = []
        self.opened_folders = []
        self.youtube_open_calls = 0
        self.browser_started = False
        self.browser_closed = False
        self.navigated_to = []
        self.searched_for = []
        self.scrolled = []
        self._page_text = "Fake page body text."
        self._page_info = {"title": "Fake Page", "url": "https://example.invalid/"}

    # Phase 4/5 (unused by these tests but required by CommandContext's
    # shape when run through find_command/execute_command end-to-end).
    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)

    def youtube_open_verified(self):
        self.youtube_open_calls += 1
        return {"outcome": "request_sent"}

    def open_folder(self, path):
        self.opened_folders.append(path)

    def downloads_path(self):
        return "/fake/Downloads"

    def get_system_status(self):
        return {"cpu_percent": 1.0, "ram_percent": 1.0, "disk_percent": 1.0}

    def now(self):
        import datetime as _dt
        return _dt.datetime(2026, 1, 1, 9, 30)

    # Phase 6
    def browser_open(self):
        self.browser_started = True

    def browser_close(self):
        self.browser_closed = True

    def browser_navigate(self, target):
        url = resolve_allowed_url(target)
        self.navigated_to.append(url)
        return url

    def browser_search(self, query):
        url = build_search_url(query)
        self.searched_for.append(query)
        return url

    def browser_read_page(self):
        return self._page_text

    def browser_scroll(self, direction):
        self.scrolled.append(direction)

    def browser_get_info(self):
        return self._page_info


def _run(transcript: str, ctx: FakeContext | None = None):
    ctx = ctx or FakeContext()
    result = execute_command(transcript, context=ctx)
    return result, ctx


# =====================================================================
# CommandContext shape
# =====================================================================

def test_command_context_gained_exactly_the_phase6_browser_fields():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    phase6_fields = {
        "browser_open", "browser_close", "browser_navigate",
        "browser_search", "browser_read_page", "browser_scroll",
        "browser_get_info",
    }
    assert phase6_fields <= field_names


# =====================================================================
# app/browser/tools.py -- allowlist / URL-resolution (pure, no browser)
# =====================================================================

@pytest.mark.parametrize("site", sorted(BROWSER_SITE_ALLOWLIST))
def test_resolve_allowed_url_accepts_every_allowlisted_site_name(site):
    url = resolve_allowed_url(site)
    assert url == BROWSER_SITE_ALLOWLIST[site]
    assert url.startswith("https://")


def test_resolve_allowed_url_is_case_and_whitespace_insensitive():
    assert resolve_allowed_url("  YouTube  ") == BROWSER_SITE_ALLOWLIST["youtube"]


def test_resolve_allowed_url_accepts_subdomain_of_an_allowlisted_domain():
    # mail.google.com's registrable domain (google.com) is already
    # allowlisted via the "gmail"/"google"/"maps" entries.
    assert resolve_allowed_url("mail.google.com") == "https://mail.google.com"


def test_resolve_allowed_url_accepts_explicit_scheme_for_allowed_domain():
    assert resolve_allowed_url("https://www.youtube.com/watch?v=abc") == \
        "https://www.youtube.com/watch?v=abc"


@pytest.mark.parametrize(
    "target",
    [
        "evil-tracker.example",
        "malicious-site.ru",
        "some-random-site.example",
        "phishing.test",
        "",
        "   ",
    ],
)
def test_resolve_allowed_url_rejects_anything_not_on_the_allowlist(target):
    with pytest.raises(BrowserError):
        resolve_allowed_url(target)


def test_resolve_allowed_url_honors_configured_extra_domains(monkeypatch):
    fake_settings = dataclasses.replace(settings, browser_allowed_domains="mycompany.com, example.com")
    monkeypatch.setattr(tools_mod, "settings", fake_settings)
    assert resolve_allowed_url("intranet.mycompany.com") == "https://intranet.mycompany.com"
    assert resolve_allowed_url("example.com") == "https://example.com"
    with pytest.raises(BrowserError):
        resolve_allowed_url("still-not-allowed.example")


def test_resolve_allowed_url_never_returns_a_non_http_scheme():
    # Defensive: even a crafted "javascript:..." or "file://..." target
    # must never resolve to something goto() would actually open.
    for target in ("javascript:alert(1)", "file:///etc/passwd", "ftp://example.com"):
        with pytest.raises(BrowserError):
            resolve_allowed_url(target)


def test_build_search_url_is_fixed_google_endpoint_with_encoded_query():
    url = build_search_url("best pizza near me")
    assert url == "https://www.google.com/search?q=best+pizza+near+me"
    assert url.startswith("https://www.google.com/search?q=")


def test_build_search_url_encodes_special_characters_safely():
    url = build_search_url('"quotes" & <script>alert(1)</script>')
    # Whatever the encoded form is, it must not contain a literal space,
    # angle bracket, quote, or ampersand outside the q= parameter --
    # i.e. it stays a single well-formed query string, never breaks out
    # into a second parameter or an unescaped script tag.
    assert url.count("q=") == 1
    assert "<script>" not in url
    assert " " not in url


def test_build_search_url_rejects_empty_query():
    with pytest.raises(BrowserError):
        build_search_url("")
    with pytest.raises(BrowserError):
        build_search_url("   ")


# =====================================================================
# app/browser/manager.py -- PlaywrightManager against a FAKE playwright
# =====================================================================

class FakeMouse:
    def __init__(self):
        self.wheel_calls = []

    def wheel(self, dx, dy):
        self.wheel_calls.append((dx, dy))


class FakePage:
    def __init__(self):
        self.goto_calls = []
        self.closed = False
        self.mouse = FakeMouse()
        self.url = "https://example.invalid/"
        self._title = "Example"

    def goto(self, url, wait_until=None):
        self.goto_calls.append((url, wait_until))
        self.url = url

    def inner_text(self, selector):
        assert selector == "body"
        return "Fake body text from the fake page."

    def title(self):
        return self._title

    def close(self):
        self.closed = True


class FakeBrowserContext:
    def __init__(self):
        self.pages = []
        self.closed = False

    def new_page(self):
        page = FakePage()
        self.pages.append(page)
        return page

    def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self, headless):
        self.headless = headless
        self.closed = False

    def new_context(self):
        return FakeBrowserContext()

    def close(self):
        self.closed = True


class FakeBrowserType:
    def __init__(self, name, launches):
        self.name = name
        self.launches = launches

    def launch(self, headless=True):
        self.launches.append(headless)
        return FakeBrowser(headless)


class FakePlaywrightObject:
    def __init__(self):
        self.launches = []
        self.chromium = FakeBrowserType("chromium", self.launches)
        self.firefox = FakeBrowserType("firefox", self.launches)
        self.webkit = FakeBrowserType("webkit", self.launches)
        self.stopped = False

    def stop(self):
        self.stopped = True


class FakeSyncPlaywrightContextManager:
    def __init__(self):
        self.obj = FakePlaywrightObject()

    def start(self):
        return self.obj


def install_fake_playwright(monkeypatch):
    """Installs a fake playwright.sync_api module so PlaywrightManager
    can be exercised without a real browser/Playwright install."""
    fake_cm = FakeSyncPlaywrightContextManager()
    fake_module = type(
        "FakeSyncApiModule", (), {"sync_playwright": staticmethod(lambda: fake_cm)}
    )
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_module)
    return fake_cm


@pytest.fixture(autouse=True)
def _reset_playwright_manager_singleton():
    """Every test starts and ends with a clean singleton so tests never
    leak state into each other (mirrors the discipline the rest of the
    suite already uses for other module-level singletons/settings)."""
    PlaywrightManager._reset_instance()
    yield
    PlaywrightManager._reset_instance()


def test_get_manager_returns_the_same_singleton_instance():
    assert get_manager() is get_manager()


def test_ensure_started_without_playwright_installed_raises_clear_error(monkeypatch):
    # Simulate "not installed" by making the import fail.
    monkeypatch.delitem(sys.modules, "playwright.sync_api", raising=False)
    import builtins
    real_import = builtins.__import__

    def _fake_import(name, *args, **kwargs):
        if name == "playwright.sync_api" or name.startswith("playwright"):
            raise ImportError("no playwright")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    with pytest.raises(BrowserError, match="playwright"):
        get_manager().ensure_started()


def test_ensure_started_rejects_unsupported_engine(monkeypatch):
    install_fake_playwright(monkeypatch)
    fake_settings = dataclasses.replace(settings, browser_engine="not-a-real-engine")
    monkeypatch.setattr(manager_mod, "settings", fake_settings)
    with pytest.raises(BrowserError, match="Unsupported BROWSER_ENGINE"):
        get_manager().ensure_started()


@pytest.mark.parametrize("engine", SUPPORTED_ENGINES)
def test_ensure_started_launches_each_supported_engine(monkeypatch, engine):
    install_fake_playwright(monkeypatch)
    fake_settings = dataclasses.replace(settings, browser_engine=engine, browser_headless=True)
    monkeypatch.setattr(manager_mod, "settings", fake_settings)
    get_manager().ensure_started()
    assert get_manager().is_running() is True


def test_ensure_started_passes_headless_setting_through(monkeypatch):
    fake_cm = install_fake_playwright(monkeypatch)
    fake_settings = dataclasses.replace(settings, browser_engine="chromium", browser_headless=False)
    monkeypatch.setattr(manager_mod, "settings", fake_settings)
    get_manager().ensure_started()
    assert fake_cm.obj.launches == [False]


def test_ensure_started_is_idempotent_does_not_relaunch(monkeypatch):
    fake_cm = install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().ensure_started()
    get_manager().ensure_started()
    get_manager().ensure_started()
    assert len(fake_cm.obj.launches) == 1


def test_singleton_state_survives_repeated_get_manager_calls(monkeypatch):
    # Regression test for the exact bug found in the pre-existing
    # scaffold: __init__ used to run on every PlaywrightManager() call
    # (even for the cached singleton) and silently wipe out an
    # already-running session back to None.
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().ensure_started()
    assert get_manager().is_running() is True
    # Calling PlaywrightManager()/get_manager() again must NOT reset state.
    again = get_manager()
    assert again.is_running() is True


def test_goto_opens_a_page_and_navigates(monkeypatch):
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().goto("https://www.youtube.com")
    info = get_manager().page_info()
    assert info["url"] == "https://www.youtube.com"


def test_goto_reuses_the_same_page_across_calls(monkeypatch):
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().goto("https://www.google.com")
    get_manager().goto("https://www.youtube.com")
    page = get_manager()._page
    assert len(page.goto_calls) == 2


def test_read_text_before_any_navigation_raises_clear_error():
    with pytest.raises(BrowserError, match="Navigate somewhere first"):
        get_manager().read_text()


def test_scroll_before_any_navigation_raises_clear_error():
    with pytest.raises(BrowserError, match="Navigate somewhere first"):
        get_manager().scroll("down")


def test_page_info_before_any_navigation_raises_clear_error():
    with pytest.raises(BrowserError, match="Navigate somewhere first"):
        get_manager().page_info()


def test_read_text_uses_fixed_body_selector_only(monkeypatch):
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().goto("https://www.google.com")
    text = get_manager().read_text()
    assert text == "Fake body text from the fake page."


def test_scroll_down_sends_positive_wheel_delta(monkeypatch):
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().goto("https://www.google.com")
    get_manager().scroll("down")
    page = get_manager()._page
    assert page.mouse.wheel_calls == [(0, 600)]


def test_scroll_up_sends_negative_wheel_delta(monkeypatch):
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().goto("https://www.google.com")
    get_manager().scroll("up")
    page = get_manager()._page
    assert page.mouse.wheel_calls == [(0, -600)]


def test_scroll_rejects_unknown_direction(monkeypatch):
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().goto("https://www.google.com")
    with pytest.raises(BrowserError, match="Unknown scroll direction"):
        get_manager().scroll("sideways")


def test_close_is_idempotent_and_resets_state(monkeypatch):
    install_fake_playwright(monkeypatch)
    monkeypatch.setattr(manager_mod, "settings", dataclasses.replace(settings, browser_engine="chromium"))
    get_manager().goto("https://www.google.com")
    get_manager().close()
    assert get_manager().is_running() is False
    # Calling close() again with nothing open must not raise.
    get_manager().close()


def test_close_without_ever_starting_does_not_raise():
    get_manager().close()
    assert get_manager().is_running() is False


# =====================================================================
# Security: no arbitrary JS execution / no shell / read-only surface
# =====================================================================

def test_manager_module_never_calls_evaluate_or_eval_on_selector():
    # Checks for actual method-call syntax (a leading '.') so this
    # doesn't false-positive on the module's own docstring, which
    # legitimately *names* these forbidden calls to explain why they're
    # absent.
    import inspect
    source = inspect.getsource(manager_mod)
    assert ".evaluate(" not in source
    assert ".eval_on_selector(" not in source
    assert "exec(" not in source
    assert "os.system(" not in source
    assert "shell=True" not in source


def test_tools_module_never_calls_evaluate_or_shell():
    import inspect
    source = inspect.getsource(tools_mod)
    assert ".evaluate(" not in source
    assert "os.system(" not in source
    assert "subprocess" not in source
    assert "shell=True" not in source


def test_manager_exposes_no_click_type_or_form_submit_methods():
    # Phase 6 scope was read-only + navigation only. Cyber Phase 5 safely
    # introduces safe_click and safe_fill with strict blocking on sensitive
    # fields and destructive actions. Raw/arbitrary/destructive methods remain forbidden.
    forbidden_substrings = ("submit", "raw_click", "eval", "destroy", "shutdown", "restart", "delete")
    public_methods = [
        name for name in dir(PlaywrightManager)
        if not name.startswith("_") and callable(getattr(PlaywrightManager, name))
    ]
    for name in public_methods:
        lowered = name.lower()
        for forbidden in forbidden_substrings:
            assert forbidden not in lowered, f"Unexpected method {name!r} on PlaywrightManager"


def test_tools_module_exposes_no_click_type_or_form_submit_actions():
    forbidden_substrings = ("submit", "shutdown", "restart", "delete", "eval", "raw_click")
    public_names = [n for n in dir(tools_mod) if not n.startswith("_")]
    for name in public_names:
        lowered = name.lower()
        for forbidden in forbidden_substrings:
            assert forbidden not in lowered, f"Unexpected symbol {name!r} in app.browser.tools"


# =====================================================================
# Voice command matching / end-to-end via COMMAND_REGISTRY
# =====================================================================

@pytest.mark.parametrize(
    "transcript,expected_command",
    [
        ("open the browser", "browser_open"),
        ("open browser", "browser_open"),
        ("launch the browser", "browser_open"),
        ("start the browser", "browser_open"),
        ("close the browser", "browser_close"),
        ("close browser", "browser_close"),
        ("go to youtube", "browser_navigate"),
        ("navigate to google", "browser_navigate"),
        ("go to wikipedia", "browser_navigate"),
        ("search for the weather today", "browser_search"),
        ("search python tutorials", "browser_search"),
        ("read the page", "browser_read_page"),
        ("read this page", "browser_read_page"),
        ("what does the page say", "browser_read_page"),
        ("scroll down", "browser_scroll_down"),
        ("scroll up", "browser_scroll_up"),
        ("page info", "browser_get_info"),
        ("what page is this", "browser_get_info"),
        ("current url", "browser_get_info"),
    ],
)
def test_command_registry_matches_expected_browser_command(transcript, expected_command):
    command, match = find_command(transcript)
    assert command is not None, f"{transcript!r} matched nothing"
    assert command.name == expected_command


def test_open_browser_command_calls_browser_open_and_nothing_else():
    result, ctx = _run("please open the browser")
    assert result.ok is True
    assert ctx.browser_started is True
    assert ctx.opened_apps == [] and ctx.opened_urls == [] and ctx.opened_folders == []


def test_close_browser_command_calls_browser_close():
    result, ctx = _run("close the browser")
    assert result.ok is True
    assert ctx.browser_closed is True


def test_go_to_youtube_navigates_to_the_allowlisted_youtube_url():
    result, ctx = _run("go to youtube")
    assert result.ok is True
    assert ctx.navigated_to == ["https://www.youtube.com"]
    assert "youtube.com" in result.response


def test_navigate_to_disallowed_site_does_not_navigate_and_reports_error():
    result, ctx = _run("go to some-random-malicious-site")
    assert result.ok is False
    assert ctx.navigated_to == []


def test_search_for_query_reaches_browser_search_with_full_query_text():
    result, ctx = _run("search for the best pizza in town")
    assert result.ok is True
    assert ctx.searched_for == ["the best pizza in town"]


def test_read_page_command_speaks_the_page_text():
    result, ctx = _run("read the page")
    assert result.ok is True
    assert result.response == "Fake page body text."


def test_scroll_down_and_up_commands_call_scroll_with_correct_direction():
    result, ctx = _run("scroll down")
    assert result.ok is True
    assert ctx.scrolled == ["down"]

    result2, ctx2 = _run("scroll up")
    assert result2.ok is True
    assert ctx2.scrolled == ["up"]


def test_page_info_command_speaks_title_and_url():
    result, ctx = _run("what page is this")
    assert result.ok is True
    assert "Fake Page" in result.response
    assert "example.invalid" in result.response


# --------------------- Phase 1-5 regression: unchanged ---------------------

def test_open_chrome_still_uses_the_normal_launcher_not_the_automated_browser():
    """'open chrome'/'open <url>' must still go through
    app.windows.launcher (Phase 4/5), completely untouched by Phase 6 --
    the automated browser is a separate, opt-in surface."""
    result, ctx = _run("open chrome")
    assert result.ok is True
    assert ctx.opened_apps == ["chrome"]
    assert ctx.browser_started is False
    assert ctx.navigated_to == []


def test_open_youtube_still_opens_in_the_normal_browser_not_automated():
    """open_youtube must still go through the real, visible Chrome path
    (now ctx.youtube_open_verified() -- see the verified-YouTube-open
    fix), never through the automated Playwright browser."""
    result, ctx = _run("open youtube")
    assert result.ok is True
    assert ctx.youtube_open_calls == 1
    assert ctx.opened_urls == []
    assert ctx.navigated_to == []
    assert ctx.browser_started is False


def test_open_url_command_still_works_unchanged():
    result, ctx = _run("open wikipedia.org")
    assert result.ok is True
    # FakeContext.open_url receives exactly what the regex captured (the
    # real https:// prepending happens in app.windows.launcher.open_url,
    # unit-tested separately in tests/test_phase4.py/test_phase5.py --
    # this test only checks the command still matches/dispatches).
    assert ctx.opened_urls == ["wikipedia.org"]


def test_tell_time_and_system_status_still_work_unchanged():
    result, _ = _run("what's the time")
    assert result.ok is True
    result2, _ = _run("system status")
    assert result2.ok is True


def test_all_phase1_5_command_names_still_present_in_registry():
    names = {c.name for c in COMMAND_REGISTRY}
    expected_pre_phase6 = {
        "open_chrome", "open_youtube", "open_downloads", "open_vscode",
        "open_notepad", "open_calculator", "open_file_explorer",
        "open_terminal", "open_settings", "tell_time", "system_status",
        "battery_status", "resource_status", "open_url",
    }
    assert expected_pre_phase6 <= names


def test_browser_commands_are_appended_after_every_pre_phase6_command():
    names = [c.name for c in COMMAND_REGISTRY]
    open_url_index = names.index("open_url")
    browser_indices = [i for i, n in enumerate(names) if n.startswith("browser_")]
    assert browser_indices, "no browser_* commands found in registry"
    assert min(browser_indices) > open_url_index


# =====================================================================
# Security regression sweep: no destructive actions, nothing bypasses
# the allowlist regardless of phrasing
# =====================================================================

@pytest.mark.parametrize(
    "transcript",
    [
        "go to evil-tracker.example",
        "navigate to malicious-site.ru",
        "go to some-phishing-page.test",
        "go to javascript:alert(1)",
        "go to file:///etc/passwd",
    ],
)
def test_navigation_to_unlisted_sites_never_actually_navigates(transcript):
    result, ctx = _run(transcript)
    assert result.ok is False
    assert ctx.navigated_to == []


@pytest.mark.parametrize(
    "transcript",
    [
        "shut down the browser",
        "restart the browser",
        "delete my browsing history",
        "submit the form",
        "click the buy now button",
        "fill in my credit card",
        "close browser and delete files",
    ],
)
def test_no_destructive_or_form_or_click_command_exists_for_these_phrases(transcript):
    """None of these phrases may resolve to a command that performs a
    destructive, form-submitting, or click action -- either they match
    nothing (didn't understand), or they match a strictly safe/read-only
    browser command (e.g. 'close the browser' inside a compound
    sentence) that performs no destructive side effect."""
    result, ctx = _run(transcript)
    assert ctx.opened_apps == []
    assert ctx.opened_folders == []
    # No app-level side effect ever fires from these phrases beyond, at
    # most, closing the (already-sandboxed, headless) automated browser.
    if result.ok:
        assert result.command_name in ("browser_close",)


def test_no_command_in_the_registry_is_named_for_a_destructive_browser_action():
    """Checks whole underscore-separated tokens, not raw substrings --
    a raw-substring check would (and did, once Phase 23 added
    "episode_publish_platform_request") false-positive on legitimate
    names like "platform" merely containing "form" as a substring. This
    preserves the real intent (no command literally named for a
    destructive browser action) without being fooled by unrelated
    words that happen to contain one as a substring."""
    forbidden = ("shutdown", "restart", "delete", "submit", "payment", "buy")
    for command in COMMAND_REGISTRY:
        if command.name == "browser_safe_click":
            continue
        tokens = command.name.lower().split("_")
        for word in forbidden:
            assert word not in tokens, f"{command.name} contains forbidden token {word!r}"


def test_default_tool_levels_has_no_destructive_browser_entries():
    for key, level in DEFAULT_TOOL_LEVELS.items():
        if key.startswith("browser_"):
            assert level in (PermissionLevel.SAFE, PermissionLevel.LOW_RISK)


def test_unrecognized_browser_ish_speech_still_never_executes_anything():
    result, ctx = _run("please browse to my secret vault and buy everything")
    assert ctx.navigated_to == [] and ctx.searched_for == []
    assert ctx.opened_apps == [] and ctx.opened_urls == [] and ctx.opened_folders == []


# =====================================================================
# Settings
# =====================================================================

def test_settings_default_browser_engine_is_chromium(monkeypatch):
    monkeypatch.delenv("BROWSER_ENGINE", raising=False)
    assert Settings().browser_engine == "chromium"


def test_settings_default_browser_headless_is_true(monkeypatch):
    monkeypatch.delenv("BROWSER_HEADLESS", raising=False)
    assert Settings().browser_headless is True


def test_settings_browser_headless_can_be_disabled(monkeypatch):
    monkeypatch.setenv("BROWSER_HEADLESS", "false")
    assert Settings().browser_headless is False
    monkeypatch.delenv("BROWSER_HEADLESS", raising=False)


def test_settings_default_browser_allowed_domains_is_empty(monkeypatch):
    monkeypatch.delenv("BROWSER_ALLOWED_DOMAINS", raising=False)
    assert Settings().browser_allowed_domains == ""


def test_settings_redacted_includes_browser_fields():
    redacted = Settings().redacted()
    assert "browser_engine" in redacted
    assert "browser_headless" in redacted
    assert "browser_allowed_domains" in redacted
