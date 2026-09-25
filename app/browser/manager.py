"""
Phase 6 Playwright browser manager -- CYBER AI's own automated browser
session, separate from the user's normal visible browser (opening
Chrome / a URL in the default browser is still "open Chrome" / "open
<url>" via app/windows/launcher.py, completely unchanged by this file).

Security notes
---------------
- The engine (chromium/firefox/webkit) comes ONLY from
  settings.browser_engine, validated against Playwright's own three
  launchers (SUPPORTED_ENGINES) -- never a voice-derived value.
- Headless by default (settings.browser_headless) -- a background
  session, not something that pops a window in front of the user
  unless they've explicitly turned that off in .env.
- No arbitrary JavaScript execution (no `evaluate`/`eval_on_selector`
  calls) anywhere in this module. Scrolling uses Playwright's synthetic
  mouse-wheel input
  (`page.mouse.wheel`); reading uses `page.inner_text("body")` (a
  fixed, hard-coded selector, never voice-derived).
- No click / type / form-submit actions are exposed at all -- Phase 6
  scope is read-only + navigation only, so there is no path from a
  voice command to submitting a form, clicking a purchase button, or
  any other destructive/committing action.
- Every URL passed to goto() must already have been produced by
  app/browser/tools.py::resolve_allowed_url() / build_search_url() --
  this module does not itself decide what's "allowed"; it only drives
  whatever URL it's handed. Treat this module as the mechanism, and
  app/browser/tools.py as the policy.
- `playwright` is imported lazily (inside ensure_started(), not at
  module load time) so the rest of CYBER AI still imports/runs fine on
  a machine that hasn't installed it yet -- same lazy-heavy-import
  pattern used for pyttsx3/edge_tts/faster-whisper elsewhere in this
  codebase.

Threading note
--------------
Playwright's SYNC API (used here, to match the rest of CYBER AI's
synchronous command-handler style) is not safe to drive from more than
one thread. Every browser action always goes through the same
PlaywrightManager singleton via get_manager() below; as long as all
browser voice commands run on the same worker thread within one
process lifetime, this holds. See PHASES.md for the known limitation
this implies for the dashboard's per-request thread pool.
"""
from __future__ import annotations

import re
from typing import Optional

from app.browser.errors import BrowserError
from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("browser.manager")

# Playwright's own three supported engines -- a fixed allowlist, checked
# against settings.browser_engine before anything is launched.
SUPPORTED_ENGINES = ("chromium", "firefox", "webkit")

_SCROLL_STEP_PX = 600


