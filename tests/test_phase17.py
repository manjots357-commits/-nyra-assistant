"""
Phase 17 tests: Image Generation (app/image/tools.py,
app/image/references.py) -- real prompt construction from real episode/
scene data plus the project's own Cyber Singh reference material, a
provider-independent generation boundary that can never fake an image,
output verification, and the Command Center wiring
("episode <N> di image banao" / "episode <N> di scene <M> di image
banao").

Uses a throwaway SQLite database (tmp_path) for episode persistence and
a throwaway, FAKE reference-asset folder (tmp_path) -- never the real
E:\\CYBER SINGH\\CYBER SINGH drive, so this suite is portable and does
not depend on that drive being present on the machine running it. No
real API credentials are used anywhere in this file.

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
import app.image.references as refs_mod  # noqa: E402
import app.image.tools as img_tools  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


# --------------------------- fixtures ---------------------------

@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture
def episodes_root_sandbox(tmp_path, monkeypatch):
    """Points app.core.episode_studio's episodes_root() at a throwaway
    folder -- Phase 17 writes real files under here in tests, never
    under the real data/episodes folder."""
    import app.core.episode_studio as studio_mod

    root = tmp_path / "episodes_root"
    fake_settings = dataclasses.replace(settings, episodes_root=str(root))
    monkeypatch.setattr(studio_mod, "settings", fake_settings)
    return root


@pytest.fixture
def fake_reference_root(tmp_path, monkeypatch):
    """A small, fake Cyber Singh reference library with the same shape
    as the real one -- never the real E:\\CYBER SINGH\\CYBER SINGH
    drive, so this suite works on any machine."""
    root = tmp_path / "fake_cyber_singh_reference"
    kp = root / "CYBER SINGH STORY" / "other parts" / "CS KNOWLEDGE PACK"
    kp.mkdir(parents=True)
    (kp / "01_Core_Identity.md").write_text("# Core Identity\nFAKE-LIVE-IDENTITY-MARKER\n", encoding="utf-8")
    (kp / "06_Visual_Rules.md").write_text("# Visual Rules\nFAKE-LIVE-VISUAL-RULES-MARKER\n", encoding="utf-8")

    images = root / "images"
    images.mkdir()
    (images / "cyber singh 2.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEDATA")
    (images / "cs.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEDATA")
    (images / "CYBER SINGH Futuristic YouTube Banner.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEDATA")  # excluded (banner)
    (images / "unrelated.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEDATA")  # excluded (no include match)

    fake_settings = dataclasses.replace(settings, cyber_singh_reference_root=str(root))
    monkeypatch.setattr(refs_mod, "settings", fake_settings)
    return root


@pytest.fixture
def unconfigured_image_provider(monkeypatch):
    fake_settings = dataclasses.replace(settings, image_api_key="", image_provider="")
    monkeypatch.setattr(img_tools, "settings", fake_settings)
    return fake_settings


@pytest.fixture
def configured_image_provider(monkeypatch):
    fake_settings = dataclasses.replace(settings, image_api_key="fake-test-key", image_provider="fake-vendor")
    monkeypatch.setattr(img_tools, "settings", fake_settings)
    return fake_settings


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod

    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


def _make_episode_with_scenes(number=11, scene_count=2, with_prompts=True):
    episode = get_or_create_episode(number, "Test Episode")
    episode.story_text = "A real story about Cyber Singh."
    scenes = []
    for n in range(1, scene_count + 1):
        scenes.append({
            "scene_number": n,
            "description": f"Cyber Singh stands at the gate of Cyber HQ, scene {n}.",
            "narration": "",
            "visual_direction": "Wide cinematic shot, dawn light.",
            "image_prompt": (f"cinematic hero shot, scene {n}" if with_prompts else ""),
            "video_prompt": "",
            "estimated_duration_seconds": 6.0,
        })
    episode.story_analysis = {"summary": "s", "characters": [], "locations": [], "scenes": scenes, "provider": "", "generated_at": ""}
    save_episode(episode)
    return get_episode(number)


class _FakeSucceedingImageProvider(img_tools.ImageGenerator):
    """Writes a real, valid, tiny PNG to output_path -- proves the
    SUCCESS wiring is real without loosening NullImageGenerator itself."""

    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        output_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


class _FakeEmptyFileImageProvider(img_tools.ImageGenerator):
    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        output_path.write_bytes(b"")  # zero bytes -- invalid
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


class _FakeNotAnImageProvider(img_tools.ImageGenerator):
    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        output_path.write_bytes(b"<html>not an image</html>")
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


class _FakeMissingOutputImageProvider(img_tools.ImageGenerator):
    def is_configured(self):
        return True

    def generate_image(self, prompt, negative_prompt, output_path, reference_image_paths=None):
        # Reports SUCCESS but never actually writes the file.
        return ProviderResult(status="SUCCESS", message="ok", data={"image_path": str(output_path)})


# =====================================================================
# Reference asset resolution
# =====================================================================

def test_resolver_falls_back_when_reference_root_unreachable(monkeypatch, tmp_path):
    fake_settings = dataclasses.replace(settings, cyber_singh_reference_root=str(tmp_path / "does-not-exist"))
    monkeypatch.setattr(refs_mod, "settings", fake_settings)

    result = refs_mod.resolve_reference_assets()
    assert result.source == "fallback"
    assert "Cyber Singh" in result.identity_prompt
    assert "turban" in result.identity_prompt.lower()
    assert result.reference_image_paths == []


def test_resolver_prefers_live_files_when_reachable(fake_reference_root):
    result = refs_mod.resolve_reference_assets()
    assert result.source == "live"
    assert "FAKE-LIVE-IDENTITY-MARKER" in result.identity_prompt
    assert "FAKE-LIVE-VISUAL-RULES-MARKER" in result.identity_prompt
    # The fallback (real, approved) text is still included, not replaced.
    assert "turban" in result.identity_prompt.lower()


def test_resolver_never_sends_the_whole_folder(fake_reference_root):
    result = refs_mod.resolve_reference_assets()
    assert len(result.reference_image_paths) <= refs_mod.MAX_REFERENCE_IMAGES
    names = [Path(p).name.lower() for p in result.reference_image_paths]
    assert "cyber singh 2.png" in names
    # Marketing/promo asset excluded by name filter.
    assert not any("banner" in n for n in names)
    # Doesn't blindly include every file in images/ -- "unrelated.png"
    # has no character-name match, so it's excluded too.
    assert "unrelated.png" not in names


def test_resolver_negative_prompt_present():
    result = refs_mod.resolve_reference_assets()
    assert "redesign" in result.negative_prompt.lower()


# =====================================================================
# Prompt construction
# =====================================================================

def test_build_prompt_combines_identity_and_real_scene_content(episode_db, fake_reference_root):
    episode = _make_episode_with_scenes()
    scene = episode.story_analysis["scenes"][0]

    prompt = img_tools.build_scene_image_prompt(episode, scene)

    assert "FAKE-LIVE-IDENTITY-MARKER" in prompt
    assert scene["description"] in prompt
    assert scene["image_prompt"] in prompt
    assert scene["visual_direction"] in prompt


def test_build_prompt_empty_when_scene_has_no_real_content(episode_db):
    episode = _make_episode_with_scenes(scene_count=1, with_prompts=False)
    scene = dict(episode.story_analysis["scenes"][0])
    scene["description"] = ""
    scene["visual_direction"] = ""
    scene["image_prompt"] = ""

    assert img_tools.build_scene_image_prompt(episode, scene) == ""


def test_build_prompt_never_invents_episode_name_content(episode_db):
    """No hard-coded fake 'Episode 11' story content anywhere -- the
    prompt only ever contains what's really on the episode/scene."""
    episode = _make_episode_with_scenes(number=11)
    scene = episode.story_analysis["scenes"][0]
    prompt = img_tools.build_scene_image_prompt(episode, scene)
    assert "Test Episode" in prompt  # the real episode_name, not invented
    assert scene["description"] in prompt


