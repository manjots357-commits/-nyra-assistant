"""
Live Google / Web Search & Spoken Result Summarizer for Cyber.

Fetches real-time web search results (without requiring paid Search API keys),
extracts top organic titles and snippets, opens Google in the user's logged-in
Google Chrome browser, and synthesizes a concise, natural Gurmukhi Punjabi
spoken summary of the findings.
"""
from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any, Optional

import httpx

from app.automation.chrome_bridge import launch_url_in_chrome
from app.core.logging_setup import get_logger

logger = get_logger("automation.web_search_reader")

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# Common regex patterns to extract the query from Punjabi, Gurmukhi, Hinglish, & English prompts
_SEARCH_PROMPT_PATTERNS = [
    re.compile(
        r"(?:ਸਾਈਬਰ\s*[,:]?\s*)?(?:ਗੂਗਲ\s+(?:ਚ\s+ਜਾਓ|ਤੇ)\s+)?(?P<q>.+?)\s+"
        r"(?:ਸਰਚ\s+ਕਰੋ\s+ਤੇ\s+ਮੈਨੂੰ\s+ਦੱਸੋ\s+ਇਸਦਾ\s+ਕੀ\s+ਰਿਜ਼ਲਟ\s+ਆਇਆ(?:\s+ਵਾ)?|ਸਰਚ\s+ਕਰਕੇ\s+ਦੱਸੋ|ਬਾਰੇ\s+ਸਰਚ\s+ਕਰਕੇ\s+ਦੱਸੋ)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:search\s+google\s+for|search\s+for|search\s+the\s+web\s+for|google\s+te\s+search\s+karo)\s+(?P<q>.+?)"
        r"(?:\s+(?:and\s+tell\s+me.*|te\s+result\s+dasso|te\s+dasso(?:\s+ki\s+result\s+aaya)?))$",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:google\s+te\s+|ਗੂਗਲ\s+ਤੇ\s+)(?P<q>.+?)\s+(?:search\s+karo|ਸਰਚ\s+ਕਰੋ)"
        r"(?:\s+(?:te\s+dasso|te\s+result\s+dasso|ਤੇ\s+ਦੱਸੋ))?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:ਸਾਈਬਰ\s*[,:]?\s*)?(?P<q>.+?)\s+(?:ਬਾਰੇ\s+ਸਰਚ\s+ਕਰਕੇ\s+ਦੱਸੋ|bare\s+search\s+karke\s+dasso)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:search\s+for|search)\s+(?P<q>.+?)"
        r"(?:\s+(?:and\s+tell\s+me.*|and\s+summarize|and\s+speak))?$",
        re.IGNORECASE,
    ),
]


def extract_search_query(prompt: str) -> str:
    """
    Extracts the core search topic from conversational prompts like:
    - 'ਸਾਈਬਰ ਗੂਗਲ ਚ ਜਾਓ AI agents ਸਰਚ ਕਰੋ ਤੇ ਮੈਨੂੰ ਦੱਸੋ ਇਸਦਾ ਕੀ ਰਿਜ਼ਲਟ ਆਇਆ ਵਾ' -> 'AI agents'
    - 'ਗੂਗਲ ਤੇ python programming ਸਰਚ ਕਰਕੇ ਦੱਸੋ' -> 'python programming'
    - 'google te search karo machine learning te result dasso' -> 'machine learning'
    """
    clean = (prompt or "").strip()
    for pat in _SEARCH_PROMPT_PATTERNS:
        m = pat.search(clean)
        if m and m.group("q"):
            candidate = m.group("q").strip()
            # Clean up residual prefixes
            candidate = re.sub(r"^(?:ਗੂਗਲ\s+ਚ\s+ਜਾਓ|ਗੂਗਲ\s+ਤੇ|google\s+te|search\s+for)\s+", "", candidate, flags=re.IGNORECASE).strip()
            if candidate:
                return candidate

    # Fallback: remove common trigger words
    candidate = re.sub(
        r"\b(?:ਸਾਈਬਰ|ਗੂਗਲ\s+ਚ\s+ਜਾਓ|ਗੂਗਲ\s+ਤੇ|google\s+te|search\s+karo|ਸਰਚ\s+ਕਰੋ|result\s+dasso|ਕੀ\s+ਰਿਜ਼ਲਟ\s+ਆਇਆ|ਰਿਜ਼ਲਟ\s+ਦੱਸੋ|ਦੱਸੋ|ਬਾਰੇ|bare|search\s+google\s+for)\b",
        "",
        clean,
        flags=re.IGNORECASE,
    ).strip()
    return candidate or clean


