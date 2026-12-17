"""
Phase 5: Smart Browser Test Suite for Cyber.

Verifies:
1. Multi-tab management: new_tab, switch_tab, close_tab, list_tabs
2. Navigation history: go_back, go_forward
3. Multi-engine search: Google, DuckDuckGo, Bing
4. Structured page reading: title, URL, visible text, safe truncation
5. Safe element interaction: safe_click (blocks purchases/destructive actions),
   safe_fill (strictly blocks password, OTP, PIN, CVV, credit card fields)
6. Absolute prohibition on arbitrary JavaScript execution (no page.evaluate)
7. Strict website allowlist enforcement
8. Form safety risk tiers
9. Natural intent parsing via BrainRouter
10. HUD /api/status diagnostics
"""
from __future__ import annotations

import re
from unittest.mock import MagicMock, patch
import pytest

from app.browser.manager import PlaywrightManager
from app.browser.errors import BrowserError
from app.browser.tools import (
    BROWSER_SITE_ALLOWLIST,
    build_search_url,
    resolve_allowed_url,
    browser_go_back,
    browser_go_forward,
    browser_open_new_tab,
    browser_switch_to_tab,
    browser_close_current_tab,
    browser_list_all_tabs,
    browser_safe_click_element,
    browser_safe_fill_field,
    browser_read_page_structured,
    browser_get_session_status,
)
from app.ai.brain import BrainRouter
from app.ai.commands import COMMAND_REGISTRY, CommandContext
from app.ai.orchestrator import execute_command, find_command
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel
from app.windows.actions import ComputerAction, ComputerActionType, ComputerActionExecutor


# =====================================================================
# Fixtures & Fakes
# =====================================================================

class FakeElementHandle:
    def __init__(self, tag_name="input", input_type="text", name="query", is_visible=True):
        self._tag = tag_name
        self._type = input_type
        self._name = name
        self._visible = is_visible
        self.clicked = False
        self.filled_value = None

    def is_visible(self):
        return self._visible

    def get_attribute(self, attr):
        if attr == "type":
            return self._type
        if attr == "name":
            return self._name
        if attr == "id":
            return self._name
        if attr == "aria-label":
            return self._name
        return None

    def click(self, timeout=None):
        self.clicked = True

    def fill(self, val, timeout=None):
        self.filled_value = val


class FakePage:
    def __init__(self, title="Mock Page", url="https://duckduckgo.com"):
        self._title = title
        self._url = url
        self.closed = False
        self.went_back = False
        self.went_forward = False
        self.elements = {}

    def title(self):
        return self._title

    @property
    def url(self):
        return self._url

    def goto(self, url, **kwargs):
        self._url = url

    def go_back(self, **kwargs):
        self.went_back = True
        return True

    def go_forward(self, **kwargs):
        self.went_forward = True
        return True

    def close(self):
        self.closed = True

    def click(self, selector, **kwargs):
        elem = self.elements.get(selector)
        if elem:
            elem.click()

    def fill(self, selector, val, **kwargs):
        elem = self.elements.get(selector)
        if elem:
            elem.fill(val)

    def inner_text(self, selector):
        if selector == "body":
            return "This is the visible content of the page for testing Cyber smart browser capabilities."
        return ""

    def query_selector(self, selector):
        return self.elements.get(selector)

    def mouse(self):
        return MagicMock()


class FakeContext:
    def __init__(self):
        self.pages = [FakePage(title="Initial Tab", url="https://www.google.com")]

    def new_page(self):
        page = FakePage(title=f"Tab {len(self.pages) + 1}", url="https://duckduckgo.com")
        self.pages.append(page)
        return page

    def close(self):
        for p in self.pages:
            p.close()


# =====================================================================
# 1. Multi-Engine Search & URL Allowlist
# =====================================================================

