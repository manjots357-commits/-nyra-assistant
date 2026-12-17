"""
Phase 26 Test Suite: CYBER SINGH Universal Knowledge + Control Center.

Verifies:
1. Cyber Singh Knowledge Base:
   - Source of truth: E:\\CYBER SINGH\\CYBER SINGH (and fallback)
   - Scripts, story texts, visual identity references, character bible, scenes
   - Honest "not found" reporting (zero hallucination)
2. Episode Registry:
   - Unifies source library, workspaces, and SQLite database
   - Reuses EpisodeState (no second state machine)
   - Range summaries and detailed episode summaries
3. Non-Secret Connected Accounts & Redaction:
   - Channel info, website URL, social handles
   - Strict secret pattern redaction
4. Universal Search (4-Layer Hierarchy):
   - Layer 1: Workspace search (last generated video/image, final exports)
   - Layer 2: Source library (scripts, scenes, armor references, story lore)
   - Layer 3: Project registry (episode status, multi-episode range summary)
   - Layer 4: Website / browser services (episode page URLs, channel info)
   - Honest not-found responses
5. Session Context & "hun is ton video banao":
   - Context tracking (active episode, scene, image, video)
   - Dispatches unambiguously when active scene is present
   - Fails closed when no active scene is present
6. Command Routing & Voice Dispatch:
   - "labh" search queries
   - "meri website kholo" / "open my website"
   - "eh page check karo" / "check this page"
   - "Episode 1 baare dass" / "Episode 1 ton 6 summary"
   - len(COMMAND_REGISTRY) >= 61 preserved (later phases append more)
"""
from __future__ import annotations

import os
from pathlib import Path
import pytest

from app.ai.commands import COMMAND_REGISTRY
from app.ai.orchestrator import CommandContext, find_command
from app.core.episodes import Episode, EpisodeState, get_or_create_episode, save_episode
from app.core.episode_studio import resolve_episode_workspace_root
import app.command_center.tools as cc_tools
from app.knowledge.accounts import (
    get_connected_accounts_metadata,
    get_website_url,
    get_youtube_channel_info,
    redact_secrets,
)
from app.knowledge.base import (
    CyberSinghKnowledgeBase,
    EpisodeLore,
    get_knowledge_base,
)
from app.knowledge.registry import (
    EpisodeRecord,
    EpisodeRegistry,
    get_episode_registry,
)
from app.knowledge.search import (
    SearchResult,
    UniversalSearch,
    get_universal_search,
)
from app.knowledge.session import (
    SessionContext,
    get_session_context,
    reset_session_context,
)


@pytest.fixture(autouse=True)
def clean_session_context():
    """Ensure every test begins and ends with an empty session context."""
    reset_session_context()
    yield
    reset_session_context()


@pytest.fixture
def isolated_knowledge_base(tmp_path):
    """Creates a temporary isolated Cyber Singh library directory structure."""
    lib_root = tmp_path / "CYBER_SINGH_TEST_LIB"
    story_dir = lib_root / "CYBER SINGH STORY" / "episode 4"
    story_dir.mkdir(parents=True, exist_ok=True)
    script_file = story_dir / "Episode_4_Script.md"
    script_file.write_text(
        "# Episode 4: The Cyber Awakening\n\n"
        "## Synopsis\nCyber Singh activates his cybernetic armor to defend Neo-Amritsar.\n\n"
        "## Scene 1: Armor Boot Sequence\nCyber Singh stands in the sanctuary as energy conduits hum.\n"
        "## Scene 2: The Attack\nEnemy drones descend on the city center.\n",
        encoding="utf-8",
    )

    ep_video_dir = lib_root / "CYBER SINGH EPISODE" / "episode 4"
    ep_video_dir.mkdir(parents=True, exist_ok=True)
    (ep_video_dir / "scene_1.mp4").write_bytes(b"\x00\x00\x00 ftypmp42")

    kb = CyberSinghKnowledgeBase(root_path=lib_root)
    kb.index(force=True)
    return kb


# =====================================================================
# 1. Cyber Singh Knowledge Base Tests
# =====================================================================

def test_phase26_knowledge_base_indexes_and_discovers_scripts(isolated_knowledge_base):
    kb = isolated_knowledge_base
    assert 4 in kb.list_known_episodes()
    lore = kb.get_episode_lore(4)
    assert lore is not None
    assert lore.episode_number == 4
    assert "The Cyber Awakening" in lore.title
    assert "Cyber Singh activates" in lore.synopsis
    assert lore.script_path is not None
    assert Path(lore.script_path).name == "Episode_4_Script.md"
    assert len(lore.scenes) == 2
    assert lore.scenes[0]["scene_number"] == 1