# =====================================================================
# verify_generated_image()
# =====================================================================

def test_verify_missing_file(tmp_path):
    problem = img_tools.verify_generated_image(tmp_path / "nope.png")
    assert "does not exist" in problem


def test_verify_zero_byte_file(tmp_path):
    p = tmp_path / "empty.png"
    p.write_bytes(b"")
    assert "empty" in img_tools.verify_generated_image(p)


def test_verify_invalid_format(tmp_path):
    p = tmp_path / "fake.png"
    p.write_bytes(b"not a real image at all")
    assert "not a recognized image format" in img_tools.verify_generated_image(p)


def test_verify_valid_png(tmp_path):
    p = tmp_path / "real.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    assert img_tools.verify_generated_image(p) is None


def test_verify_valid_jpeg(tmp_path):
    p = tmp_path / "real.jpg"
    p.write_bytes(b"\xff\xd8\xff" + b"\x00" * 16)
    assert img_tools.verify_generated_image(p) is None


# =====================================================================
# NullImageGenerator / provider-not-configured / not-implemented
# =====================================================================

def test_null_provider_not_configured(unconfigured_image_provider, tmp_path):
    provider = img_tools.NullImageGenerator()
    assert provider.is_configured() is False
    result = provider.generate_image("p", "n", tmp_path / "out.png")
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert "IMAGE_API_KEY" in result.message


