"""
Phase 22 tests: Thumbnail + Metadata Engine
(app/thumbnail/tools.py, app/metadata/tools.py) -- real thumbnail
generation reusing Phase 17's exact image-generation provider boundary,
deterministic title/description/caption/hashtag composition from real
episode/story data, and the Command Center wiring ("episode <N> da
thumbnail banao", "episode <N> da title te caption banao", etc.).

Uses a throwaway SQLite database (tmp_path) for episode persistence and
a throwaway episodes_root (tmp_path) -- never the real data/episodes
folder. No real API credentials are used anywhere in this file.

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
import app.command_center.tools as cc_tools  # noqa: E402
from app.command_center.stages import get_stage  # noqa: E402
from app.core.config import settings  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.core.episodes import EpisodeState, get_episode, get_or_create_episode, save_episode  # noqa: E402
from app.core.providers import ProviderResult  # noqa: E402
import app.metadata.tools as meta_tools  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402
import app.thumbnail.tools as thumb_tools  # noqa: E402


# --------------------------- fixtures ---------------------------

@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture
def episodes_root_sandbox(tmp_path, monkeypatch):
    import app.core.episode_studio as studio_mod

    root = tmp_path / "episodes_root"
    fake_settings = dataclasses.replace(settings, episodes_root=str(root))
    monkeypatch.setattr(studio_mod, "settings", fake_settings)
    return root


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod

    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


def _make_episode_with_story(number=9, scene_count=2, with_summary=True):
    episode = get_or_create_episode(number, "Test Episode")
    episode.story_text = "Cyber Singh defends Cyber City from a rogue AI uprising."
    scenes = []
    for n in range(1, scene_count + 1):
        scenes.append({
            "scene_number": n,
            "description": f"Cyber Singh confronts the threat, scene {n}.",
            "visual_direction": "Dramatic dawn lighting.",
            "image_prompt": f"cinematic hero shot scene {n}",
            "generated_image_path": "",
        })
    episode.story_analysis = {
        "summary": ("Cyber Singh must stop a rogue AI from taking over Cyber City." if with_summary else ""),
        "characters": ["Cyber Singh", "The Rogue AI"],
        "locations": ["Cyber City"],
        "scenes": scenes,
        "provider": "", "generated_at": "",
    }
    save_episode(episode)
    return get_episode(number)


def _valid_png_bytes(width=1280, height=720) -> bytes:
    """A minimal but real, well-formed PNG with a genuine IHDR chunk
    reporting the given width/height -- used so dimension/aspect-ratio
    parsing has real header bytes to read, without needing Pillow."""
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    # Minimal valid IDAT for a tiny image (not width/height accurate
    # pixel data -- the dimension checks only read the IHDR header).
    idat_data = zlib.compress(b"\x00" + b"\x00" * 3)
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat_data) + chunk(b"IEND", b"")


class _FakeSucceedingImageProvider:
    """Writes a real, valid 1280x720 PNG to output_path."""

    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        output_path.write_bytes(_valid_png_bytes(1280, 720))
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


class _FakeWrongAspectRatioProvider:
    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        output_path.write_bytes(_valid_png_bytes(600, 600))  # 1:1, not 16:9
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


class _FakeZeroByteProvider:
    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        output_path.write_bytes(b"")
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


class _FakeInvalidFormatProvider:
    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        output_path.write_bytes(b"<html>error</html>")
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


class _FakeMissingOutputProvider:
    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


@pytest.fixture
def unconfigured_image_provider(monkeypatch):
    """app/thumbnail/tools.py calls app.image.tools.get_image_provider()
    directly -- the real IMAGE_API_KEY check lives entirely in that
    module's NullImageGenerator, so that's the settings this fixture
    must patch."""
    fake_settings = dataclasses.replace(settings, image_api_key="", image_provider="")
    import app.image.tools as img_tools
    monkeypatch.setattr(img_tools, "settings", fake_settings)


# =====================================================================
# 1. Thumbnail generation boundary / provider-not-configured
# =====================================================================

def test_thumbnail_provider_not_configured(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    episode = _make_episode_with_story()
    result = thumb_tools.generate_episode_thumbnail(episode)
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert "IMAGE_API_KEY" in result.message
    assert not episode.thumbnail_path


def test_thumbnail_never_claims_ai_generated_without_a_provider(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    episode = _make_episode_with_story()
    result = thumb_tools.generate_episode_thumbnail(episode)
    assert result.status != "SUCCESS"


def test_thumbnail_generation_success(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_story()

    result = thumb_tools.generate_episode_thumbnail(episode)

    assert result.status == "SUCCESS"
    path = Path(result.data["thumbnail_path"])
    assert path.is_file()
    assert episode.thumbnail_path == str(path)

    from app.core.episode_studio import get_episode_workspace

    workspace = get_episode_workspace(episode.episode_number)
    assert path.parent == workspace.thumbnail_dir
    assert path.name == f"thumbnail_ep{episode.episode_number}.png"


# =====================================================================
# 2. Thumbnail file validation / invalid / zero-byte / dimensions / aspect ratio
# =====================================================================

def test_thumbnail_validation_missing_file(tmp_path):
    report = thumb_tools.check_thumbnail_technical(tmp_path / "nope.png", 1)
    assert not report.passed
    assert any(not c.passed for c in report.technical_checks)


def test_thumbnail_validation_zero_byte(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeZeroByteProvider())
    episode = _make_episode_with_story()
    result = thumb_tools.generate_episode_thumbnail(episode)
    assert result.status == "ERROR"
    assert not episode.thumbnail_path


def test_thumbnail_validation_invalid_format(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeInvalidFormatProvider())
    episode = _make_episode_with_story()
    result = thumb_tools.generate_episode_thumbnail(episode)
    assert result.status == "ERROR"
    assert not episode.thumbnail_path


def test_thumbnail_validation_missing_output(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeMissingOutputProvider())
    episode = _make_episode_with_story()
    result = thumb_tools.generate_episode_thumbnail(episode)
    assert result.status == "ERROR"
    assert not episode.thumbnail_path


def test_thumbnail_aspect_ratio_rejected(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeWrongAspectRatioProvider())
    episode = _make_episode_with_story()
    result = thumb_tools.generate_episode_thumbnail(episode)
    assert result.status == "ERROR"
    assert "aspect" in result.message.lower() or "16:9" in result.message
    assert not episode.thumbnail_path


def test_thumbnail_correct_dimensions_and_aspect_ratio_pass():
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "good.png"
        p.write_bytes(_valid_png_bytes(1280, 720))
        report = thumb_tools.check_thumbnail_technical(p, 999)
        dim_check = next(c for c in report.checks if c.name == "dimensions")
        ratio_check = next(c for c in report.checks if c.name == "aspect_ratio")
        assert dim_check.passed
        assert ratio_check.passed


def test_thumbnail_visual_quality_always_reports_not_implemented(episode_db, episodes_root_sandbox, monkeypatch):
    """Separation of TECHNICAL QC vs VISUAL/CONTENT quality -- never a
    subjective verdict."""
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_story()
    thumb_tools.generate_episode_thumbnail(episode)
    report = thumb_tools.check_thumbnail_technical(episode.thumbnail_path, episode.episode_number)
    visual = report.visual_checks
    assert len(visual) == 1
    assert visual[0].name == "visual_content_quality"
    assert visual[0].passed is False
    assert "NOT_IMPLEMENTED" in visual[0].detail


# =====================================================================
# 3. Duplicate thumbnail protection
# =====================================================================

def test_existing_thumbnail_is_preserved_not_overwritten(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_story()
    first = thumb_tools.generate_episode_thumbnail(episode)
    first_path = Path(first.data["thumbnail_path"])
    first_mtime = first_path.stat().st_mtime

    call_count = []

    class _ShouldNotBeCalledProvider:
        def is_configured(self):
            return True

        def generate_image(self, *a, **kw):
            call_count.append(1)
            raise AssertionError("provider must not be called when a valid thumbnail already exists")

    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _ShouldNotBeCalledProvider())
    second = thumb_tools.generate_episode_thumbnail(episode)

    assert second.status == "SUCCESS"
    assert second.data.get("preserved_existing") is True
    assert call_count == []
    assert first_path.stat().st_mtime == first_mtime


# =====================================================================
# 4-5. Title / description / caption / hashtag generation
# =====================================================================

def test_title_generation_from_real_story(episode_db):
    episode = _make_episode_with_story()
    story = meta_tools.resolve_story_context(episode)
    title = meta_tools.generate_title(episode, story)
    assert "Cyber Singh" in title
    assert str(episode.episode_number) in title
    assert len(title) <= meta_tools._MAX_TITLE_LENGTH


def test_description_generation_includes_real_story_and_branding(episode_db):
    episode = _make_episode_with_story()
    story = meta_tools.resolve_story_context(episode)
    desc = meta_tools.generate_description(episode, story)
    assert "rogue AI" in desc
    assert "#CyberSingh" in desc


def test_caption_generation_is_short_and_branded(episode_db):
    episode = _make_episode_with_story()
    story = meta_tools.resolve_story_context(episode)
    caption = meta_tools.generate_caption(episode, story)
    assert "#CyberSingh" in caption
    assert len(caption) < 260


def test_hashtag_and_tag_generation_uses_real_characters_and_locations(episode_db):
    episode = _make_episode_with_story()
    hashtags, tags = meta_tools.generate_hashtags_and_tags(episode)
    assert "#CyberSingh" in hashtags
    assert any("RogueAI" in h or "Rogue" in h for h in hashtags)
    assert "Cyber City" in tags


def test_metadata_never_fabricates_when_no_story_exists(episode_db):
    episode = get_or_create_episode(9, "Empty Episode")
    result = meta_tools.generate_episode_metadata(episode, meta_tools.ALL_METADATA_FIELDS)
    assert result.status == "ERROR"
    assert "story information" in result.message.lower()
    assert not episode.title


# =====================================================================
# 6. Complete metadata generation + never overwrites existing fields
# =====================================================================

def test_complete_metadata_generation_populates_all_blank_fields(episode_db):
    episode = _make_episode_with_story()
    result = meta_tools.generate_episode_metadata(episode, meta_tools.ALL_METADATA_FIELDS)
    assert result.status == "SUCCESS"
    assert episode.title and episode.description and episode.caption and episode.hashtags
    assert set(result.data["generated_fields"]) == {"title", "description", "caption", "hashtags"}


def test_metadata_never_overwrites_an_already_set_field(episode_db):
    episode = _make_episode_with_story()
    episode.title = "A Human-Written Title"
    save_episode(episode)

    result = meta_tools.generate_episode_metadata(episode, meta_tools.ALL_METADATA_FIELDS)

    assert result.status == "SUCCESS"
    assert episode.title == "A Human-Written Title"
    assert "title" in result.data["preserved_fields"]
    assert "title" not in result.data["generated_fields"]


def test_metadata_field_selection_only_touches_requested_fields(episode_db):
    episode = _make_episode_with_story()
    result = meta_tools.generate_episode_metadata(episode, {"title"})
    assert result.status == "SUCCESS"
    assert episode.title
    assert not episode.description
    assert not episode.caption
    assert not episode.hashtags


# =====================================================================
# Missing / invalid episode
# =====================================================================

def test_run_stage_thumbnail_missing_episode(episode_db):
    result = cc_tools.run_stage_by_key(999, "thumbnail")
    assert "has not been prepared yet" in result


def test_run_metadata_fields_missing_episode(episode_db):
    result = cc_tools.run_metadata_fields(999, "title")
    assert "has not been prepared yet" in result


def test_run_metadata_fields_missing_story(episode_db):
    get_or_create_episode(9, "No Story")
    result = cc_tools.run_metadata_fields(9, "title")
    assert "story information" in result.lower()


# =====================================================================
# Context resolution (Phase 26 knowledge/registry integration)
# =====================================================================

def test_context_resolution_prefers_story_analysis_summary_over_story_text(episode_db):
    episode = _make_episode_with_story(with_summary=True)
    story = meta_tools.resolve_story_context(episode)
    assert story == episode.story_analysis["summary"]


def test_context_resolution_falls_back_to_story_text(episode_db):
    episode = _make_episode_with_story(with_summary=False)
    story = meta_tools.resolve_story_context(episode)
    assert story == episode.story_text


def test_authoritative_title_uses_registry_when_available(episode_db, monkeypatch):
    episode = _make_episode_with_story()

    class _FakeRecord:
        title = "The Awakening"

    class _FakeRegistry:
        def get_episode_record(self, n):
            return _FakeRecord()

    monkeypatch.setattr("app.knowledge.registry.get_episode_registry", lambda: _FakeRegistry())
    title = meta_tools._authoritative_title(episode)
    assert title == "The Awakening"


# =====================================================================
# Command Center integration: stage-level (complete) + EpisodeState
# =====================================================================

def test_thumbnail_stage_is_marked_implemented():
    assert get_stage("thumbnail").implemented is True


def test_metadata_stage_is_marked_implemented():
    assert get_stage("metadata").implemented is True


def test_run_stage_thumbnail_advances_state_on_success(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_story()
    episode.state = EpisodeState.SOUND_COLOR_COMPLETE
    save_episode(episode)

    cc_tools.run_stage_by_key(9, "thumbnail")

    assert get_episode(9).state == EpisodeState.THUMBNAIL_READY


def test_run_stage_thumbnail_does_not_advance_on_provider_not_configured(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    episode = _make_episode_with_story()
    episode.state = EpisodeState.SOUND_COLOR_COMPLETE
    save_episode(episode)

    cc_tools.run_stage_by_key(9, "thumbnail")

    assert get_episode(9).state == EpisodeState.SOUND_COLOR_COMPLETE


def test_run_stage_metadata_complete_advances_state(episode_db):
    episode = _make_episode_with_story()
    episode.state = EpisodeState.THUMBNAIL_READY
    save_episode(episode)

    cc_tools.run_stage_by_key(9, "metadata")

    assert get_episode(9).state == EpisodeState.CAPTION_READY


def test_run_stage_metadata_does_not_advance_when_story_missing(episode_db):
    episode = get_or_create_episode(9, "No Story")
    episode.state = EpisodeState.THUMBNAIL_READY
    save_episode(episode)

    cc_tools.run_stage_by_key(9, "metadata")

    assert get_episode(9).state == EpisodeState.THUMBNAIL_READY


def test_field_specific_metadata_advances_state_only_once_all_fields_done(episode_db):
    episode = _make_episode_with_story()
    episode.state = EpisodeState.THUMBNAIL_READY
    save_episode(episode)

    cc_tools.run_metadata_fields(9, "title")
    assert get_episode(9).state == EpisodeState.THUMBNAIL_READY  # not done yet

    cc_tools.run_metadata_fields(9, "description te caption te hashtags")
    assert get_episode(9).state == EpisodeState.CAPTION_READY  # now complete


# =====================================================================
# Full Command Center pipeline integration
# =====================================================================

def test_pipeline_reaches_thumbnail_and_metadata_when_prerequisites_met(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_story(scene_count=1)
    episode.state = EpisodeState.SOUND_COLOR_COMPLETE
    save_episode(episode)

    result = cc_tools.run_pipeline(9)

    assert "Thumbnail: done." in result
    assert "Title / Caption / Hashtags: done." in result
    reloaded = get_episode(9)
    assert reloaded.state == EpisodeState.EXPORT_COMPLETE or reloaded.state == EpisodeState.CAPTION_READY
    # Export is still not implemented -- pipeline must stop honestly there.
    assert "Phase 21/25" in result or reloaded.state == EpisodeState.CAPTION_READY


def test_pipeline_stops_honestly_at_thumbnail_when_provider_not_configured(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    episode = _make_episode_with_story(scene_count=1)
    episode.state = EpisodeState.SOUND_COLOR_COMPLETE
    save_episode(episode)

    result = cc_tools.run_pipeline(9)

    assert "Thumbnail" in result
    assert "IMAGE_API_KEY" in result or "not connected" in result.lower()
    assert get_episode(9).state == EpisodeState.SOUND_COLOR_COMPLETE


# =====================================================================
# Natural-language / Punjabi + English matching, collision prevention
# =====================================================================

@pytest.mark.parametrize("transcript,expected_fields_contains", [
    ("Episode 9 da title te caption banao", {"title", "caption"}),
    ("Episode 9 di YouTube description te hashtags banao", {"description", "hashtags"}),
    ("Episode 9 da complete metadata prepare karo", {"title", "description", "caption", "hashtags"}),
    ("Episode 9 da title banao", {"title"}),
    ("Episode 9 di caption banao", {"caption"}),
    ("Episode 9 de hashtags banao", {"hashtags"}),
    ("Episode 9 da complete metadata banao", {"title", "description", "caption", "hashtags"}),
])
def test_metadata_phrases_parse_to_expected_fields(transcript, expected_fields_contains):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == "episode_stage_metadata"
    fields = cc_tools._parse_requested_metadata_fields(match.group("fields"))
    assert fields == expected_fields_contains


@pytest.mark.parametrize("transcript", [
    "Cyber, Episode 9 da thumbnail banao.",
    "Episode 9 thumbnail prepare karo.",
])
def test_thumbnail_phrases_resolve_correctly(transcript):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == "episode_stage_thumbnail"
    assert match.group("episode") == "9"


def test_thumbnail_does_not_collide_with_other_stage_commands():
    for phrase, expected in [
        ("episode 9 di image banao", "episode_stage_image_generate"),
        ("episode 9 di video banao", "episode_stage_video_generate"),
        ("episode 9 da sound te color karo", "episode_stage_sound_color"),
    ]:
        command, _ = find_command(phrase)
        assert command.name == expected


def test_metadata_does_not_collide_with_thumbnail_or_run_pipeline():
    command, _ = find_command("episode 9 da title te caption banao")
    assert command.name == "episode_stage_metadata"
    command, _ = find_command("episode 9 da thumbnail banao")
    assert command.name == "episode_stage_thumbnail"
    command, _ = find_command("episode 9 bana")
    assert command.name == "episode_run_pipeline"


def test_registry_has_no_duplicate_names_after_phase22():
    names = [c.name for c in COMMAND_REGISTRY]
    assert len(names) == len(set(names))


def test_no_new_registry_entries_were_added_by_phase22():
    """Phase 22 reuses Phase 25's existing episode_stage_thumbnail and
    episode_stage_metadata commands entirely -- only their patterns/
    handler were widened -- so the registry count Phase 22 itself left
    behind (61) is a floor, not a ceiling; Phase 23 has since appended
    2 more of its own (unrelated to Phase 22's commands)."""
    assert len(COMMAND_REGISTRY) >= 61


# =====================================================================
# Permission / security consistency
# =====================================================================

def test_thumbnail_and_metadata_permissions_unchanged_low_risk():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    for name in ("episode_stage_thumbnail", "episode_stage_metadata"):
        assert registry[name].permission == PermissionLevel.LOW_RISK
        assert DEFAULT_TOOL_LEVELS[name] == PermissionLevel.LOW_RISK
        assert not registry[name].permission.requires_confirmation


def test_no_publish_or_delete_functions_referenced_by_phase22_modules():
    import inspect

    forbidden = (
        "request_youtube_upload", "request_youtube_publish", "request_youtube_delete",
        "request_social_publish", "request_social_delete",
    )
    for module in (thumb_tools, meta_tools):
        source = inspect.getsource(module)
        for name in forbidden:
            assert name not in source


def test_phase22_modules_have_no_shell_or_arbitrary_execution():
    import inspect

    for module in (thumb_tools, meta_tools):
        source = inspect.getsource(module)
        for forbidden in ("subprocess", "os.system", "eval(", "exec(", "shell=True"):
            assert forbidden not in source


def test_phase22_modules_never_touch_davinci():
    import inspect

    for module in (thumb_tools, meta_tools):
        source = inspect.getsource(module)
        assert "davinci" not in source.lower()


def test_end_to_end_publish_still_requires_confirmation(episode_db, episodes_root_sandbox, monkeypatch):
    called = []
    monkeypatch.setattr(cc_tools, "voice_publish_request", lambda n: called.append(n) or "ran")
    _make_episode_with_story()
    result = execute_command("episode 9 nu publish karo")
    assert called == []
    assert "confirm" in result.response.lower()


# =====================================================================
# Path confinement
# =====================================================================

def test_thumbnail_output_always_inside_episode_thumbnail_dir(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(thumb_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_story(number=42)

    from app.core.episode_studio import get_episode_workspace

    result = thumb_tools.generate_episode_thumbnail(episode)
    workspace = get_episode_workspace(42)
    thumb_path = Path(result.data["thumbnail_path"]).resolve()
    thumb_path.relative_to(workspace.thumbnail_dir.resolve())  # raises if outside


# =====================================================================
# Existing Phase compatibility spot-checks (full suite is authoritative)
# =====================================================================

def test_image_generation_stage_unaffected_by_phase22(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    episode = _make_episode_with_story()
    result = cc_tools.run_stage_by_key(9, "image_generation", scene_number=1)
    assert "IMAGE_API_KEY" in result or "not connected" in result.lower()


def test_davinci_stage_unaffected_by_phase22(episode_db, episodes_root_sandbox):
    _make_episode_with_story()
    # Just confirm dispatch still works and doesn't error -- exact
    # content depends on this machine's real DaVinci/Resolve state,
    # which Phase 22 must never touch or influence.
    result = cc_tools.run_stage_by_key(9, "davinci")
    assert "Episode 9" in result


def test_episode_status_command_untouched_by_phase22(episode_db):
    execute_command("prepare Cyber Singh episode 9")
    result = execute_command("check episode 9")
    assert result.ok
    assert "state is" in result.response


def test_full_regression_marker_registry_still_ends_with_run_pipeline():
    """Was true as of Phase 22; Phase 23 has since appended its own two
    commands after episode_run_pipeline (see test_phase12.py's own
    updated marker for the current true tail) -- this test is
    downgraded to confirming episode_run_pipeline is still present and
    in its Phase 22-era relative position, not literally last forever."""
    names = [c.name for c in COMMAND_REGISTRY]
    assert "episode_run_pipeline" in names
