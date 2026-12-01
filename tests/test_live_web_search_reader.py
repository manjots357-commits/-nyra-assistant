import pytest
from unittest.mock import patch, MagicMock

from app.automation.web_search_reader import (
    extract_search_query,
    fetch_web_results,
    synthesize_punjabi_summary,
    build_markdown_result_cards,
    search_web_and_summarize,
)
from app.ai.commands import COMMAND_REGISTRY
from app.ai.orchestrator import default_context


def test_extract_search_query_multilingual():
    """Verify clean extraction of search topic from diverse Punjabi, Gurmukhi, Hinglish, & English prompts."""
    prompts_and_expected = [
        ("ਨਾਇਰਾ ਗੂਗਲ ਚ ਜਾਓ AI agents ਸਰਚ ਕਰੋ ਤੇ ਮੈਨੂੰ ਦੱਸੋ ਇਸਦਾ ਕੀ ਰਿਜ਼ਲਟ ਆਇਆ ਵਾ", "AI agents"),
        ("ਗੂਗਲ ਤੇ python programming ਸਰਚ ਕਰਕੇ ਦੱਸੋ", "python programming"),
        ("google te search karo machine learning te result dasso", "machine learning"),
        ("search google for quantum computing and tell me the result", "quantum computing"),
        ("ਨਾਇਰਾ Cyber Singh ਬਾਰੇ ਸਰਚ ਕਰਕੇ ਦੱਸੋ", "Cyber Singh"),
        ("search for latest tech news and tell me the result", "latest tech news"),
    ]

    for prompt, expected in prompts_and_expected:
        extracted = extract_search_query(prompt)
        assert extracted.lower() == expected.lower(), f"Prompt '{prompt}' extracted '{extracted}' != '{expected}'"


def test_synthesize_punjabi_summary():
    """Verify natural Gurmukhi Punjabi synthesis from search snippets."""
    mock_results = [
        {
            "title": "Autonomous AI Agents in 2026",
            "snippet": "AI agents are software systems capable of perceiving their environment, reasoning, and taking autonomous actions to accomplish goals.",
            "url": "https://example.com/ai-agents",
        },
        {
            "title": "Top Agent Frameworks",
            "snippet": "A survey of modern multi-agent architectures and frameworks.",
            "url": "https://example.com/frameworks",
        },
    ]

    summary = synthesize_punjabi_summary("AI agents", mock_results)
    assert isinstance(summary, str)
    assert "ਮਨਜੋਤ ਜੀ" in summary
    assert "AI agents" in summary
    assert "Autonomous AI Agents in 2026" in summary
    assert "ਬ੍ਰਾਊਜ਼ਰ" in summary or "ਕਰੋਮ" in summary


def test_build_markdown_result_cards():
    """Verify rich Markdown cards generation for HUD console."""
    mock_results = [
        {
            "title": "Stanford AI Index 2026",
            "snippet": "Stanford University releases comprehensive 2026 AI report.",
            "url": "https://hai.stanford.edu/report",
        }
    ]
    google_url = "https://www.google.com/search?q=Stanford+AI"

    cards = build_markdown_result_cards("Stanford AI", mock_results, google_url)
    assert "### 🌐 Google Search Results: **Stanford AI**" in cards
    assert "[🔗 Open in Google Chrome](https://www.google.com/search?q=Stanford+AI)" in cards
    assert "[Stanford AI Index 2026](https://hai.stanford.edu/report)" in cards
    assert "Stanford University releases comprehensive" in cards


def test_search_web_and_summarize_workflow():
    """Verify full end-to-end workflow: query -> search -> Chrome -> summary -> speak_async."""
    mock_results = [
        {
            "title": "Machine Learning Breakthroughs 2026",
            "snippet": "Researchers announce breakthroughs in reasoning models.",
            "url": "https://example.com/ml",
        }
    ]

    with patch("app.automation.web_search_reader.fetch_web_results", return_value=mock_results) as mock_fetch, \
         patch("app.automation.web_search_reader.launch_url_in_chrome", return_value=(True, "Opened Chrome")) as mock_chrome, \
         patch("app.core.playback_controller.PlaybackController.speak_async") as mock_speak:

        res = search_web_and_summarize(
            "ਨਾਇਰਾ ਗੂਗਲ ਚ ਜਾਓ machine learning ਸਰਚ ਕਰੋ ਤੇ ਮੈਨੂੰ ਦੱਸੋ ਇਸਦਾ ਕੀ ਰਿਜ਼ਲਟ ਆਇਆ",
            open_browser=True,
            auto_speak=True,
        )

        assert res["ok"] is True
        assert res["query"] == "machine learning"
        assert "google.com/search?q=machine+learning" in res["google_url"]
        assert len(res["results"]) == 1
        assert res["browser_opened"] is True
        assert "ਮਨਜੋਤ ਜੀ" in res["spoken_summary"]
        assert "Machine Learning Breakthroughs 2026" in res["spoken_summary"]

        mock_fetch.assert_called_once_with("machine learning", max_results=5)
        mock_chrome.assert_called_once_with("https://www.google.com/search?q=machine+learning")
        mock_speak.assert_called_once_with(res["spoken_summary"])


def test_command_registry_matching_and_execution():
    """Verify command matching and execution via COMMAND_REGISTRY."""
    ctx = default_context()
    query = "ਨਾਇਰਾ ਗੂਗਲ ਚ ਜਾਓ AI agents ਸਰਚ ਕਰੋ ਤੇ ਮੈਨੂੰ ਦੱਸੋ ਇਸਦਾ ਕੀ ਰਿਜ਼ਲਟ ਆਇਆ ਵਾ"

    matched_cmd = None
    matched_match = None
    for cmd in COMMAND_REGISTRY:
        m = cmd.match(query)
        if m:
            matched_cmd = cmd
            matched_match = m
            break

    assert matched_cmd is not None
    assert matched_cmd.name == "live_web_search_and_summarize"

    mock_results = [
        {
            "title": "AI Agents Architecture",
            "snippet": "Overview of AI Agent teams and tool use.",
            "url": "https://example.com/agents",
        }
    ]

    with patch("app.automation.web_search_reader.fetch_web_results", return_value=mock_results), \
         patch("app.automation.web_search_reader.launch_url_in_chrome", return_value=(True, "Chrome opened")), \
         patch("app.core.playback_controller.PlaybackController.speak_async") as mock_speak:

        reply = matched_cmd.handle(matched_match, ctx)
        assert isinstance(reply, str)
        assert "ai agents" in reply.lower()
        assert "ਮਨਜੋਤ ਜੀ" in reply
        assert "https://example.com/agents" in reply
        # The orchestrator speaks the returned reply; the handler must not too.
        mock_speak.assert_not_called()


def test_fetch_web_results_live():
    """Verify live web results parser with a standard test query."""
    results = fetch_web_results("python programming", max_results=3)
    # If network is available, it should return at least 1 result
    assert isinstance(results, list)
    if results:
        assert "title" in results[0]
        assert "url" in results[0]
        assert results[0]["url"].startswith("http")