def fetch_web_results(query: str, max_results: int = 5) -> list[dict[str, str]]:
    """
    Fetches real-time web search results without API keys:
    1. Primary: DuckDuckGo HTML parser
    2. Secondary: DuckDuckGo Instant Answer API
    Returns list of dicts with 'title', 'snippet', and 'url'.
    """
    results: list[dict[str, str]] = []
    clean_q = query.strip()
    if not clean_q:
        return results

    headers = {"User-Agent": _USER_AGENT}

    # 1. DuckDuckGo HTML endpoint
    try:
        with httpx.Client(timeout=6.0, follow_redirects=True) as client:
            resp = client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": clean_q},
                headers=headers,
            )
            if resp.status_code == 200:
                text = resp.text
                blocks = re.findall(
                    r'<div class="result results_links[^"]*">(.*?)</div>\s*</div>',
                    text,
                    re.DOTALL,
                )
                for b in blocks[:max_results]:
                    m_head = re.search(r'<a[^>]+class="result__a"[^>]*>(.*?)</a>', b, re.DOTALL)
                    m_snippet = re.search(r'<a[^>]+class="result__snippet[^"]*"[^>]*>(.*?)</a>', b, re.DOTALL)
                    m_url = re.search(r'<a[^>]+class="result__url[^"]*"[^>]*href="([^"]+)"', b, re.DOTALL)

                    if m_head:
                        title = html.unescape(re.sub(r"<[^>]+>", "", m_head.group(1))).strip()
                        snippet = (
                            html.unescape(re.sub(r"<[^>]+>", "", m_snippet.group(1))).strip()
                            if m_snippet
                            else ""
                        )
                        raw_url = m_url.group(1).strip() if m_url else ""
                        if "uddg=" in raw_url:
                            parsed = urllib.parse.parse_qs(urllib.parse.urlparse(raw_url).query)
                            target_url = parsed.get("uddg", [raw_url])[0]
                        else:
                            target_url = raw_url

                        if title and target_url:
                            results.append({
                                "title": title,
                                "snippet": snippet,
                                "url": target_url,
                            })
    except Exception as exc:
        logger.warning("DuckDuckGo HTML search failed for '%s': %s", clean_q, exc)

    # 2. If HTML returned fewer results, augment with DuckDuckGo Instant Answer API
    if len(results) < 2:
        try:
            with httpx.Client(timeout=4.0) as client:
                api_resp = client.get(
                    f"https://api.duckduckgo.com/?q={urllib.parse.quote(clean_q)}&format=json",
                    headers=headers,
                )
                if api_resp.status_code == 200:
                    data = api_resp.json()
                    abstract = data.get("AbstractText")
                    abstract_url = data.get("AbstractURL")
                    heading = data.get("Heading") or clean_q
                    if abstract and abstract_url:
                        results.insert(0, {
                            "title": heading,
                            "snippet": abstract,
                            "url": abstract_url,
                        })

                    for topic in data.get("RelatedTopics", [])[:3]:
                        if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                            results.append({
                                "title": topic["Text"].split(" - ")[0] if " - " in topic["Text"] else topic["Text"][:60],
                                "snippet": topic["Text"],
                                "url": topic["FirstURL"],
                            })
        except Exception as exc:
            logger.debug("DuckDuckGo Instant API fallback error: %s", exc)

    return results[:max_results]


