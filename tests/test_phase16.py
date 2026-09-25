"""
Phase 16 tests: AI Story Engine (app/story/tools.py) -- the
provider-independent story-analysis boundary built on top of Phase 9's
existing Episode record (app/core/episodes.py).

Uses a throwaway SQLite database (tmp_path) for episode persistence,
exactly like test_phase9.py/test_phase15.py. Real desktop notifications
are always faked.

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
from app.core.config import settings  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.core.providers import ProviderResult  # noqa: E402
import app.story.tools as story_mod  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture
def unconfigured_ai(monkeypatch):
    """Points app.story.tools's settings at a fake with a blank
    AI_API_KEY. Settings is a frozen dataclass, so (like Phase 15's
    studio_root fixture) this replaces the module-local `settings` name
    inside app.story.tools rather than mutating the shared singleton."""
    fake_settings = dataclasses.replace(settings, ai_api_key="", ai_provider="anthropic")
    monkeypatch.setattr(story_mod, "settings", fake_settings)
    return fake_settings


@pytest.fixture
def configured_ai(monkeypatch):
    fake_settings = dataclasses.replace(settings, ai_api_key="fake-test-key", ai_provider="anthropic")
    monkeypatch.setattr(story_mod, "settings", fake_settings)
    return fake_settings


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod

    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


def _make_episode(episode_number=1, story_text="Once upon a time in Cyber City..."):
    from app.core.episodes import get_or_create_episode

    episode = get_or_create_episode(episode_number, "Test Episode")
    episode.story_text = story_text
    return episode


# =====================================================================
# Data model: Scene / StoryAnalysis
# =====================================================================

def test_scene_to_dict_from_dict_round_trip():
    scene = story_mod.Scene(
        scene_number=1,
        description="A hero appears",
        narration="Our hero arrives.",
        visual_direction="Wide shot, dawn light",
        image_prompt="a hero standing at dawn, cinematic",
        video_prompt="slow pan across the hero",
        estimated_duration_seconds=6.5,
    )
    restored = story_mod.Scene.from_dict(scene.to_dict())
    assert restored == scene


def test_story_analysis_to_dict_from_dict_round_trip():
    analysis = story_mod.StoryAnalysis(
        summary="A hero's journey.",
        characters=["Cyber Singh", "The Rival"],
        locations=["Cyber City"],
        scenes=[story_mod.Scene(scene_number=1, description="Intro")],
        provider="anthropic",
        generated_at="2026-01-01T00:00:00+00:00",
    )
    d = analysis.to_dict()
    assert d["scenes"][0]["scene_number"] == 1
    restored = story_mod.StoryAnalysis.from_dict(d)
    assert restored.summary == analysis.summary
    assert restored.characters == analysis.characters
    assert restored.scenes[0].description == "Intro"


def test_story_analysis_from_dict_handles_plain_dict_scenes():
    """Scenes stored on the Episode record round-trip through JSON as
    plain dicts, not Scene instances -- from_dict must accept both."""
    d = {"summary": "x", "characters": [], "locations": [], "scenes": [{"scene_number": 2}], "provider": "", "generated_at": ""}
    restored = story_mod.StoryAnalysis.from_dict(d)
    assert isinstance(restored.scenes[0], story_mod.Scene)
    assert restored.scenes[0].scene_number == 2


# =====================================================================
# validate_episode_for_story_analysis() / story_analysis_status_text()
# =====================================================================

def test_validate_flags_missing_story_text(episode_db):
    episode = _make_episode(story_text="")
    problems = story_mod.validate_episode_for_story_analysis(episode)
    assert any("story text" in p for p in problems)


def test_validate_passes_with_story_text(episode_db):
    episode = _make_episode(story_text="A real story.")
    assert story_mod.validate_episode_for_story_analysis(episode) == []


def test_story_analysis_status_text_not_analyzed(episode_db):
    episode = _make_episode()
    assert story_mod.story_analysis_status_text(episode) == "story not analyzed yet"


def test_story_analysis_status_text_singular_scene(episode_db):
    episode = _make_episode()
    episode.story_analysis = {"scenes": [{"scene_number": 1}]}
    assert story_mod.story_analysis_status_text(episode) == "story analysis complete (1 scene)"


def test_story_analysis_status_text_plural_scenes(episode_db):
    episode = _make_episode()
    episode.story_analysis = {"scenes": [{"scene_number": 1}, {"scene_number": 2}]}
    assert story_mod.story_analysis_status_text(episode) == "story analysis complete (2 scenes)"


# =====================================================================
# NullAIStoryProvider
# =====================================================================

def test_null_provider_not_configured_when_api_key_blank(unconfigured_ai):
    provider = story_mod.NullAIStoryProvider()
    assert provider.is_configured() is False
    result = provider.analyze_story("a story")
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert "AI_API_KEY" in result.message


def test_null_provider_not_implemented_when_configured(configured_ai):
    provider = story_mod.NullAIStoryProvider()
    assert provider.is_configured() is True
    result = provider.analyze_story("a story")
    assert result.status == "NOT_IMPLEMENTED"
    assert "anthropic" in result.message


@pytest.mark.parametrize("api_key", ["", "fake-key"])
def test_null_provider_never_returns_success(monkeypatch, api_key):
    """Regression guard, both configured and not."""
    fake_settings = dataclasses.replace(settings, ai_api_key=api_key, ai_provider="anthropic")
    monkeypatch.setattr(story_mod, "settings", fake_settings)
    result = story_mod.NullAIStoryProvider().analyze_story("a story")
    assert result.status != "SUCCESS"


# =====================================================================
# request_story_analysis()
# =====================================================================

def test_request_story_analysis_errors_when_story_text_missing(episode_db):
    episode = _make_episode(story_text="")
    result = story_mod.request_story_analysis(episode)
    assert result.status == "ERROR"
    assert "story text" in result.message


def test_request_story_analysis_delegates_to_provider_when_unconfigured(episode_db, unconfigured_ai):
    episode = _make_episode()
    result = story_mod.request_story_analysis(episode)
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert episode.story_analysis == {}


def test_request_story_analysis_never_mutates_episode_on_non_success(episode_db, configured_ai):
    episode = _make_episode()
    before_state = episode.state
    result = story_mod.request_story_analysis(episode)
    assert result.status == "NOT_IMPLEMENTED"
    assert episode.story_analysis == {}
    assert episode.state == before_state


def test_request_story_analysis_populates_episode_on_real_success(episode_db, monkeypatch):
    """Proves the SUCCESS wiring is real and tested, without faking
    NullAIStoryProvider itself -- exactly like Phase 12's tests proved
    the confirmation gate via a synthetic Command rather than a real
    destructive action."""

    class _FakeProvider(story_mod.AIStoryProvider):
        def is_configured(self):
            return True

        def analyze_story(self, story_text, episode_name=""):
            analysis = story_mod.StoryAnalysis(
                summary="Test summary",
                characters=["Hero"],
                locations=["City"],
                scenes=[story_mod.Scene(scene_number=1, description="Intro")],
                provider="fake",
                generated_at="2026-01-01T00:00:00+00:00",
            )
            return ProviderResult(status="SUCCESS", message="ok", data={"story_analysis": analysis.to_dict()})

    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeProvider())
    episode = _make_episode()
    result = story_mod.request_story_analysis(episode)
    assert result.status == "SUCCESS"
    assert episode.story_analysis["summary"] == "Test summary"
    assert episode.story_analysis["scenes"][0]["scene_number"] == 1


def test_request_story_analysis_errors_on_success_with_no_data(episode_db, monkeypatch):
    class _BrokenProvider(story_mod.AIStoryProvider):
        def is_configured(self):
            return True

        def analyze_story(self, story_text, episode_name=""):
            return ProviderResult(status="SUCCESS", message="ok", data={})

    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _BrokenProvider())
    episode = _make_episode()
    result = story_mod.request_story_analysis(episode)
    assert result.status == "ERROR"
    assert episode.story_analysis == {}


# =====================================================================
# Voice: episode_story_analyze
# =====================================================================

def test_episode_story_analyze_phrase_resolves_to_the_command():
    command, match = find_command("analyze episode 1 story")
    assert command is not None
    assert command.name == "episode_story_analyze"
    assert match.group("episode") == "1"


def test_handler_reports_not_prepared_for_unknown_episode(episode_db):
    result = execute_command("analyze episode 777 story")
    assert result.ok
    assert "has not been prepared" in result.response


def test_handler_reports_missing_story_text(episode_db):
    execute_command("prepare Cyber Singh episode 2")
    result = execute_command("analyze episode 2 story")
    assert result.ok
    assert "story text" in result.response


def test_handler_reports_provider_not_configured(episode_db, unconfigured_ai):
    execute_command("prepare Cyber Singh episode 3")
    from app.core.episodes import get_episode, save_episode

    episode = get_episode(3)
    episode.story_text = "A real story about Cyber Singh."
    save_episode(episode)

    result = execute_command("analyze episode 3 story")
    assert result.ok
    assert "PROVIDER_NOT_CONFIGURED" not in result.response  # spoken text, not the raw enum
    assert "AI_API_KEY" in result.response or "AI provider" in result.response


def test_handler_advances_state_and_persists_on_real_success(episode_db, monkeypatch):
    from app.core.episodes import EpisodeState, get_episode, save_episode

    class _FakeProvider(story_mod.AIStoryProvider):
        def is_configured(self):
            return True

        def analyze_story(self, story_text, episode_name=""):
            analysis = story_mod.StoryAnalysis(
                summary="s", characters=[], locations=[],
                scenes=[story_mod.Scene(scene_number=1), story_mod.Scene(scene_number=2)],
            )
            return ProviderResult(status="SUCCESS", message="ok", data={"story_analysis": analysis.to_dict()})

    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeProvider())

    execute_command("prepare Cyber Singh episode 4")
    episode = get_episode(4)
    episode.story_text = "A real story."
    save_episode(episode)

    result = execute_command("analyze episode 4 story")
    assert result.ok
    assert "2 scenes" in result.response

    reloaded = get_episode(4)
    assert reloaded.state == EpisodeState.ANALYSIS_COMPLETE
    assert len(reloaded.story_analysis["scenes"]) == 2


def test_episode_status_now_reports_story_clause(episode_db):
    execute_command("prepare Cyber Singh episode 5")
    result = execute_command("check episode 5")
    assert result.ok
    assert "story not analyzed yet" in result.response


# =====================================================================
# Security / registry consistency
# =====================================================================

def test_episode_story_analyze_is_low_risk_in_both_registry_and_permissions():
    command = next(c for c in COMMAND_REGISTRY if c.name == "episode_story_analyze")
    assert command.permission == PermissionLevel.LOW_RISK
    assert DEFAULT_TOOL_LEVELS["episode_story_analyze"] == PermissionLevel.LOW_RISK


def test_episode_story_analyze_registered_exactly_once():
    names = [c.name for c in COMMAND_REGISTRY if c.name == "episode_story_analyze"]
    assert len(names) == 1


def test_episode_story_analyze_does_not_require_confirmation():
    command = next(c for c in COMMAND_REGISTRY if c.name == "episode_story_analyze")
    assert not command.permission.requires_confirmation


def test_story_tools_module_has_no_shell_or_network_calls():
    """Regression guard: no real AI client exists yet -- no subprocess,
    no network client, no eval/exec anywhere in this module."""
    import inspect

    source = inspect.getsource(story_mod)
    for forbidden in ("subprocess", "socket", "requests.", "urllib", "eval(", "exec(", "shell=True"):
        assert forbidden not in source


def test_null_provider_source_never_hardcodes_a_success_status():
    """Regression guard: NullAIStoryProvider's own analyze_story() body
    must never contain the literal "SUCCESS" -- only request_story_analysis()
    (a separate function, checked above) is allowed to branch on it."""
    import inspect

    source = inspect.getsource(story_mod.NullAIStoryProvider)
    assert "SUCCESS" not in source


# =====================================================================
# Backward compatibility with Phase 9-15 episode records
# =====================================================================

def test_episode_from_dict_without_story_analysis_key_still_works():
    """Simulates a row persisted before Phase 16 added the field."""
    from app.core.episodes import Episode, EpisodeState

    old_dict = {
        "episode_id": "episode-9",
        "episode_number": 9,
        "episode_name": "Pre-Phase-16",
        "state": EpisodeState.STORY_RECEIVED.value,
        "story_text": "",
        "video_path": "", "thumbnail_path": "", "title": "", "description": "",
        "caption": "", "hashtags": [], "tags": [], "platform_metadata": {},
        "youtube_status": "NOT_READY", "social_posts": {},
        "created_at": "", "updated_at": "",
    }
    episode = Episode.from_dict(old_dict)
    assert episode.story_analysis == {}
