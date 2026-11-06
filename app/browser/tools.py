"""
Phase 6 browser automation -- allowlisted, deterministic actions only.

This module is deliberately split from app/browser/manager.py the same
way app/windows/launcher.py is split from app/ai/commands.py:

- The functions here are POLICY: a small, fixed allowlist of named
  sites (BROWSER_SITE_ALLOWLIST) plus an explicit, human-configured
  extra-domains list (settings.browser_allowed_domains), and pure
  helpers (resolve_allowed_url, build_search_url) that decide what URL
  a voice command is actually allowed to send the automated browser to.
  These are plain, easily-unit-tested functions -- no Playwright, no
  real browser, needed to test the security-critical logic.
- app/browser/manager.py is the MECHANISM: it drives whatever URL it's
  handed via Playwright. It does not itself decide what's allowed.

Voice input can only ever select:
  1. an exact key in BROWSER_SITE_ALLOWLIST ("go to youtube"), or
  2. a domain whose registrable domain is already in that same
     allowlist or in the explicit BROWSER_ALLOWED_DOMAINS .env setting
     ("go to mail.google.com" is allowed because google.com is already
     allowlisted).
Anything else raises BrowserError instead of navigating -- there is no
fallback to "just try it anyway", no arbitrary spoken URL is ever
opened, and there is no code path from voice input to a shell command,
`os.system`, or arbitrary JavaScript execution anywhere in this file or
in app/browser/manager.py.

Search ("search for <query>") always goes to ONE fixed, allowlisted
search engine (Google) -- the query text is only ever URL-encoded into
a query string, never executed or evaluated.
"""
from __future__ import annotations

import urllib.parse

from app.browser.errors import BrowserError
from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("browser.tools")

# Fixed, small allowlist of named sites a voice command can navigate to
# by name ("go to youtube") without needing to speak a full URL. Add
# new sites here deliberately, one at a time -- same philosophy as
# app/windows/launcher.py::APP_ALLOWLIST.
BROWSER_SITE_ALLOWLIST: dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "wikipedia": "https://www.wikipedia.org",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "maps": "https://maps.google.com",
    "amazon": "https://www.amazon.com",
    "fiverr": "https://www.fiverr.com",
    "chatgpt": "https://chatgpt.com",
    "duckduckgo": "https://duckduckgo.com",
    "bing": "https://www.bing.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com/cyber_singh.official/",
    "whatsapp": "https://web.whatsapp.com",
    "tradingview": "https://www.tradingview.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "linkedin": "https://www.linkedin.com",
    "behance": "https://www.behance.net",
    "beacons": "https://beacons.ai",
    "cybersingh": "https://cybersingh.in",
    "spotify": "https://open.spotify.com",
}

# Allowlisted search engine templates -- CYBER AI only sends search
# queries to explicit, allowlisted search endpoints.
_SEARCH_URL_TEMPLATES = {
    "google": "https://www.google.com/search?q={query}",
    "duckduckgo": "https://duckduckgo.com/?q={query}",
    "bing": "https://www.bing.com/search?q={query}",
}
_SEARCH_URL_TEMPLATE = _SEARCH_URL_TEMPLATES["google"]

# Read-back and speakable-response length cap, matching the voice
# pipeline's "always something safe/short to say" philosophy.
DEFAULT_READ_PAGE_MAX_CHARS = 1500


def _configured_extra_domains() -> set[str]:
    raw = settings.browser_allowed_domains or ""
    return {d.strip().lower() for d in raw.split(",") if d.strip()}


def _registrable_domain(host: str) -> str:
    """
    Best-effort last-two-labels of a hostname (e.g. 'mail.google.com'
    -> 'google.com'), used to check a full URL's host against the
    allowlisted domain set without needing a public-suffix list -- good
    enough for a small, deliberately curated allowlist.
    """
    host = (host or "").lower().split(":")[0]  # drop a port if present
    parts = [p for p in host.split(".") if p]
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def _allowed_domains() -> set[str]:
    fixed = {
        _registrable_domain(urllib.parse.urlparse(u).netloc)
        for u in BROWSER_SITE_ALLOWLIST.values()
    }
    return fixed | _configured_extra_domains()