def synthesize_punjabi_summary(query: str, results: list[dict[str, str]]) -> str:
    """
    Synthesizes a natural, concise 2–3 sentence Gurmukhi Punjabi spoken summary
    explaining what the search results revealed.
    """
    if not results:
        return (
            f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, '{query}' ਬਾਰੇ ਗੂਗਲ ਸਰਚ ਪੇਜ ਖੋਲ੍ਹ ਦਿੱਤਾ ਗਿਆ ਹੈ, "
            f"ਪਰ ਲਾਈਵ ਨਤੀਜਿਆਂ ਵਿੱਚ ਕੋਈ ਸਿੱਧਾ ਸਨਿੱਪਟ ਨਹੀਂ ਮਿਲਿਆ। ਤੁਸੀਂ ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ ਵਿਸਥਾਰ ਨਾਲ ਦੇਖ ਸਕਦੇ ਹੋ।"
        )

    top1 = results[0]
    top2 = results[1] if len(results) > 1 else None

    # Clean snippets for spoken delivery
    snippet1 = top1.get("snippet", "").replace("\n", " ").strip()
    if len(snippet1) > 140:
        snippet1 = snippet1[:137] + "..."

    t1_title = top1.get("title", "").split(" - ")[0].split(" | ")[0].strip()
    snippet_clause = f", ਜਿਸ ਮੁਤਾਬਕ {snippet1}" if snippet1 else ""

    if top2:
        t2_title = top2.get("title", "").split(" - ")[0].split(" | ")[0].strip()
        summary = (
            f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, '{query}' ਬਾਰੇ ਗੂਗਲ ਦੇ ਮੁੱਖ ਨਤੀਜੇ ਇਸ ਤਰ੍ਹਾਂ ਹਨ: "
            f"ਪਹਿਲਾ ਨਤੀਜਾ '{t1_title}' ਹੈ{snippet_clause}। "
            f"ਇਸ ਤੋਂ ਇਲਾਵਾ '{t2_title}' ਬਾਰੇ ਵੀ ਜਾਣਕਾਰੀ ਮਿਲੀ ਹੈ। "
            f"ਪੂਰੇ ਵੇਰਵੇ ਤੁਹਾਡੇ ਗੂਗਲ ਕਰੋਮ ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ ਖੋਲ੍ਹ ਦਿੱਤੇ ਹਨ।"
        )
    else:
        summary = (
            f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, '{query}' ਬਾਰੇ ਗੂਗਲ ਦਾ ਮੁੱਖ ਨਤੀਜਾ '{t1_title}' ਹੈ"
            f"{snippet_clause}। ਬਾਕੀ ਸਾਰੇ ਲਿੰਕਸ ਤੁਹਾਡੇ ਕਰੋਮ ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ ਖੋਲ੍ਹ ਦਿੱਤੇ ਗਏ ਹਨ।"
        )

    return summary


def build_markdown_result_cards(query: str, results: list[dict[str, str]], google_url: str) -> str:
    """Formats search results as rich Markdown cards for the HUD console."""
    lines = [
        f"### 🌐 Google Search Results: **{query}**",
        f"[🔗 Open in Google Chrome]({google_url})\n",
    ]
    if not results:
        lines.append("_No direct snippets found. Opened search in Chrome browser._")
        return "\n".join(lines)

    for i, res in enumerate(results, 1):
        lines.append(f"**{i}. [{res['title']}]({res['url']})**")
        if res.get("snippet"):
            lines.append(f"> {res['snippet']}\n")
    return "\n".join(lines)


def search_web_and_summarize(
    prompt_or_query: str,
    open_browser: bool = True,
    auto_speak: bool = True,
) -> dict[str, Any]:
    """
    Main entry point for web search and spoken summarization:
    1. Extracts query.
    2. Fetches live search results.
    3. Opens Google in user's Chrome profile (`chrome_bridge.py`).
    4. Generates Gurmukhi Punjabi spoken summary and Markdown card.
    5. Dispatches non-blocking TTS audio via `playback_controller.speak_async()`.
    """
    query = extract_search_query(prompt_or_query)
    encoded_q = urllib.parse.quote_plus(query)
    google_url = f"https://www.google.com/search?q={encoded_q}"

    logger.info("Executing live web search for '%s' (raw prompt: '%s')", query, prompt_or_query)

    # 1. Fetch search snippets
    results = fetch_web_results(query, max_results=5)

    # 2. Open Google in Chrome
    browser_opened = False
    if open_browser:
        browser_opened, _ = launch_url_in_chrome(google_url)

    # 3. Synthesize Gurmukhi Punjabi spoken summary
    spoken_summary = synthesize_punjabi_summary(query, results)

    # 4. Format Markdown cards
    markdown_cards = build_markdown_result_cards(query, results, google_url)

    # 5. Non-blocking TTS playback
    if auto_speak and spoken_summary:
        try:
            from app.core.playback_controller import get_playback_controller
            get_playback_controller().speak_async(spoken_summary)
        except Exception as exc:
            logger.warning("TTS audio dispatch failed for web search: %s", exc)

    return {
        "ok": True,
        "query": query,
        "google_url": google_url,
        "results": results,
        "browser_opened": browser_opened,
        "spoken_summary": spoken_summary,
        "markdown_cards": markdown_cards,
        "message": spoken_summary,
    }