def test_search_url_builder_engines():
    google_url = build_search_url("artificial intelligence", engine="google")
    assert "google.com/search?q=artificial+intelligence" in google_url

    ddg_url = build_search_url("quantum computing", engine="duckduckgo")
    assert "duckduckgo.com/?q=quantum+computing" in ddg_url

    bing_url = build_search_url("delhi weather", engine="bing")
    assert "bing.com/search?q=delhi+weather" in bing_url

    # Default fallback
    default_url = build_search_url("python 3", engine="unsupported")
    assert "google.com/search?q=python+3" in default_url


def test_allowlist_expansion_includes_duckduckgo_and_bing():
    assert "duckduckgo" in BROWSER_SITE_ALLOWLIST
    assert "bing" in BROWSER_SITE_ALLOWLIST
    assert resolve_allowed_url("duckduckgo") == "https://duckduckgo.com"
    assert resolve_allowed_url("bing") == "https://www.bing.com"


def test_disallowed_domain_rejection():
    with pytest.raises((BrowserError, ValueError)):
        resolve_allowed_url("malicious-site.xyz")

    with pytest.raises((BrowserError, ValueError)):
        resolve_allowed_url("https://unapproved-bank-login.com")


# =====================================================================
# 2. PlaywrightManager Multi-Tab and Navigation Unit Tests
# =====================================================================

def test_manager_multi_tab_operations():
    PlaywrightManager._reset_instance()
    mgr = PlaywrightManager()
    mgr._context = FakeContext()
    mgr._pages = list(mgr._context.pages)
    mgr._active_tab_index = 0
    mgr._page = mgr._pages[0]

    # Initial state
    tabs = mgr.list_tabs()
    assert len(tabs) == 1
    assert tabs[0]["index"] == 0
    assert tabs[0]["active"] is True
    assert tabs[0]["url"] == "https://www.google.com"

    # New tab
    tab_info = mgr.new_tab("https://duckduckgo.com")
    assert tab_info["index"] == 1
    assert len(mgr.list_tabs()) == 2
    assert mgr._active_tab_index == 1

    # Switch tab
    switched = mgr.switch_tab(0)
    assert switched["index"] == 0
    assert mgr._active_tab_index == 0

    # Close tab
    closed = mgr.close_tab(1)
    assert closed["closed_index"] == 1
    assert len(mgr.list_tabs()) == 1
    assert mgr._active_tab_index == 0


def test_manager_history_navigation():
    PlaywrightManager._reset_instance()
    mgr = PlaywrightManager()
    mgr._context = FakeContext()
    mgr._pages = list(mgr._context.pages)
    mgr._active_tab_index = 0
    mgr._page = mgr._pages[0]

    back_res = mgr.go_back()
    assert back_res is True
    assert mgr._pages[0].went_back is True

    fwd_res = mgr.go_forward()
    assert fwd_res is True
    assert mgr._pages[0].went_forward is True


def test_manager_structured_page_read():
    PlaywrightManager._reset_instance()
    mgr = PlaywrightManager()
    page = FakePage(title="Cyber Research", url="https://duckduckgo.com")
    mgr._context = FakeContext()
    mgr._pages = [page]
    mgr._active_tab_index = 0
    mgr._page = page

    info = mgr.read_page_content(max_chars=50)
    assert info["title"] == "Cyber Research"
    assert info["url"] == "https://duckduckgo.com"
    assert len(info["text"]) <= 50
    assert info["character_count"] <= 50


# =====================================================================
# 3. Safe Element Interaction & Sensitive Field Blocking
# =====================================================================

def test_safe_click_blocks_purchase_and_destructive():
    PlaywrightManager._reset_instance()
    mgr = PlaywrightManager()
    page = FakePage()
    mgr._context = FakeContext()
    mgr._pages = [page]
    mgr._active_tab_index = 0
    mgr._page = page

    # Block checkout / purchase buttons
    with pytest.raises((BrowserError, ValueError)):
        mgr.safe_click("button#buy-now", "Buy Now")

    with pytest.raises((BrowserError, ValueError)):
        mgr.safe_click("a.checkout-btn", "Complete Order")

    with pytest.raises((BrowserError, ValueError)):
        mgr.safe_click("button#delete-account", "Delete Account")

    # Safe click allowed
    safe_elem = FakeElementHandle(tag_name="button", name="search-btn")
    page.elements["button#search"] = safe_elem
    res = mgr.safe_click("button#search", "Search")
    assert bool(res["clicked"]) is True
    assert safe_elem.clicked is True


