"""'YOUTUBE BAND KRO' closes ONE website tab -- never chrome.exe, never Cyber's HUD."""
import types as pytypes

import pytest

from app.ai import gemini_agent as ga
from app.ai import os_router
from app.ai.conversation import ConversationIntent, classify_intent
from app.ai.orchestrator import execute_command
from app.windows import launcher

CHROME = "chrome.exe"
WINDOWS = [
    (1, CHROME, "Chrome_WidgetWin_1", "CYBER — AI Assistant - Google Chrome"),                 # HUD tab
    (2, CHROME, "Chrome_WidgetWin_1", "127.0.0.1:8756/ - Google Chrome"),      # HUD by address
    (3, CHROME, "Chrome_WidgetWin_1", "CYBER AI YouTube player - Google Chrome"),  # HUD mentioning YouTube
    (4, "notepad.exe", "Notepad", "youtube notes.txt - Notepad"),              # not a browser
    (5, CHROME, "Chrome_WidgetWin_1", "Lofi mix - YouTube - Google Chrome"),
    (6, CHROME, "Chrome_WidgetWin_1", "Facebook - Google Chrome"),
]
TITLES = {hwnd: title for hwnd, _p, _c, title in WINDOWS}


@pytest.fixture
def desktop(monkeypatch):
    """Fake Windows desktop: records Ctrl+W, fails loudly if Chrome is killed."""
    state = pytypes.SimpleNamespace(ctrl_w=[], focused=None, steal_focus_to=None)

    def _front(hwnd):
        state.focused = state.steal_focus_to or hwnd
        return True

    monkeypatch.setattr(launcher, "_FOREGROUND_ENABLED", True)
    monkeypatch.setattr(launcher, "_visible_windows", lambda: list(WINDOWS))
    monkeypatch.setattr(launcher, "bring_window_to_front", _front)
    monkeypatch.setattr(launcher, "_foreground_title", lambda: (state.focused, TITLES.get(state.focused, "")))
    monkeypatch.setattr(launcher, "_send_ctrl_w", lambda: state.ctrl_w.append(TITLES[state.focused]))
    monkeypatch.setattr(launcher, "close_application", lambda *a: pytest.fail("Chrome must not be killed"))
    monkeypatch.setattr(ga, "_close_app", lambda *a: pytest.fail("Chrome must not be killed"))
    ga.clear_history()
    yield state
    ga.clear_history()


# ---- detection -------------------------------------------------------------

@pytest.mark.parametrize("phrase,site", [
    ("YOUTUBE BAND KRO", "youtube"), ("YouTube band karo", "youtube"), ("Cyber, YouTube band karo.", "youtube"),
    ("Facebook band karo", "facebook"), ("close Instagram", "instagram"), ("ChatGPT band karo", "chatgpt"),
    ("Gmail band karo", "gmail"), ("ਯੂਟਿਊਬ ਬੰਦ ਕਰੋ", "youtube"), ("close youtube", "youtube"),
])
def test_website_close_phrases_detected(phrase, site):
    assert os_router.website_close_target(phrase) == site


@pytest.mark.parametrize("phrase", [
    "Chrome band karo", "close Chrome", "YouTube wala Chrome band karo", "youtube kholo",
    "youtube te song lagao", "email band karo", "recording band kar", "youtube band kar sakdi aa?",
])
def test_non_website_close_phrases_not_detected(phrase):
    assert os_router.website_close_target(phrase) is None


# ---- launcher: only the matching tab, never the HUD ---------------------------

def test_find_tabs_skips_cyber_hud_and_non_browsers(desktop):
    assert launcher.find_website_tab_windows("youtube") == [(5, "Lofi mix - YouTube - Google Chrome")]
    assert launcher.find_website_tab_windows("facebook") == [(6, "Facebook - Google Chrome")]
    assert launcher.find_website_tab_windows("cyber ai") == []


def test_close_website_tab_sends_ctrl_w_to_that_tab_only(desktop):
    assert launcher.close_website_tab("youtube") == "Lofi mix - YouTube - Google Chrome"
    assert desktop.ctrl_w == ["Lofi mix - YouTube - Google Chrome"]


def test_no_ctrl_w_when_hud_steals_focus(desktop):
    desktop.steal_focus_to = 1  # Cyber HUD jumps in front before the keystroke
    assert launcher.close_website_tab("youtube") is None
    assert desktop.ctrl_w == []


def test_no_matching_tab_does_nothing(desktop):
    assert launcher.close_website_tab("instagram") is None
    assert desktop.ctrl_w == []


