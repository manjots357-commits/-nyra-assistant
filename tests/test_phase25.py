"""
Phase 25 tests: CYBER SINGH COMMAND CENTER
(app/command_center/stages.py, app/command_center/tools.py) -- the
natural-language stage orchestration layer built entirely on top of the
existing EpisodeState/Episode model (Phase 9), story engine (Phase 16),
YouTube readiness (Phase 9), and DaVinci detection (Phase 9).

Uses a throwaway SQLite database (tmp_path) for episode persistence,
exactly like test_phase15.py/test_phase16.py. Real desktop notifications
are always faked. No real AI/YouTube/DaVinci provider is ever
configured or contacted -- every "success" path is proven with a
synthetic fake provider, exactly like test_phase16.py's own technique,
never by loosening a real Null provider.

Run with:
    pytest -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
import app.command_center.tools as cc_tools  # noqa: E402
from app.command_center.stages import STAGE_TABLE, StageResult, resolve_next_stage  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.core.episodes import EpisodeState, get_episode, get_or_create_episode, save_episode  # noqa: E402
from app.core.providers import ProviderResult  # noqa: E402
import app.story.tools as story_mod  # noqa: E402
from app.security.confirmation import reset_confirmation_store  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod

    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


@pytest.fixture(autouse=True)
def _clean_confirmation_store():
    reset_confirmation_store()
    yield
    reset_confirmation_store()


def _make_episode(number=1, story_text="Once upon a time in Cyber City..."):
    episode = get_or_create_episode(number, "Test Episode")
    episode.story_text = story_text
    save_episode(episode)
    return get_episode(number)


class _FakeSucceedingStoryProvider(story_mod.AIStoryProvider):
    """A synthetic fake proving the SUCCESS wiring is real -- never
    loosens the real NullAIStoryProvider (see test_no_fake_success below)."""

    def __init__(self, with_prompts=True):
        self.with_prompts = with_prompts

    def is_configured(self):
        return True

    def analyze_story(self, story_text, episode_name=""):
        scenes = [
            story_mod.Scene(
                scene_number=n,
                description=f"Scene {n}",
                image_prompt=("a cinematic shot" if self.with_prompts else ""),
            )
            for n in (1, 2)
        ]
        analysis = story_mod.StoryAnalysis(summary="s", characters=["Hero"], locations=["City"], scenes=scenes)
        return ProviderResult(status="SUCCESS", message="ok", data={"story_analysis": analysis.to_dict()})


# =====================================================================
# 1-2. Stage table completeness and ordering
# =====================================================================

def test_stage_table_has_sixteen_entries_in_declared_order():
    expected_keys = [
        "story", "ai_analysis", "scenes", "image_prompts", "image_generation",
        "image_qc", "video_generation", "video_qc", "davinci", "sound_color",
        "thumbnail", "metadata", "export", "approval", "publish", "published",
    ]
    assert [s.key for s in STAGE_TABLE] == expected_keys
    assert [s.order for s in STAGE_TABLE] == list(range(1, 17))


def test_stage_table_target_states_are_real_and_strictly_increasing():
    order = list(EpisodeState)
    indices = [order.index(s.target_state) for s in STAGE_TABLE]
    assert indices == sorted(indices)
    assert len(set(indices)) == len(indices)  # no two stages target the same state


def test_stage_keys_are_unique():
    keys = [s.key for s in STAGE_TABLE]
    assert len(keys) == len(set(keys))


def test_publish_and_published_are_the_only_confirmation_required_stages():
    gated = {s.key for s in STAGE_TABLE if s.requires_confirmation}
    assert gated == {"publish", "published"}


def test_not_implemented_stages_all_carry_a_phase_hint():
    for stage in STAGE_TABLE:
        if not stage.implemented:
            assert stage.hint, f"{stage.key} has implemented=False but no hint"


# =====================================================================
# 3-4. resolve_next_stage() / terminal states
# =====================================================================

def test_resolve_next_stage_returns_story_when_no_story_text(episode_db):
    episode = get_or_create_episode(1)
    assert resolve_next_stage(episode).key == "story"


@pytest.mark.parametrize(
    "current_state,expected_next_key",
    [
        (EpisodeState.STORY_RECEIVED, "ai_analysis"),
        (EpisodeState.ANALYZING, "ai_analysis"),
        (EpisodeState.ANALYSIS_COMPLETE, "scenes"),
        (EpisodeState.SCENE_BREAKDOWN_COMPLETE, "image_prompts"),
        (EpisodeState.IMAGE_PROMPTS_READY, "image_generation"),
        (EpisodeState.IMAGES_GENERATED, "image_qc"),
        (EpisodeState.IMAGE_QC_COMPLETE, "video_generation"),
        (EpisodeState.VIDEOS_GENERATED, "video_qc"),
        (EpisodeState.VIDEO_QC_COMPLETE, "davinci"),
        (EpisodeState.DAVINCI_EDIT_READY, "sound_color"),
        (EpisodeState.SOUND_COLOR_COMPLETE, "thumbnail"),
        (EpisodeState.THUMBNAIL_READY, "metadata"),
        (EpisodeState.CAPTION_READY, "export"),
        (EpisodeState.EXPORT_COMPLETE, "approval"),
        (EpisodeState.READY_TO_UPLOAD, "publish"),
        (EpisodeState.UPLOAD_PENDING, "published"),
        (EpisodeState.UPLOADED, "published"),
    ],
)
def test_resolve_next_stage_for_every_state(episode_db, current_state, expected_next_key):
    episode = _make_episode()
    episode.state = current_state
    save_episode(episode)
    episode = get_episode(1)
    stage = resolve_next_stage(episode)
    assert stage is not None
    assert stage.key == expected_next_key


def test_resolve_next_stage_terminal_published(episode_db):
    episode = _make_episode()
    episode.state = EpisodeState.PUBLISHED
    save_episode(episode)
    assert resolve_next_stage(get_episode(1)) is None


def test_resolve_next_stage_terminal_failed(episode_db):
    episode = _make_episode()
    episode.state = EpisodeState.FAILED
    save_episode(episode)
    assert resolve_next_stage(get_episode(1)) is None


# =====================================================================
# 5-6-7-8-9. run_pipeline() behavior
# =====================================================================

def test_pipeline_stops_at_story_when_no_story_text(episode_db):
    result = cc_tools.run_pipeline(1)
    assert "no story text" in result.lower() or "story text has been provided" in result.lower()
    episode = get_episode(1)
    assert episode.state == EpisodeState.STORY_RECEIVED


def test_pipeline_stops_at_provider_not_configured(episode_db, monkeypatch):
    import dataclasses
    monkeypatch.setattr(story_mod, "settings", dataclasses.replace(story_mod.settings, ai_api_key=""))
    _make_episode()
    result = cc_tools.run_pipeline(1)
    assert "AI Analysis" in result
    assert "not connected" in result or "AI_API_KEY" in result
    episode = get_episode(1)
    assert episode.state == EpisodeState.STORY_RECEIVED  # never advanced


def test_pipeline_runs_multiple_stages_then_stops_at_unimplemented(episode_db, monkeypatch):
    """Proves 'continue through subsequent stages only when appropriate'
    -- three real, successful stages (ai_analysis, scenes, image_prompts)
    chain automatically, then the pipeline stops honestly at
    image_generation (Phase 17, not implemented)."""
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider(with_prompts=True))
    _make_episode()

    result = cc_tools.run_pipeline(1)

    assert "AI Analysis: done." in result
    assert "Script / Scenes: done." in result
    assert "Image Prompts: done." in result
    assert "Image Generation" in result
    assert "Phase 17" in result

    episode = get_episode(1)
    assert episode.state == EpisodeState.IMAGE_PROMPTS_READY  # stopped exactly here
    assert len(episode.story_analysis["scenes"]) == 2


def test_pipeline_stops_when_image_prompts_incomplete(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider(with_prompts=False))
    _make_episode()

    result = cc_tools.run_pipeline(1)

    assert "Image Prompts" in result
    assert "missing" in result.lower()
    episode = get_episode(1)
    assert episode.state == EpisodeState.SCENE_BREAKDOWN_COMPLETE  # stopped before image_prompts


def test_pipeline_stops_on_real_error_and_does_not_advance_state(episode_db, monkeypatch):
    def _boom(episode, scene_number=None):
        raise RuntimeError("synthetic failure")

    monkeypatch.setitem(cc_tools._RUNNERS, "ai_analysis", _boom)
    _make_episode()

    result = cc_tools.run_pipeline(1)

    assert "AI Analysis" in result
    assert "synthetic failure" in result
    episode = get_episode(1)
    assert episode.state == EpisodeState.STORY_RECEIVED


def test_pipeline_stops_before_confirmation_required_stage(episode_db):
    episode = _make_episode()
    episode.state = EpisodeState.EXPORT_COMPLETE
    episode.title = "T"
    episode.description = "D"
    episode.video_path = str(Path(__file__))  # any real file, just needs to exist
    episode.thumbnail_path = str(Path(__file__))
    save_episode(episode)

    result = cc_tools.run_pipeline(1)

    assert "Approval: done." in result
    assert "YouTube / Social Publish" in result
    assert "publish episode 1" in result
    episode = get_episode(1)
    assert episode.state == EpisodeState.READY_TO_UPLOAD  # advanced through approval, stopped before publish


def test_state_never_advances_on_non_success(episode_db):
    episode = _make_episode()
    before = episode.state
    result = cc_tools._run_stage(episode, cc_tools.get_stage("ai_analysis"))
    assert result.status != "SUCCESS"
    assert episode.state == before


# =====================================================================
# 10-11-12. Partial stage commands + scene validation
# =====================================================================

def test_run_stage_by_key_only_runs_the_requested_stage(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    _make_episode()

    result = cc_tools.run_stage_by_key(1, "davinci")

    episode = get_episode(1)
    # davinci ran (and can only ever report BLOCKED/PROVIDER_NOT_CONFIGURED
    # in this test environment) but ai_analysis was NOT touched, proving
    # only the requested stage executed.
    assert episode.state == EpisodeState.STORY_RECEIVED
    assert episode.story_analysis == {}
    assert "DaVinci Edit" in result


def test_run_stage_by_key_reports_unprepared_episode(episode_db):
    result = cc_tools.run_stage_by_key(999, "image_generation")
    assert "has not been prepared yet" in result


def test_scene_validation_valid_scene(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    _make_episode()
    cc_tools.run_stage_by_key(1, "ai_analysis")  # populates 2 scenes

    problem = cc_tools.validate_scene(get_episode(1), 1)
    assert problem is None


def test_scene_validation_invalid_scene_no_state_change(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    _make_episode()
    cc_tools.run_stage_by_key(1, "ai_analysis")
    before_state = get_episode(1).state

    result = cc_tools.run_stage_by_key(1, "image_generation", scene_number=99)

    assert "no scene 99" in result.lower()
    assert get_episode(1).state == before_state


def test_scene_validation_no_scenes_yet(episode_db):
    _make_episode()
    problem = cc_tools.validate_scene(get_episode(1), 1)
    assert "no scene breakdown yet" in problem


# =====================================================================
# 13. "this image" ambiguity handling
# =====================================================================

def test_image_to_video_bare_phrase_always_asks(episode_db):
    result = cc_tools.voice_image_to_video(None, None)
    assert "which episode" in result.lower()


def test_image_to_video_episode_only_asks_for_scene(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    _make_episode()
    cc_tools.run_stage_by_key(1, "ai_analysis")

    result = cc_tools.voice_image_to_video(1, None)
    assert "which scene" in result.lower()


def test_image_to_video_unprepared_episode(episode_db):
    result = cc_tools.voice_image_to_video(42, 1)
    assert "has not been prepared yet" in result


def test_image_to_video_qualified_and_valid_never_guesses_and_is_honest(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    _make_episode()
    cc_tools.run_stage_by_key(1, "ai_analysis")

    result = cc_tools.voice_image_to_video(1, 1)
    assert "Video Generation" in result
    assert "Phase 19" in result  # not implemented -- never fakes a video


def test_image_to_video_invalid_scene(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    _make_episode()
    cc_tools.run_stage_by_key(1, "ai_analysis")

    result = cc_tools.voice_image_to_video(1, 999)
    assert "no scene 999" in result.lower()


# =====================================================================
# 14-15. Natural-language/Punjabi matching + collision prevention
# =====================================================================

@pytest.mark.parametrize("transcript,expected_name", [
    ("Cyber Singh Episode 5 bana", "episode_run_pipeline"),
    ("episode 5 banao", "episode_run_pipeline"),
    ("Episode 5 di image banao", "episode_stage_image_generate"),
    ("Episode 5 di Scene 3 di image banao", "episode_stage_image_generate"),
    ("Episode 5 da video QC karo", "episode_stage_video_qc"),
    ("Episode 5 nu DaVinci ch edit karo", "episode_stage_davinci"),
    ("Episode 5 da thumbnail banao", "episode_stage_thumbnail"),
    ("Episode 5 di caption te hashtags banao", "episode_stage_metadata"),
    ("Episode 5 di title, caption te hashtags banao", "episode_stage_metadata"),
    ("Episode 5 final MP4 export karo", "episode_stage_export"),
    ("Episode 5 da status ki aa", "episode_pipeline_status"),
    ("Episode 5 nu publish karo", "episode_publish_request"),
    ("Episode 5 Scene 3 di image ton video banao", "episode_scene_image_to_video"),
    ("Is image ton video banao", "episode_image_to_video_ambiguous"),
    ("make a video from this image", "episode_image_to_video_ambiguous"),
])
def test_phase25_phrases_resolve_to_the_right_command(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"{transcript!r} matched nothing"
    assert command.name == expected_name


@pytest.mark.parametrize("transcript,expected_name", [
    ("prepare Cyber Singh episode 5", "episode_prepare"),
    ("check episode 5", "episode_status"),
    ("create episode 5 workspace", "episode_workspace_create"),
    ("analyze episode 5 story", "episode_story_analyze"),
    ("open chrome", "open_chrome"),
])
def test_existing_phase_1_16_phrases_are_not_stolen_by_phase_25(transcript, expected_name):
    """Phase 25 was appended last -- these earlier commands must still
    win exactly as before."""
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == expected_name


def test_full_pipeline_phrase_does_not_collide_with_any_stage_phrase():
    """'episode 5 bana(o)' requires the trigger verb directly after the
    digit -- must never match any 'episode <N> <connector> ... banao'
    stage phrase (all of which have a connector word in between)."""
    stage_phrases = [
        "episode 5 di image banao",
        "episode 5 di video banao",
        "episode 5 da thumbnail banao",
        "episode 5 di caption te hashtags banao",
        "episode 5 di scene banao",
        "episode 5 di image prompt banao",
    ]
    for phrase in stage_phrases:
        command, _ = find_command(phrase)
        assert command.name != "episode_run_pipeline", phrase


def test_image_generate_and_image_to_video_never_collide():
    command, _ = find_command("episode 5 di scene 3 di image banao")
    assert command.name == "episode_stage_image_generate"
    command, _ = find_command("episode 5 di scene 3 di image ton video banao")
    assert command.name == "episode_scene_image_to_video"


# =====================================================================
# 16. Permission consistency
# =====================================================================

_PHASE25_COMMAND_NAMES = (
    "episode_stage_scenes", "episode_stage_image_prompts", "episode_stage_image_generate",
    "episode_stage_image_qc", "episode_stage_video_generate", "episode_stage_video_qc",
    "episode_stage_davinci", "episode_stage_sound_color", "episode_stage_thumbnail",
    "episode_stage_metadata", "episode_stage_export", "episode_pipeline_status",
    "episode_publish_request", "episode_scene_image_to_video",
    "episode_image_to_video_ambiguous", "episode_run_pipeline",
)


def test_every_phase25_command_has_a_matching_default_tool_level():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    for name in _PHASE25_COMMAND_NAMES:
        assert name in registry, f"{name} missing from COMMAND_REGISTRY"
        assert name in DEFAULT_TOOL_LEVELS, f"{name} missing from DEFAULT_TOOL_LEVELS"
        assert registry[name].permission == DEFAULT_TOOL_LEVELS[name]


def test_only_publish_is_confirm_required_among_phase25_commands():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    for name in _PHASE25_COMMAND_NAMES:
        if name == "episode_publish_request":
            assert registry[name].permission == PermissionLevel.CONFIRM_REQUIRED
        else:
            assert not registry[name].permission.requires_confirmation, name


# =====================================================================
# 17-18. Publish confirmation protection + no direct bypass
# =====================================================================

def test_publish_command_requires_confirmation_before_running(episode_db, monkeypatch):
    called = []
    # default_context() does `from app.command_center.tools import
    # voice_publish_request` fresh on every execute_command() call, so
    # patching the module attribute here is picked up by that import.
    monkeypatch.setattr(cc_tools, "voice_publish_request", lambda n: called.append(n) or "should not run yet")
    _make_episode()

    result = execute_command("episode 1 nu publish karo")

    assert called == []  # handler was NOT invoked
    assert "confirmation" in result.response.lower() or "confirm" in result.response.lower()
    assert result.command_name == "episode_publish_request"


def test_publish_only_actually_runs_after_yes(episode_db, monkeypatch):
    _make_episode()
    first = execute_command("episode 1 nu publish karo")
    assert first.ok

    second = execute_command("yes")
    assert second.ok
    # NullYouTubeProvider never returns SUCCESS in this build -- honest,
    # never fakes a publish.
    assert "not connected" in second.response or "PROVIDER" in second.response.upper() or "publish" in second.response.lower()
    episode = get_episode(1)
    assert episode.state != EpisodeState.UPLOAD_PENDING  # never advanced -- no real provider


def test_publish_cancelled_with_no_never_runs(episode_db, monkeypatch):
    called = []
    monkeypatch.setattr(cc_tools, "voice_publish_request", lambda n: called.append(n) or "ran")
    _make_episode()

    execute_command("episode 1 nu publish karo")
    result = execute_command("no")

    assert called == []
    assert result.ok
    assert "cancelled" in result.response.lower()


def test_run_pipeline_and_run_stage_by_key_source_never_calls_publish_or_delete_functions():
    """The SECURITY TEST required by the Phase 25 spec: the ordinary
    stage-dispatch path can never reach a publish/delete action."""
    import inspect

    forbidden = (
        "request_youtube_upload", "request_youtube_publish", "request_youtube_delete",
        "request_social_publish", "request_social_delete",
    )
    for fn in (cc_tools.run_pipeline, cc_tools.run_stage_by_key, cc_tools._run_stage):
        source = inspect.getsource(fn)
        for name in forbidden:
            assert name not in source, f"{fn.__name__} must never reference {name}"

    # Also true of every function in _RUNNERS (the complete internal
    # dispatch table run_pipeline/run_stage_by_key actually use).
    for key, runner in cc_tools._RUNNERS.items():
        source = inspect.getsource(runner)
        for name in forbidden:
            assert name not in source, f"_RUNNERS[{key!r}] must never reference {name}"

    # voice_publish_request is the ONE place request_youtube_upload is
    # allowed to appear.
    publish_source = inspect.getsource(cc_tools.voice_publish_request)
    assert "request_youtube_upload" in publish_source


def test_command_center_has_no_shell_or_arbitrary_execution():
    import inspect

    for module in (cc_tools,):
        source = inspect.getsource(module)
        for forbidden in ("subprocess", "os.system", "eval(", "exec(", "shell=True"):
            assert forbidden not in source


# =====================================================================
# 19. Resume behavior
# =====================================================================

def test_pipeline_resumes_from_current_state_not_from_scratch(episode_db, monkeypatch):
    _make_episode()

    first = cc_tools.run_pipeline(1)
    assert "AI Analysis" in first
    assert get_episode(1).state == EpisodeState.STORY_RECEIVED

    # A real provider becomes available between calls -- exactly the
    # "Episode 5 bana" said again later, after something changed, case.
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    second = cc_tools.run_pipeline(1)

    assert "AI Analysis: done." in second
    assert "Script / Scenes: done." in second
    episode = get_episode(1)
    assert episode.state == EpisodeState.IMAGE_PROMPTS_READY
    # The episode record was reused, not recreated -- same episode_id.
    assert episode.episode_id == "episode-1"


def test_repeated_pipeline_call_on_a_fully_stopped_episode_is_a_safe_no_op(episode_db):
    _make_episode()
    cc_tools.run_pipeline(1)
    state_after_first = get_episode(1).state

    cc_tools.run_pipeline(1)  # say it again -- must not error or regress
    assert get_episode(1).state == state_after_first


# =====================================================================
# 20. Existing Phase 1-24 regression spot-checks
# (the authoritative check is the full `pytest -q` run separately)
# =====================================================================

def test_episode_prepare_still_creates_a_record_unchanged(episode_db):
    result = execute_command("prepare Cyber Singh episode 7")
    assert result.ok
    assert "Episode 7" in result.response


def test_episode_status_command_untouched_by_phase25(episode_db):
    execute_command("prepare Cyber Singh episode 8")
    result = execute_command("check episode 8")
    assert result.ok
    assert "state is" in result.response
    assert "workspace" in result.response  # Phase 15's clause still present
    assert "story" in result.response      # Phase 16's clause still present


def test_registry_still_has_no_duplicate_names():
    names = [c.name for c in COMMAND_REGISTRY]
    assert len(names) == len(set(names))


def test_status_query_status_command_is_read_only(episode_db, monkeypatch):
    """episode_pipeline_status must never advance state or call a
    provider that could mutate anything -- purely composes existing
    data."""
    _make_episode()
    before = get_episode(1).state
    story_analysis_before = dict(get_episode(1).story_analysis)

    result = execute_command("episode 1 da status ki aa")

    assert result.ok
    episode = get_episode(1)
    assert episode.state == before
    assert episode.story_analysis == story_analysis_before


def test_status_reports_completed_stages_and_next_stage(episode_db, monkeypatch):
    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeSucceedingStoryProvider())
    _make_episode()
    cc_tools.run_stage_by_key(1, "ai_analysis")

    result = cc_tools.pipeline_status_text(1)
    assert "AI Analysis" in result
    assert "Script / Scenes" in result  # next stage
    assert "approval required: no" in result


def test_status_reports_approval_required_true_at_publish_gate(episode_db):
    episode = _make_episode()
    episode.state = EpisodeState.READY_TO_UPLOAD
    save_episode(episode)

    result = cc_tools.pipeline_status_text(1)
    assert "approval required: yes" in result