def test_phase26_knowledge_base_discovers_videos(isolated_knowledge_base):
    kb = isolated_knowledge_base
    assets = kb.find_scene_asset(4, 1, asset_type="video")
    assert len(assets) == 1
    assert "scene_1.mp4" in assets[0]


def test_phase26_knowledge_base_character_references(isolated_knowledge_base):
    kb = isolated_knowledge_base
    ref = kb.get_character_reference("armor")
    assert "armor" in ref["topic"]
    assert "Nanotech chestplate" in ref["detail"]

    turban_ref = kb.get_character_reference("turban")
    assert "Patiala-shahi" in turban_ref["detail"]


def test_phase26_knowledge_base_honest_not_found(isolated_knowledge_base):
    kb = isolated_knowledge_base
    # Nonexistent episode
    assert kb.get_episode_lore(99) is None
    syn = kb.get_episode_synopsis(99)
    assert "No story information found" in syn
    assert kb.find_episode_script(99) is None
    assert kb.find_scene_asset(99, 1) == []


# =====================================================================
# 2. Episode Registry Tests
# =====================================================================

def test_phase26_registry_builds_record(isolated_knowledge_base, tmp_path, monkeypatch):
    registry = EpisodeRegistry()
    registry._kb = isolated_knowledge_base

    rec = registry.get_episode_record(4)
    assert rec.episode_number == 4
    assert "The Cyber Awakening" in rec.title
    assert rec.script_location is not None
    assert isinstance(rec.state, EpisodeState)

    summary = registry.summarize_episode(4)
    assert "Episode 4" in summary
    assert "The Cyber Awakening" in summary


def test_phase26_registry_summarize_range(isolated_knowledge_base):
    registry = EpisodeRegistry()
    registry._kb = isolated_knowledge_base

    range_summary = registry.summarize_range(1, 4)
    assert "Cyber Singh Story Summary" in range_summary
    assert "Episode 4" in range_summary


# =====================================================================
# 3. Non-Secret Connected Accounts & Secret Redaction Tests
# =====================================================================

def test_phase26_accounts_metadata_never_leaks_secrets():
    meta = get_connected_accounts_metadata()
    assert meta["domain"]["url"] == "https://cybersingh.in"
    assert any(ch.get("handle") == "@cybersinghai" for ch in meta["social"]["youtube"])
    assert "api_key" not in meta
    assert "password" not in meta
    assert "token" not in meta


def test_phase26_secret_redaction():
    dirty = {
        "user": "cybersingh",
        "api_key": "super_secret_12345",
        "password": "mypassword",
        "nested": {
            "oauth_token": "token_abc",
            "safe_field": "hello world",
        },
        "list_items": ["safe", "token=secret_val"],
    }
    cleaned = redact_secrets(dirty)
    assert cleaned["api_key"] == "[REDACTED]"
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["nested"]["oauth_token"] == "[REDACTED]"
    assert cleaned["nested"]["safe_field"] == "hello world"
    assert cleaned["list_items"][1] == "[REDACTED]"


# =====================================================================
# 4. Universal Search Hierarchy Tests
# =====================================================================

def test_phase26_search_finds_script(isolated_knowledge_base):
    search = UniversalSearch(kb=isolated_knowledge_base)
    result = search.search("Episode 4 di script labh")
    assert result.found is True
    assert result.category == "library"
    assert result.resource_type == "script"
    assert "Episode_4_Script.md" in (result.path or "")


def test_phase26_search_script_not_found(isolated_knowledge_base):
    search = UniversalSearch(kb=isolated_knowledge_base)
    result = search.search("Episode 99 di script labh")
    assert result.found is False
    assert result.category == "not_found"
    assert "No script found for Episode 99" in result.message


def test_phase26_search_armor_reference(isolated_knowledge_base):
    search = UniversalSearch(kb=isolated_knowledge_base)
    result = search.search("Cyber Singh da armor reference labh")
    assert result.found is True
    assert result.category == "library"
    assert result.resource_type == "character_reference"
    # Plain lookups now get a concise Gurmukhi summary; the raw armor
    # prompt detail is only returned when a "prompt" is asked for.
    assert "cybersingh.in" in result.message
    prompt_result = search.search("Cyber Singh armor prompt")
    assert "Nanotech chestplate" in prompt_result.message


def test_phase26_search_website_page(isolated_knowledge_base):
    search = UniversalSearch(kb=isolated_knowledge_base)
    result = search.search("meri website te Episode 9 page labh")
    assert result.found is True
    assert result.category == "browser"
    assert result.resource_type == "website"
    assert result.url == "https://cybersingh.in/episodes/9"