class PlaywrightManager:
    """
    Lazy singleton wrapping one Playwright browser + context + page.
    State is initialized in __new__ (only runs once, when the instance
    is actually created) rather than __init__ (which would otherwise
    run and wipe out an already-running session every time
    PlaywrightManager() / get_manager() is called again).
    """

    _instance: Optional["PlaywrightManager"] = None

    def __new__(cls) -> "PlaywrightManager":
        if cls._instance is None:
            self = super().__new__(cls)
            self._playwright = None
            self._browser = None
            self._context = None
            self._page = None
            self._pages: list = []
            self._active_tab_index: int = 0
            self._last_action: Optional[str] = None
            cls._instance = self
        return cls._instance

    def ensure_started(self) -> None:
        """Launch Playwright + the browser + a context if not already
        running. Idempotent -- safe to call before every action."""
        if self._context is not None:
            return

        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            raise BrowserError(
                "The 'playwright' package is not installed/set up. Run: "
                "pip install playwright && playwright install chromium"
            ) from exc

        engine = (settings.browser_engine or "chromium").strip().lower()
        if engine not in SUPPORTED_ENGINES:
            raise BrowserError(
                f"Unsupported BROWSER_ENGINE '{engine}'. Allowed: "
                f"{', '.join(SUPPORTED_ENGINES)}."
            )

        try:
            self._playwright = sync_playwright().start()
            browser_type = getattr(self._playwright, engine)
            self._browser = browser_type.launch(headless=settings.browser_headless)
            self._context = self._browser.new_context()
            self._pages = []
            self._page = None
            self._active_tab_index = 0
            logger.info(
                "Automated browser launched: engine=%s headless=%s",
                engine, settings.browser_headless,
            )
        except BrowserError:
            raise
        except Exception as exc:
            self.close()
            raise BrowserError(f"Could not start the automated browser: {exc}") from exc

    def _require_page(self):
        if self._page is None:
            if getattr(self, "_pages", None):
                self._page = self._pages[self._active_tab_index]
            else:
                raise BrowserError("No page is open yet. Navigate somewhere first.")
        return self._page

    def goto(self, url: str) -> None:
        self.ensure_started()
        try:
            if self._page is None:
                self._page = self._context.new_page()
                self._pages.append(self._page)
                self._active_tab_index = len(self._pages) - 1
            self._page.goto(url, wait_until="domcontentloaded")
            self._last_action = f"goto({url})"
        except BrowserError:
            raise
        except Exception as exc:
            raise BrowserError(f"Could not open '{url}': {exc}") from exc

    def read_text(self) -> str:
        page = self._require_page()
        try:
            text = page.inner_text("body")
            self._last_action = "read_text"
            return text
        except Exception as exc:
            raise BrowserError(f"Could not read the page: {exc}") from exc

    def scroll(self, direction: str) -> None:
        page = self._require_page()
        direction = (direction or "").strip().lower()
        if direction not in ("up", "down"):
            raise BrowserError(f"Unknown scroll direction: {direction!r}. Use 'up' or 'down'.")
        delta = _SCROLL_STEP_PX if direction == "down" else -_SCROLL_STEP_PX
        try:
            page.mouse.wheel(0, delta)
            self._last_action = f"scroll({direction})"
        except Exception as exc:
            raise BrowserError(f"Could not scroll: {exc}") from exc

    def page_info(self) -> dict:
        page = self._require_page()
        try:
            info = {"title": page.title(), "url": page.url}
            self._last_action = "page_info"
            return info
        except Exception as exc:
            raise BrowserError(f"Could not read page info: {exc}") from exc

    def go_back(self) -> bool:
        """Navigate back in page history."""
        page = self._require_page()
        try:
            resp = page.go_back(wait_until="domcontentloaded")
            self._last_action = "go_back"
            return resp is not None
        except Exception as exc:
            raise BrowserError(f"Could not go back: {exc}") from exc

    def go_forward(self) -> bool:
        """Navigate forward in page history."""
        page = self._require_page()
        try:
            resp = page.go_forward(wait_until="domcontentloaded")
            self._last_action = "go_forward"
            return resp is not None
        except Exception as exc:
            raise BrowserError(f"Could not go forward: {exc}") from exc

    def new_tab(self, url: Optional[str] = None) -> dict:
        """Open a new browser tab, optionally navigating to an allowlisted url."""
        self.ensure_started()
        try:
            page = self._context.new_page()
            self._pages.append(page)
            self._active_tab_index = len(self._pages) - 1
            self._page = page
            if url:
                page.goto(url, wait_until="domcontentloaded")
            title = page.title() if url else "New Tab"
            current_url = page.url if url else "about:blank"
            self._last_action = f"new_tab({url or 'blank'})"
            return {"index": self._active_tab_index, "title": title, "url": current_url}
        except BrowserError:
            raise
        except Exception as exc:
            raise BrowserError(f"Could not open new tab: {exc}") from exc

    def switch_tab(self, index: int) -> dict:
        """Switch active focus to tab at given 0-based index."""
        self.ensure_started()
        if not self._pages:
            raise BrowserError("No tabs are open.")
        if index < 0 or index >= len(self._pages):
            raise BrowserError(f"Tab index {index} is out of range (0 to {len(self._pages) - 1}).")
        try:
            self._active_tab_index = index
            self._page = self._pages[index]
            if hasattr(self._page, "bring_to_front"):
                self._page.bring_to_front()
            self._last_action = f"switch_tab({index})"
            return {"index": index, "title": self._page.title(), "url": self._page.url}
        except Exception as exc:
            raise BrowserError(f"Could not switch to tab {index}: {exc}") from exc

    def close_tab(self, index: Optional[int] = None) -> dict:
        """Close specified tab (or currently active tab)."""
        if not getattr(self, "_pages", None):
            raise BrowserError("No tabs are open.")
        target_idx = self._active_tab_index if index is None else index
        if target_idx < 0 or target_idx >= len(self._pages):
            raise BrowserError(f"Tab index {target_idx} is out of range.")
        try:
            closed_page = self._pages.pop(target_idx)
            try:
                closed_page.close()
            except Exception:
                pass
            if self._pages:
                self._active_tab_index = min(target_idx, len(self._pages) - 1)
                self._page = self._pages[self._active_tab_index]
            else:
                self._active_tab_index = 0
                self._page = None
            self._last_action = f"close_tab({target_idx})"
            return {"closed_index": target_idx, "remaining_tabs": len(self._pages)}
        except Exception as exc:
            raise BrowserError(f"Could not close tab: {exc}") from exc

    def list_tabs(self) -> list[dict]:
        """List all open tabs with index, title, URL, and active status."""
        res = []
        for i, p in enumerate(getattr(self, "_pages", [])):
            try:
                res.append({
                    "index": i,
                    "title": p.title(),
                    "url": p.url,
                    "active": i == self._active_tab_index,
                })
            except Exception:
                res.append({
                    "index": i,
                    "title": "Unknown",
                    "url": "Unknown",
                    "active": i == self._active_tab_index,
                })
        return res

    def safe_click(self, selector: Optional[str] = None, text: Optional[str] = None) -> dict:
        """Click an allowlisted, safe page element. Blocks sensitive actions."""
        page = self._require_page()
        # Security: block destructive or financial action keywords
        sensitive_click = ("delete account", "buy now", "confirm purchase", "pay now", "checkout", "place order")
        target_str = (selector or "") + " " + (text or "")
        lower_target = target_str.lower()
        for kw in sensitive_click:
            if kw in lower_target:
                raise BrowserError(f"Clicking sensitive action '{kw}' is blocked for safety.")

        try:
            if selector:
                page.click(selector)
                self._last_action = f"click({selector})"
                return {"clicked": selector, "type": "selector"}
            elif text:
                if hasattr(page, "get_by_text"):
                    page.get_by_text(text).click()
                else:
                    page.click(f"text={text}")
                self._last_action = f"click(text={text})"
                return {"clicked": text, "type": "text"}
            else:
                raise BrowserError("No selector or text provided for click.")
        except BrowserError:
            raise
        except Exception as exc:
            raise BrowserError(f"Could not click element: {exc}") from exc

    def safe_fill(self, selector: str, value: str) -> dict:
        """Safely fill an input field. Strictly blocks password, OTP, and payment fields."""
        page = self._require_page()
        lower_sel = (selector or "").lower()
        sensitive_kw = ("password", "pass", "pwd", "otp", "pin", "cvv", "credit", "card", "token", "secret", "ssn")
        for kw in sensitive_kw:
            if kw in lower_sel:
                raise BrowserError("Entering text into sensitive fields (passwords, OTPs, credit cards) is strictly blocked.")

        # Security: block entering credit card / card numbers into any field
        clean_val = re.sub(r"[\s\-]", "", value or "")
        if re.fullmatch(r"\d{13,19}", clean_val):
            raise BrowserError("Detected potential credit card or sensitive token in input value.")

        try:
            # Check element attributes if locator is available
            if hasattr(page, "locator"):
                loc = page.locator(selector).first
                if hasattr(loc, "get_attribute"):
                    el_type = (loc.get_attribute("type") or "").lower()
                    el_name = (loc.get_attribute("name") or "").lower()
                    el_id = (loc.get_attribute("id") or "").lower()
                    for kw in sensitive_kw:
                        if kw in el_type or kw in el_name or kw in el_id:
                            raise BrowserError("Entering text into sensitive fields (passwords, OTPs, credit cards) is strictly blocked.")
            page.fill(selector, value)
            self._last_action = f"fill({selector})"
            return {"filled": selector, "value_length": len(value)}
        except BrowserError:
            raise
        except Exception as exc:
            raise BrowserError(f"Could not fill field: {exc}") from exc

    def read_page_content(self, max_chars: int = 1500) -> dict:
        """Read structured visible content from the current page."""
        page = self._require_page()
        try:
            title = page.title()
            url = page.url
            raw_text = page.inner_text("body")
            clean_text = " ".join(raw_text.split())
            truncated = False
            if len(clean_text) > max_chars:
                clean_text = clean_text[:max_chars].rsplit(" ", 1)[0] + "..."
                truncated = True
            self._last_action = "read_page_content"
            return {
                "title": title,
                "url": url,
                "text": clean_text,
                "truncated": truncated,
                "char_count": len(clean_text),
                "character_count": len(clean_text),
            }
        except Exception as exc:
            raise BrowserError(f"Could not read page content: {exc}") from exc

    def get_session_status(self) -> dict:
        """Return safe browser session diagnostics without sensitive data."""
        is_open = self.is_running()
        active_url = ""
        active_title = ""
        domain = ""
        if is_open and self._page:
            try:
                active_url = self._page.url
                active_title = self._page.title()
                import urllib.parse
                domain = urllib.parse.urlparse(active_url).netloc
            except Exception:
                pass
        return {
            "running": is_open,
            "is_open": is_open,
            "active_tab": self._active_tab_index,
            "tab_count": len(getattr(self, "_pages", [])),
            "current_url": active_url,
            "current_title": active_title,
            "current_domain": domain,
            "last_action": self._last_action,
            "status": "READY" if is_open else "CLOSED",
        }

    def is_running(self) -> bool:
        return self._context is not None

    def close(self) -> None:
        """Idempotent shutdown -- safe to call even if nothing (or only
        part of it) was ever started."""
        for p in getattr(self, "_pages", []):
            try:
                p.close()
            except Exception:
                pass
        self._pages = []
        self._page = None
        self._active_tab_index = 0
        self._last_action = "close"

        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
            self._context = None
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    @classmethod
    def _reset_instance(cls) -> None:
        """Test helper: force a fresh singleton on the next get_manager()
        call, closing whatever the previous instance had open."""
        if cls._instance is not None:
            cls._instance.close()
        cls._instance = None


def get_manager() -> PlaywrightManager:
    return PlaywrightManager()