# ---- voice path: before Gemini, never kills Chrome ------------------------------

@pytest.mark.parametrize("phrase,title,reply", [
    ("YOUTUBE BAND KRO", "Lofi mix - YouTube - Google Chrome", "YouTube ਟੈਬ ਬੰਦ ਕਰ ਦਿੱਤਾ।"),
    ("Facebook band karo", "Facebook - Google Chrome", "Facebook ਟੈਬ ਬੰਦ ਕਰ ਦਿੱਤਾ।"),
])
def test_voice_website_close_closes_tab_not_chrome(phrase, title, reply, desktop, monkeypatch):
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: pytest.fail("Gemini must not route this"))
    assert classify_intent(phrase) is ConversationIntent.COMMAND
    r = execute_command(phrase, speak=False)
    assert r.ok and r.command_name == "browser_close_website_tab"
    assert r.response == reply
    assert desktop.ctrl_w == [title]
    assert not any("CYBER — AI Assistant" in t or "8756" in t for t in desktop.ctrl_w)


def test_voice_close_with_no_open_tab_says_so_in_gurmukhi(desktop, monkeypatch):
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: pytest.fail("Gemini must not route this"))
    r = execute_command("Instagram band karo", speak=False)
    assert r.ok and "ਨਹੀਂ ਲੱਭਿਆ" in r.response and desktop.ctrl_w == []


def test_router_never_rewrites_website_close_to_close_chrome(monkeypatch):
    monkeypatch.setattr(os_router, "rewrite", lambda t: "close chrome")
    from app.ai.commands import COMMAND_REGISTRY
    assert os_router.route("yutub band kr", COMMAND_REGISTRY) == (None, None)


# ---- Gemini agent: manage_application(close, Chrome) for a website is blocked ----

class _ScriptedModels:
    def __init__(self, steps):
        self.steps = list(steps)

    def generate_content(self, model, contents, config):
        from google.genai import types as gt
        calls, text = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        parts = [gt.Part.from_function_call(name=n, args=a) for n, a in calls] or [gt.Part.from_text(text=text)]
        return pytypes.SimpleNamespace(
            function_calls=[pytypes.SimpleNamespace(name=n, args=a) for n, a in calls] or None, text=text,
            candidates=[pytypes.SimpleNamespace(content=gt.Content(role="model", parts=parts))])


def _agent(steps, transcript):
    return ga.run_agent(transcript, client=pytypes.SimpleNamespace(models=_ScriptedModels(steps)), models=["m"])


def test_agent_close_chrome_for_youtube_closes_only_the_tab(desktop):
    reply = _agent([([("manage_application", {"action": "close", "app_name": "Chrome"})], ""),
                    ([], "ਹੋ ਗਿਆ।")], "YOUTUBE BAND KRO")
    assert reply.ok and desktop.ctrl_w == ["Lofi mix - YouTube - Google Chrome"]


def test_agent_close_tab_tool(desktop):
    reply = _agent([([("browser_control", {"action": "close_tab", "target": "facebook"})], "")],
                   "facebook wala tab hata de")
    assert reply.ok and reply.text == "Facebook ਟੈਬ ਬੰਦ ਕਰ ਦਿੱਤਾ।"
    assert desktop.ctrl_w == ["Facebook - Google Chrome"]


def test_agent_close_app_named_after_a_site_closes_tab(desktop):
    res = ga.manage_application("close", "YouTube")
    assert res["ok"] and desktop.ctrl_w == ["Lofi mix - YouTube - Google Chrome"]


def test_agent_close_chrome_without_naming_chrome_is_refused(desktop):
    reply = _agent([([("manage_application", {"action": "close", "app_name": "Chrome"})], ""),
                    ([], "ਠੀਕ ਹੈ।")], "isnu band kar de")
    assert desktop.ctrl_w == []  # no tab closed, and _close_app (Chrome kill) never ran


def test_explicit_chrome_band_karo_still_closes_chrome(desktop, monkeypatch):
    killed = []
    monkeypatch.setattr(ga, "_close_app", lambda name: killed.append(name) or ga._ok("Chrome ਬੰਦ ਕਰ ਦਿੱਤੀ।"))
    _agent([([("manage_application", {"action": "close", "app_name": "Chrome"})], ""),
            ([], "Chrome ਬੰਦ ਕਰ ਦਿੱਤੀ।")], "Chrome band karo")
    assert killed == ["Chrome"] and desktop.ctrl_w == []