def resolve_allowed_url(target: str) -> str:
    """
    Resolve a spoken site name/URL to a URL the automated browser is
    allowed to open, or raise BrowserError. See the module docstring
    for the exact two ways a target can be allowed.
    """
    key = (target or "").strip().lower().rstrip("/")
    if not key:
        raise BrowserError("No site or URL given.")

    if key in BROWSER_SITE_ALLOWLIST:
        return BROWSER_SITE_ALLOWLIST[key]

    candidate = key if "://" in key else f"https://{key}"
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise BrowserError(
            f'"{target}" is not an allowed site. Allowed sites: '
            f"{', '.join(sorted(BROWSER_SITE_ALLOWLIST))}."
        )

    domain = _registrable_domain(parsed.netloc)
    if domain not in _allowed_domains():
        raise BrowserError(
            f'"{target}" is not on the allowed browser domain list. '
            f"Allowed sites: {', '.join(sorted(BROWSER_SITE_ALLOWLIST))}. "
            "Add more via BROWSER_ALLOWED_DOMAINS in .env."
        )
    return candidate


def build_search_url(query: str, engine: str = "google") -> str:
    query = (query or "").strip()
    if not query:
        raise BrowserError("No search query given.")
    eng = (engine or "google").strip().lower()
    tmpl = _SEARCH_URL_TEMPLATES.get(eng, _SEARCH_URL_TEMPLATE)
    return tmpl.format(query=urllib.parse.quote_plus(query))


# --------------------------- action wrappers ---------------------------
# Thin wrappers around app.browser.manager's Playwright-backed singleton
# manager. These are what app/ai/orchestrator.py's default_context()
# wires into CommandContext; tests inject fakes at that same seam
# instead of calling these directly -- a real Playwright browser is
# never required to run the test suite (see tests/test_phase6.py, which
# instead unit-tests resolve_allowed_url()/build_search_url() directly,
# and PlaywrightManager against a faked playwright.sync_api module).

def open_browser() -> None:
    from app.browser.manager import get_manager

    get_manager().ensure_started()
    logger.info("Automated browser session started.")


def close_browser() -> None:
    from app.browser.manager import get_manager

    get_manager().close()
    logger.info("Automated browser session closed.")


def navigate(target: str) -> str:
    from app.browser.manager import get_manager

    url = resolve_allowed_url(target)
    get_manager().goto(url)
    logger.info("Automated browser navigated to: %s", url)
    return url


def search(query: str, engine: str = "google") -> str:
    from app.browser.manager import get_manager

    url = build_search_url(query, engine=engine)
    get_manager().goto(url)
    logger.info("Automated browser searched (%s): %s", engine, query)
    return url


def read_page(max_chars: int = DEFAULT_READ_PAGE_MAX_CHARS) -> str:
    from app.browser.manager import get_manager

    text = get_manager().read_text()
    text = " ".join(text.split())
    if len(text) > max_chars:
        text = text[: max_chars].rsplit(" ", 1)[0] + "..."
    return text


def scroll(direction: str) -> None:
    from app.browser.manager import get_manager

    get_manager().scroll(direction)


def get_page_info() -> dict:
    from app.browser.manager import get_manager

    return get_manager().page_info()


def browser_go_back() -> bool:
    from app.browser.manager import get_manager

    return get_manager().go_back()


def browser_go_forward() -> bool:
    from app.browser.manager import get_manager

    return get_manager().go_forward()


def browser_open_new_tab(url: str | None = None) -> dict:
    from app.browser.manager import get_manager

    target_url = resolve_allowed_url(url) if url else None
    return get_manager().new_tab(target_url)


def browser_switch_to_tab(index: int) -> dict:
    from app.browser.manager import get_manager

    return get_manager().switch_tab(index)


def browser_close_current_tab(index: int | None = None) -> dict:
    from app.browser.manager import get_manager

    return get_manager().close_tab(index)


def browser_list_all_tabs() -> list[dict]:
    from app.browser.manager import get_manager

    return get_manager().list_tabs()


def browser_safe_click_element(selector: str | None = None, text: str | None = None) -> dict:
    from app.browser.manager import get_manager

    return get_manager().safe_click(selector=selector, text=text)


def browser_safe_fill_field(selector: str, value: str) -> dict:
    from app.browser.manager import get_manager

    return get_manager().safe_fill(selector=selector, value=value)


def browser_read_page_structured(max_chars: int = DEFAULT_READ_PAGE_MAX_CHARS) -> dict:
    from app.browser.manager import get_manager

    return get_manager().read_page_content(max_chars=max_chars)


def browser_get_session_status() -> dict:
    from app.browser.manager import get_manager

    return get_manager().get_session_status()