def test_safe_fill_blocks_credentials_and_financials():
    PlaywrightManager._reset_instance()
    mgr = PlaywrightManager()
    page = FakePage()
    mgr._context = FakeContext()
    mgr._pages = [page]
    mgr._active_tab_index = 0
    mgr._page = page

    # Block sensitive input selector
    with pytest.raises((BrowserError, ValueError)):
        mgr.safe_fill("input[name=password]", "secret123")

    with pytest.raises((BrowserError, ValueError)):
        mgr.safe_fill("input#card-cvv", "123")

    # Block password input element type
    pwd_elem = FakeElementHandle(tag_name="input", input_type="password", name="login_field")
    page.elements["#login_pass"] = pwd_elem
    with pytest.raises((BrowserError, ValueError)):
        mgr.safe_fill("#login_pass", "supersecret")

    # Block credit card number pattern in value
    text_elem = FakeElementHandle(tag_name="input", input_type="text", name="notes")
    page.elements["#notes"] = text_elem
    with pytest.raises((BrowserError, ValueError)):
        mgr.safe_fill("#notes", "4111 2222 3333 4444")

    # Safe fill allowed
    search_elem = FakeElementHandle(tag_name="input", input_type="text", name="q")
    page.elements["input[name=q]"] = search_elem
    res = mgr.safe_fill("input[name=q]", "artificial intelligence")
    assert bool(res["filled"]) is True
    assert search_elem.filled_value == "artificial intelligence"


# =====================================================================
# 4. Prohibition on Arbitrary JavaScript
# =====================================================================

def test_arbitrary_js_prohibited_in_brain_router():
    router = BrainRouter()
    # Reject prompt attempting script injection
    assert router.classify_browser_intent("execute script alert('hack')") is None
    assert router.classify_browser_intent("run page.evaluate('document.cookie')") is None
    assert router.classify_browser_intent("go to javascript:steal()") is None


def test_brain_router_parses_safe_browser_intents():
    router = BrainRouter()

    # Search with engines
    intent_ddg = router.classify_browser_intent("search duckduckgo for quantum physics")
    assert intent_ddg is not None
    assert intent_ddg["action"] == "search"
    assert intent_ddg["engine"] == "duckduckgo"
    assert intent_ddg["query"] == "quantum physics"

    intent_bing = router.classify_browser_intent("search bing for latest news")
    assert intent_bing is not None
    assert intent_bing["action"] == "search"
    assert intent_bing["engine"] == "bing"

    # Tab controls
    assert router.classify_browser_intent("open a new tab") == {"action": "new_tab"}
    assert router.classify_browser_intent("close tab") == {"action": "close_tab"}
    assert router.classify_browser_intent("list tabs") == {"action": "list_tabs"}
    switch_res = router.classify_browser_intent("switch to tab 3")
    assert switch_res == {"action": "switch_tab", "tab_index": 2}

    # History
    assert router.classify_browser_intent("go back") == {"action": "back"}
    assert router.classify_browser_intent("go forward") == {"action": "forward"}


# =====================================================================
# 5. Permission & Risk Tiers
# =====================================================================

def test_phase5_commands_have_correct_risk_levels():
    assert DEFAULT_TOOL_LEVELS["browser_back"] == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["browser_forward"] == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["browser_new_tab"] == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["browser_switch_tab"] == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["browser_close_tab"] == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["browser_list_tabs"] == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["browser_safe_click"] == PermissionLevel.LOW_RISK
    assert DEFAULT_TOOL_LEVELS["browser_safe_fill"] == PermissionLevel.LOW_RISK