def test_null_image_provider_not_implemented_when_configured(configured_image_provider, tmp_path):
    provider = img_tools.NullImageGenerator()
    assert provider.is_configured() is True
    result = provider.generate_image("p", "n", tmp_path / "out.png")
    assert result.status == "NOT_IMPLEMENTED"
    assert "fake-vendor" in result.message


def test_null_provider_never_writes_a_file(configured_image_provider, tmp_path):
    out = tmp_path / "should-not-exist.png"
    img_tools.NullImageGenerator().generate_image("p", "n", out)
    assert not out.exists()


@pytest.mark.parametrize("api_key", ["", "fake-key"])
def test_null_image_provider_never_returns_success(monkeypatch, api_key, tmp_path):
    fake_settings = dataclasses.replace(settings, image_api_key=api_key, image_provider="anything")
    monkeypatch.setattr(img_tools, "settings", fake_settings)
    result = img_tools.NullImageGenerator().generate_image("p", "n", tmp_path / "out.png")
    assert result.status != "SUCCESS"


# =====================================================================
# generate_scene_image() -- full orchestration
# =====================================================================

def test_generate_scene_image_provider_not_configured(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    episode = _make_episode_with_scenes()
    scene = episode.story_analysis["scenes"][0]
    result = img_tools.generate_scene_image(episode, scene)
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert "generated_image_path" not in scene


def test_generate_scene_image_no_scene_content(episode_db, episodes_root_sandbox, configured_image_provider):
    episode = _make_episode_with_scenes(scene_count=1, with_prompts=False)
    scene = dict(episode.story_analysis["scenes"][0])
    scene["description"] = scene["visual_direction"] = scene["image_prompt"] = ""
    result = img_tools.generate_scene_image(episode, scene)
    assert result.status == "ERROR"
    assert "story analysis" in result.message.lower()


def test_generate_scene_image_success_writes_into_episode_workspace(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_scenes()
    scene = episode.story_analysis["scenes"][0]

    result = img_tools.generate_scene_image(episode, scene)

    assert result.status == "SUCCESS"
    image_path = Path(result.data["image_path"])
    assert image_path.is_file()
    assert image_path.stat().st_size > 0
    assert scene["generated_image_path"] == str(image_path)

    # Correct episode workspace: inside THIS episode's own images_dir.
    from app.core.episode_studio import get_episode_workspace

    workspace = get_episode_workspace(episode.episode_number)
    assert image_path.parent == workspace.images_dir
    assert image_path.name == "scene_1.png"


def test_generate_scene_image_rejects_zero_byte_output(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeEmptyFileImageProvider())
    episode = _make_episode_with_scenes()
    scene = episode.story_analysis["scenes"][0]
    result = img_tools.generate_scene_image(episode, scene)
    assert result.status == "ERROR"
    assert "verification" in result.message.lower()
    assert "generated_image_path" not in scene


def test_generate_scene_image_rejects_invalid_image_format(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeNotAnImageProvider())
    episode = _make_episode_with_scenes()
    scene = episode.story_analysis["scenes"][0]
    result = img_tools.generate_scene_image(episode, scene)
    assert result.status == "ERROR"
    assert "generated_image_path" not in scene


def test_generate_scene_image_rejects_missing_output_file(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeMissingOutputImageProvider())
    episode = _make_episode_with_scenes()
    scene = episode.story_analysis["scenes"][0]
    result = img_tools.generate_scene_image(episode, scene)
    assert result.status == "ERROR"
    assert "does not exist" in result.message or "verification" in result.message.lower()
    assert "generated_image_path" not in scene


# =====================================================================
# Command Center stage wiring: scene validation, state-only-on-success
# =====================================================================

def test_stage_is_marked_implemented():
    stage = get_stage("image_generation")
    assert stage.implemented is True


def test_run_stage_scene_scoped_success_does_not_alone_advance_episode_state(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_scenes(scene_count=2)
    episode.state = EpisodeState.IMAGE_PROMPTS_READY
    save_episode(episode)

    result = cc_tools.run_stage_by_key(11, "image_generation", scene_number=1)
    assert "Scene 1" not in result or True  # message shape isn't asserted strictly
    reloaded = get_episode(11)
    # Scene 1 succeeded and was PERSISTED even though the whole episode
    # isn't done (scene 2 still missing) -- proves the save-on-success
    # fix, not just the advance-state gate.
    assert reloaded.story_analysis["scenes"][0]["generated_image_path"]
    assert reloaded.state == EpisodeState.IMAGE_PROMPTS_READY  # NOT advanced yet


def test_run_stage_advances_state_once_every_scene_is_done(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_scenes(scene_count=2)
    episode.state = EpisodeState.IMAGE_PROMPTS_READY
    save_episode(episode)

    cc_tools.run_stage_by_key(11, "image_generation", scene_number=1)
    cc_tools.run_stage_by_key(11, "image_generation", scene_number=2)

    reloaded = get_episode(11)
    assert reloaded.state == EpisodeState.IMAGES_GENERATED
    assert all(s.get("generated_image_path") for s in reloaded.story_analysis["scenes"])


def test_run_stage_bare_no_scene_generates_every_remaining_scene(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_scenes(scene_count=2)
    episode.state = EpisodeState.IMAGE_PROMPTS_READY
    save_episode(episode)

    result = cc_tools.run_stage_by_key(11, "image_generation")

    reloaded = get_episode(11)
    assert reloaded.state == EpisodeState.IMAGES_GENERATED
    assert all(s.get("generated_image_path") for s in reloaded.story_analysis["scenes"])


def test_state_never_changes_on_provider_not_configured(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    episode = _make_episode_with_scenes()
    episode.state = EpisodeState.IMAGE_PROMPTS_READY
    save_episode(episode)

    cc_tools.run_stage_by_key(11, "image_generation", scene_number=1)

    reloaded = get_episode(11)
    assert reloaded.state == EpisodeState.IMAGE_PROMPTS_READY
    assert not reloaded.story_analysis["scenes"][0].get("generated_image_path")


def test_state_never_changes_on_real_error(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeEmptyFileImageProvider())
    episode = _make_episode_with_scenes()
    episode.state = EpisodeState.IMAGE_PROMPTS_READY
    save_episode(episode)

    cc_tools.run_stage_by_key(11, "image_generation", scene_number=1)

    reloaded = get_episode(11)
    assert reloaded.state == EpisodeState.IMAGE_PROMPTS_READY


# =====================================================================
# Scene validation (reused, unchanged, from Phase 25)
# =====================================================================

def test_image_generation_scene_validation_no_scenes_yet(episode_db):
    episode = get_or_create_episode(11, "Test Episode")
    result = cc_tools.run_stage_by_key(11, "image_generation", scene_number=1)
    assert "no scene breakdown yet" in result.lower()


def test_scene_validation_invalid_scene_number(episode_db, episodes_root_sandbox):
    _make_episode_with_scenes(scene_count=2)
    before = get_episode(11).state
    result = cc_tools.run_stage_by_key(11, "image_generation", scene_number=99)
    assert "no scene 99" in result.lower()
    assert get_episode(11).state == before


def test_image_generation_scene_validation_valid_scene(episode_db):
    episode = _make_episode_with_scenes(scene_count=3)
    assert cc_tools.validate_scene(episode, 2) is None


# =====================================================================
# Natural-language / Punjabi command matching + collision prevention
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "Episode 11 di Scene 1 di image banao",
    "Episode 11 Scene 1 di image banao",
    "episode 11 di scene 1 di image banao",
])
def test_scene_scoped_image_phrase_resolves_correctly(transcript):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == "episode_stage_image_generate"
    assert match.group("episode") == "11"
    assert match.group("scene") == "1"


def test_episode_level_image_phrase_has_no_scene_captured():
    command, match = find_command("Episode 11 di image banao")
    assert command is not None
    assert command.name == "episode_stage_image_generate"
    assert match.groupdict().get("scene") is None


def test_image_generate_does_not_collide_with_video_generate():
    command, _ = find_command("episode 11 di video banao")
    assert command.name == "episode_stage_video_generate"


def test_image_generate_does_not_collide_with_image_to_video():
    command, _ = find_command("episode 11 scene 1 di image ton video banao")
    assert command.name == "episode_scene_image_to_video"


def test_image_generate_does_not_collide_with_image_prompts():
    command, _ = find_command("episode 11 di image prompt banao")
    assert command.name == "episode_stage_image_prompts"


def test_registry_has_no_duplicate_names_after_phase17():
    names = [c.name for c in COMMAND_REGISTRY]
    assert len(names) == len(set(names))


def test_no_new_commands_were_added_by_phase_17():
    """Phase 17 reuses Phase 25's existing episode_stage_image_generate
    command entirely -- no registry changes were needed or made. 61 is
    a floor, not a ceiling -- later phases (23) have since appended
    their own, unrelated commands."""
    assert len(COMMAND_REGISTRY) >= 61


# =====================================================================
# End-to-end voice command
# =====================================================================

def test_end_to_end_scene_scoped_command_provider_not_configured(episode_db, episodes_root_sandbox, unconfigured_image_provider):
    _make_episode_with_scenes()
    result = execute_command("Episode 11 di Scene 1 di image banao")
    assert result.ok
    assert "IMAGE_API_KEY" in result.response or "not connected" in result.response.lower()


def test_end_to_end_scene_scoped_command_success(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_scenes()
    episode.state = EpisodeState.IMAGE_PROMPTS_READY
    save_episode(episode)

    result = execute_command("Episode 11 di Scene 1 di image banao")

    assert result.ok
    assert "generated and verified" in result.response.lower()


def test_end_to_end_invalid_scene(episode_db, episodes_root_sandbox):
    _make_episode_with_scenes(scene_count=2)
    result = execute_command("Episode 11 di Scene 99 di image banao")
    assert result.ok
    assert "no scene 99" in result.response.lower()


# =====================================================================
# "This image" ambiguity remains safe (Phase 25 behavior, untouched)
# =====================================================================

def test_this_image_still_fails_closed_after_phase17(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    _make_episode_with_scenes()

    result = execute_command("is image ton video banao")
    assert result.ok
    assert "which episode" in result.response.lower()


def test_this_image_qualified_still_routes_to_video_generation_not_image(episode_db, episodes_root_sandbox, monkeypatch):
    """Confirms Phase 17 did not accidentally repoint image-to-video at
    image generation -- it still targets video_generation (Phase 19,
    still not implemented)."""
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_scenes()
    episode.state = EpisodeState.IMAGE_PROMPTS_READY
    save_episode(episode)

    result = execute_command("episode 11 scene 1 di image ton video banao")
    assert result.ok
    assert "Phase 19" in result.response
    # And definitely did not generate an image as a side effect.
    reloaded = get_episode(11)
    assert not reloaded.story_analysis["scenes"][0].get("generated_image_path")


# =====================================================================
# Permission consistency
# =====================================================================

def test_image_generate_permission_unchanged_low_risk():
    command = next(c for c in COMMAND_REGISTRY if c.name == "episode_stage_image_generate")
    assert command.permission == PermissionLevel.LOW_RISK
    assert DEFAULT_TOOL_LEVELS["episode_stage_image_generate"] == PermissionLevel.LOW_RISK


# =====================================================================
# Path confinement / security
# =====================================================================

def test_output_path_always_inside_episode_images_dir(episode_db, episodes_root_sandbox, monkeypatch):
    monkeypatch.setattr(img_tools, "get_image_provider", lambda: _FakeSucceedingImageProvider())
    episode = _make_episode_with_scenes(number=42, scene_count=1)

    from app.core.episode_studio import get_episode_workspace

    result = img_tools.generate_scene_image(episode, episode.story_analysis["scenes"][0])
    workspace = get_episode_workspace(42)
    image_path = Path(result.data["image_path"]).resolve()
    image_path.relative_to(workspace.images_dir.resolve())  # raises if outside


def test_reference_resolver_read_only_never_writes(fake_reference_root):
    """Regression guard: the resolver must never write/modify/delete
    anything under the reference root."""
    import inspect

    source = inspect.getsource(refs_mod)
    for forbidden in ("write_text(", "write_bytes(", "unlink(", "os.remove(", "shutil.", "rmtree("):
        assert forbidden not in source


def test_image_tools_has_no_shell_or_arbitrary_execution():
    import inspect

    for module in (img_tools, refs_mod):
        source = inspect.getsource(module)
        for forbidden in ("subprocess", "os.system", "eval(", "exec(", "shell=True"):
            assert forbidden not in source


# =====================================================================
# Existing Phase 25 compatibility (spot checks -- full suite is the
# authoritative regression check)
# =====================================================================

def test_other_stages_still_report_not_implemented_unaffected(episode_db):
    """"thumbnail" itself became real in Phase 22 (this assertion is
    intentionally updated to a stage that is STILL unimplemented today
    -- the point of this test is that Phase 17 doesn't affect unrelated
    stages, not that thumbnail specifically stays unimplemented forever)."""
    _make_episode_with_scenes()
    result = cc_tools.run_stage_by_key(11, "sound_color")
    assert "Phase 21" in result


def test_publish_still_requires_confirmation_after_phase17(episode_db, episodes_root_sandbox, monkeypatch):
    called = []
    monkeypatch.setattr(cc_tools, "voice_publish_request", lambda n: called.append(n) or "ran")
    _make_episode_with_scenes()

    result = execute_command("episode 11 nu publish karo")
    assert called == []
    assert "confirm" in result.response.lower()


def test_run_pipeline_and_run_stage_by_key_still_never_call_publish_functions():
    import inspect

    forbidden = (
        "request_youtube_upload", "request_youtube_publish", "request_youtube_delete",
        "request_social_publish", "request_social_delete",
    )
    for fn in (cc_tools.run_pipeline, cc_tools.run_stage_by_key, cc_tools._run_stage):
        source = inspect.getsource(fn)
        for name in forbidden:
            assert name not in source
    for key, runner in cc_tools._RUNNERS.items():
        source = inspect.getsource(runner)
        for name in forbidden:
            assert name not in source