def test_phase26_search_finds_last_generated_workspace_assets(tmp_path, monkeypatch):
    ws11 = tmp_path / "episodes" / "episode-11"
    vids_dir = ws11 / "videos"
    vids_dir.mkdir(parents=True, exist_ok=True)
    test_mp4 = vids_dir / "scene_1.mp4"
    test_mp4.write_bytes(b"\x00\x00\x00 ftypmp42")

    imgs_dir = ws11 / "images"
    imgs_dir.mkdir(parents=True, exist_ok=True)
    test_png = imgs_dir / "scene_1.png"
    test_png.write_bytes(b"\x89PNG\r\n\x1a\n")

    monkeypatch.setattr("app.knowledge.search.resolve_episode_workspace_root", lambda ep: ws11 if ep == 11 else tmp_path / "episodes" / f"episode-{ep}")

    search = UniversalSearch()
    v_res = search.search("last generated video labh")
    assert v_res.found is True
    assert v_res.category == "workspace"
    assert v_res.resource_type == "video"
    assert "scene_1.mp4" in (v_res.path or "")

    # Session context was updated!
    ctx = get_session_context()
    assert ctx.active_episode == 11
    assert ctx.active_scene == 1

    i_res = search.search("last generated image labh")
    assert i_res.found is True
    assert i_res.category == "workspace"
    assert i_res.resource_type == "image"
    assert "scene_1.png" in (i_res.path or "")


# =====================================================================
# 5. Session Context Awareness & "hun is ton video banao" Tests
# =====================================================================

def test_phase26_session_context_awareness():
    ctx = get_session_context()
    assert not ctx.has_active_scene()

    ctx.set_active_scene(11, 2, image_path="/path/to/img.png")
    assert ctx.has_active_scene()
    assert ctx.active_episode == 11
    assert ctx.active_scene == 2
    assert ctx.active_image == "/path/to/img.png"

    reset_session_context()
    assert not get_session_context().has_active_scene()


def test_phase26_hun_is_ton_video_banao_uses_active_scene():
    ctx = get_session_context()
    ctx.set_active_scene(11, 1)

    cmd, match = find_command("hun is ton video banao")
    assert cmd is not None
    assert cmd.name == "episode_image_to_video_ambiguous"

    called_with = []

    def mock_command_center_image_to_video(ep, sc):
        called_with.append((ep, sc))
        return f"Dispatched video generation for ep {ep} scene {sc}"

    command_ctx = CommandContext(
        open_application=lambda app: None,
        open_url=lambda url: None,
        open_folder=lambda f: None,
        downloads_path=lambda: Path("."),
        get_system_status=lambda: {},
        now=lambda: None,
        browser_open=lambda: None,
        browser_close=lambda: None,
        browser_navigate=lambda t: None,
        browser_search=lambda q: None,
        browser_read_page=lambda: "",
        browser_scroll=lambda d: None,
        browser_get_info=lambda: {},
        file_create_folder=lambda f: None,
        file_create=lambda p, c: None,
        file_list=lambda p: [],
        file_read=lambda p: "",
        file_move=lambda s, d: None,
        automation_open_vscode=lambda p: None,
        automation_git_status=lambda p: "",
        automation_git_pull=lambda p: "",
        automation_run_tests=lambda p: None,
        automation_run_build=lambda p: None,
        episode_prepare=lambda e: "",
        episode_status=lambda e: "",
        youtube_check_ready=lambda e: "",
        youtube_prepare_upload=lambda e: "",
        social_prepare_posts=lambda e: "",
        memory_remember=lambda k, v: None,
        memory_recall=lambda k: "",
        memory_forget=lambda k: None,
        memory_list=lambda: [],
        episode_workspace_create=lambda e: "",
        episode_story_analyze=lambda e: "",
        command_center_run_stage=lambda e, s, sc=None: "",
        command_center_run_pipeline=lambda e: "",
        command_center_status=lambda e: "",
        command_center_image_to_video=mock_command_center_image_to_video,
        command_center_publish=lambda e: "",
        command_center_generate_metadata_fields=lambda e, f: "",
        command_center_request_platform_publish=lambda e, p: "",
        command_center_approve_platform_publish=lambda e, p: "",
        command_center_cancel_platform_publish=lambda e, p: "",
        command_center_approval_preview=lambda e, p: "",
        command_center_set_visibility=lambda e, v: "",
        app_launch_verified=lambda key: {"outcome": "already_running"},
        app_is_running=lambda key: False,
        cyber_singh_folder_path=lambda: "",
        youtube_open_verified=lambda: {"outcome": "request_sent"},
    )

    result = cmd.handle(match, command_ctx)
    assert called_with == [(11, 1)]
    assert "ep 11 scene 1" in result