# =====================================================================
# 6. Command Dispatch & Natural Phrasing via Orchestrator
# =====================================================================

def test_orchestrator_browser_tab_and_history_commands():
    fake_ctx = MagicMock()
    fake_ctx.browser_back.return_value = True
    fake_ctx.browser_forward.return_value = True
    fake_ctx.browser_new_tab.return_value = 1
    fake_ctx.browser_switch_tab.return_value = True
    fake_ctx.browser_close_tab.return_value = True
    fake_ctx.browser_list_tabs.return_value = [
        {"index": 0, "active": False, "title": "Google", "url": "https://google.com"},
        {"index": 1, "active": True, "title": "DuckDuckGo", "url": "https://duckduckgo.com"},
    ]

    res = execute_command("browser back", context=fake_ctx)
    assert res.ok is True
    assert "Going back to the previous page" in res.response
    assert fake_ctx.browser_back.called

    res = execute_command("browser forward", context=fake_ctx)
    assert res.ok is True
    assert "Going forward to the next page" in res.response
    assert fake_ctx.browser_forward.called

    res = execute_command("new tab", context=fake_ctx)
    assert res.ok is True
    assert "now on tab 2" in res.response
    assert fake_ctx.browser_new_tab.called

    res = execute_command("switch to tab 1", context=fake_ctx)
    assert res.ok is True
    assert "Switched to tab 1" in res.response
    assert fake_ctx.browser_switch_tab.called

    res = execute_command("close tab", context=fake_ctx)
    assert res.ok is True
    assert "Closed current tab" in res.response
    assert fake_ctx.browser_close_tab.called

    res = execute_command("list tabs", context=fake_ctx)
    assert res.ok is True
    assert "Tab 1: Google" in res.response
    assert "Tab 2 (active): DuckDuckGo" in res.response


def test_orchestrator_safe_click_and_fill():
    fake_ctx = MagicMock()
    fake_ctx.browser_safe_click.return_value = True
    fake_ctx.browser_safe_fill.return_value = True

    res = execute_command("click submit button", context=fake_ctx)
    assert res.ok is True
    assert 'Clicked on "submit"' in res.response
    fake_ctx.browser_safe_click.assert_called_with("submit", None)

    res = execute_command("type hello in username field", context=fake_ctx)
    assert res.ok is True
    assert 'Entered text into "username"' in res.response
    fake_ctx.browser_safe_fill.assert_called_with("username", "hello")


def test_orchestrator_reports_error_truthfully_on_blocked_field():
    fake_ctx = MagicMock()
    fake_ctx.browser_safe_fill.side_effect = ValueError("Cannot enter credentials or financial data")

    res = execute_command("type secret in password field", context=fake_ctx)
    assert res.ok is False
    assert "Cannot enter credentials or financial data" in res.error


# =====================================================================
# 7. ActionExecutor BROWSER_ACTION Integration
# =====================================================================

def test_action_executor_browser_action_validation():
    executor = ComputerActionExecutor()

    # Blocked unallowlisted domain navigation
    action_bad_nav = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target="malicious-site.biz",
        parameters={"action": "navigate", "url": "https://malicious-site.biz"},
        permission_level=PermissionLevel.SAFE,
        description="Navigate to unlisted site",
    )
    res = executor.execute(action_bad_nav)
    assert res.ok is False
    assert "approved browser allowlist" in res.message

    # Blocked sensitive click
    action_bad_click = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target="buy-now",
        parameters={"action": "click", "selector": "#checkout-buy-button"},
        permission_level=PermissionLevel.LOW_RISK,
        description="Click purchase button",
    )
    res = executor.execute(action_bad_click)
    assert res.ok is False
    assert "Sensitive actions" in res.message or "High-risk" in res.message


# =====================================================================
# 8. HUD Dashboard Status
# =====================================================================

def test_browser_session_status_for_hud():
    status = browser_get_session_status()
    assert "running" in status
    assert "tab_count" in status
    assert "active_tab" in status
    assert "last_action" in status