def test_phase26_is_image_ton_video_banao_without_context_fails_closed():
    reset_session_context()
    cmd, match = find_command("is image ton video banao")
    assert cmd is not None
    assert cmd.name == "episode_image_to_video_ambiguous"

    called_with = []

    def mock_command_center_image_to_video(ep, sc):
        called_with.append((ep, sc))
        return "Which episode and scene's image would you like to use?"

    command_ctx = CommandContext(
        open_application=lambda app: None,
        open_url=lambda url: None,
        open_folder=lambda f: None,
        downloads_path=lambda: Path("."),
        get_system_status=lambda: {},
        now=lambda: None,
        browser_open=lambda: None,
        browser_close=lambda: None,
        browser_navigate=lambda t: None,
        browser_search=lambda q: None,
        browser_read_page=lambda: "",
        browser_scroll=lambda d: None,
        browser_get_info=lambda: {},
        file_create_folder=lambda f: None,
        file_create=lambda p, c: None,
        file_list=lambda p: [],
        file_read=lambda p: "",
        file_move=lambda s, d: None,
        automation_open_vscode=lambda p: None,
        automation_git_status=lambda p: "",
        automation_git_pull=lambda p: "",
        automation_run_tests=lambda p: None,
        automation_run_build=lambda p: None,
        episode_prepare=lambda e: "",
        episode_status=lambda e: "",
        youtube_check_ready=lambda e: "",
        youtube_prepare_upload=lambda e: "",
        social_prepare_posts=lambda e: "",
        memory_remember=lambda k, v: None,
        memory_recall=lambda k: "",
        memory_forget=lambda k: None,
        memory_list=lambda: [],
        episode_workspace_create=lambda e: "",
        episode_story_analyze=lambda e: "",
        command_center_run_stage=lambda e, s, sc=None: "",
        command_center_run_pipeline=lambda e: "",
        command_center_status=lambda e: "",
        command_center_image_to_video=mock_command_center_image_to_video,
        command_center_publish=lambda e: "",
        command_center_generate_metadata_fields=lambda e, f: "",
        command_center_request_platform_publish=lambda e, p: "",
        command_center_approve_platform_publish=lambda e, p: "",
        command_center_cancel_platform_publish=lambda e, p: "",
        command_center_approval_preview=lambda e, p: "",
        command_center_set_visibility=lambda e, v: "",
        app_launch_verified=lambda key: {"outcome": "already_running"},
        app_is_running=lambda key: False,
        cyber_singh_folder_path=lambda: "",
        youtube_open_verified=lambda: {"outcome": "request_sent"},
    )

    result = cmd.handle(match, command_ctx)
    assert called_with == [(None, None)]
    assert "Which episode and scene" in result


# =====================================================================
# 6. Spoken Command Pattern Matching & Compatibility
# =====================================================================

@pytest.mark.parametrize("phrase,expected_cmd", [
    ("Episode 9 di script labh", "browser_search"),
    ("Cyber Episode 9 labh", "browser_search"),
    ("Cyber Singh da armor reference labh", "browser_search"),
    ("last generated video labh", "browser_search"),
    ("meri website te Episode 9 page labh", "browser_search"),
    ("Cyber meri website kholo", "open_url"),
    ("meri website kholo", "open_url"),
    ("open my website", "open_url"),
    ("Cyber eh page check karo", "browser_read_page"),
    ("eh page check karo", "browser_read_page"),
    ("check this page", "browser_read_page"),
    ("Episode 1 baare dass", "episode_status"),
    ("Episode 4 ch ki hoya", "episode_status"),
    ("Episode 1 ton 6 summary", "episode_status"),
    ("Cyber Episode 4 check karo", "episode_status"),
    ("hun is ton video banao", "episode_image_to_video_ambiguous"),
])
def test_phase26_spoken_phrases_resolve_to_correct_commands(phrase, expected_cmd):
    cmd, match = find_command(phrase)
    assert cmd is not None, f"Phrase '{phrase}' matched no command"
    assert cmd.name == expected_cmd, f"Phrase '{phrase}' matched {cmd.name}, expected {expected_cmd}"


def test_phase26_command_registry_length_preserved():
    """Confirms len(COMMAND_REGISTRY) is at least the 61 Phase 26 itself
    added nothing beyond -- later phases (23) have since appended more,
    which this test deliberately does not try to freeze (that's
    test_phase14.py's job); it only proves Phase 26 didn't shrink or
    reorder anything below this floor."""
    assert len(COMMAND_REGISTRY) >= 61
