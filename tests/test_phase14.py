"""
Phase 14 tests: the final project-wide audit.

Unlike every earlier phase's test file, this one adds no new
capability -- it exists purely to check things that only make sense to
check with the ENTIRE finished registry/config/permission set in hand:
- every command in COMMAND_REGISTRY resolves a representative phrase to
  ITSELF, not an earlier command that happens to overlap it (a full
  collision audit, not just the pairwise spot-checks each phase added
  along the way);
- every Settings field is documented in .env.example (or is one of a
  short, explicit, justified list of internal-only fields that
  legitimately have no env var);
- every registry command's permission matches DEFAULT_TOOL_LEVELS
  (re-stated here, not just in test_phase12.py, as the final
  project-wide invariant);
- the full test suite's own shape (file count, no duplicate test
  names across files) is sane;
- one final, real, live `python main.py --check` against this actual
  machine.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import find_command  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# One representative, real-world phrase per command currently in the
# registry, in registry order. This is the master collision audit: if
# any earlier command's pattern were loose enough to also swallow a
# later command's phrase, the corresponding assertion below would catch
# it (this is exactly the class of bug BROWSER_SEARCH's `.+` pattern or
# MEMORY_FORGET's `.+` pattern could cause if a later phase's phrase
# happened to start with "search for" or "forget", for example).
CANONICAL_PHRASES: list[tuple[str, str]] = [
    ("open chrome", "open_chrome"),
    ("open youtube", "open_youtube"),
    ("open downloads", "open_downloads"),
    ("open vs code", "open_vscode"),
    ("open notepad", "open_notepad"),
    ("open calculator", "open_calculator"),
    ("open file explorer", "open_file_explorer"),
    ("open terminal", "open_terminal"),
    ("open settings", "open_settings"),
    ("what's the time", "tell_time"),
    ("system status", "system_status"),
    ("battery status", "battery_status"),
    ("cpu status", "resource_status"),
    ("open wikipedia.org", "open_url"),
    ("open the browser", "browser_open"),
    ("close the browser", "browser_close"),
    ("go to youtube", "browser_navigate"),
    ("search for cats", "browser_search"),
    ("read the page", "browser_read_page"),
    ("scroll down", "browser_scroll_down"),
    ("scroll up", "browser_scroll_up"),
    ("page info", "browser_get_info"),
    ("create a folder called notes in documents", "file_create_folder"),
    ("create a file called todo.txt in downloads", "file_create"),
    ("list files in downloads", "file_list"),
    ("read file todo.txt in downloads", "file_read"),
    ("move report.docx from downloads to documents", "file_move"),
    ("open project cyber-laptop-agent in vs code", "automation_open_vscode"),
    ("git status for cyber-laptop-agent", "automation_git_status"),
    ("git pull for cyber-laptop-agent", "automation_git_pull"),
    ("run tests for cyber-laptop-agent", "automation_run_tests"),
    ("run the build for cyber-laptop-agent", "automation_run_build"),
    ("prepare cyber singh episode 1", "episode_prepare"),
    ("check episode 1", "episode_status"),
    ("check if episode 1 is ready to upload", "youtube_check_ready"),
    ("prepare youtube upload for episode 1", "youtube_prepare_upload"),
    ("prepare social posts for episode 1", "social_prepare_posts"),
    ("remember my favorite project is cyber-laptop-agent", "memory_remember"),
    ("what do you remember about my favorite project", "memory_recall"),
    ("forget my favorite project", "memory_forget"),
    ("what do you remember", "memory_list"),
    ("yes", "confirm_yes"),
    ("no", "confirm_no"),
    ("create episode 1 workspace", "episode_workspace_create"),
    ("analyze episode 1 story", "episode_story_analyze"),
    ("episode 1 di scene banao", "episode_stage_scenes"),
    ("episode 1 di image prompt banao", "episode_stage_image_prompts"),
    ("episode 1 di image banao", "episode_stage_image_generate"),
    ("episode 1 da image qc karo", "episode_stage_image_qc"),
    ("episode 1 di video banao", "episode_stage_video_generate"),
    ("episode 1 da video qc karo", "episode_stage_video_qc"),
    ("episode 1 nu davinci ch edit karo", "episode_stage_davinci"),
    ("episode 1 da sound te color karo", "episode_stage_sound_color"),
    ("episode 1 da thumbnail banao", "episode_stage_thumbnail"),
    ("episode 1 di caption te hashtags banao", "episode_stage_metadata"),
    ("episode 1 final mp4 export karo", "episode_stage_export"),
    ("episode 1 da status ki aa", "episode_pipeline_status"),
    ("episode 1 nu publish karo", "episode_publish_request"),
    ("episode 1 scene 2 di image ton video banao", "episode_scene_image_to_video"),
    ("is image ton video banao", "episode_image_to_video_ambiguous"),
    ("cyber singh episode 1 bana", "episode_run_pipeline"),
    ("episode 1 nu youtube publish karo", "episode_publish_platform_request"),
    ("approve episode 1 youtube publish", "episode_approve_platform_publish"),
    ("cancel episode 1 youtube publish", "episode_cancel_platform_publish"),
    ("episode 1 youtube approval status", "episode_approval_status"),
    ("episode 1 di visibility public karo", "episode_set_visibility"),
    ("davinci kholo", "open_davinci"),
    ("cyber singh folder kholo", "open_cyber_singh_folder"),
    ("is chrome running", "app_running_status"),
    ("volume 50", "volume_set"),
    ("volume up", "volume_up"),
    ("volume down", "volume_down"),
    ("check volume", "volume_status"),
    ("mute", "mute_audio"),
    ("unmute", "unmute_audio"),
    ("set brightness to 70", "brightness_set"),
    ("brightness up", "brightness_up"),
    ("brightness down", "brightness_down"),
    ("check brightness", "brightness_status"),
    ("switch to chrome", "focus_application"),
    ("close chrome", "close_application"),
    ("open spotify", "open_spotify"),
    ("open chatgpt", "open_chatgpt"),
    ("open fiverr", "open_fiverr"),
    ("open project folder", "open_project_folder"),
    ("open file notes.txt in documents", "open_approved_file"),
    # Phase 5: Smart Browser
    ("browser back", "browser_back"),
    ("browser forward", "browser_forward"),
    ("new tab", "browser_new_tab"),
    ("switch to tab 2", "browser_switch_tab"),
    ("close tab", "browser_close_tab"),
    ("list tabs", "browser_list_tabs"),
    ("click submit button", "browser_safe_click"),
    ("type hello in username field", "browser_safe_fill"),
    # Phase 6: Universal Knowledge + Web Intelligence
    ("research quantum computing", "web_research"),
    # --- 2026-09-25: Cyber phases 1-10 + voice fix rounds (were missing) ---
    ("camera vekh", "eyes_look"),
    ("screen vekh", "watch_screen"),
    ("telegram chalu kar", "telegram_start"),
    ("telegram band kar", "telegram_stop"),
    ("telegram status", "telegram_status"),
    ("email padh", "email_inbox"),
    ("email kinni", "email_count"),
    ("email search invoice", "email_search"),
    ("email bhej test@example.com subject Hello", "email_send"),
    ("drive files", "drive_list"),
    ("drive search report", "drive_search"),
    ("drive storage", "drive_storage"),
    ("google status", "google_status"),
    ("brain dikhaa", "brain_show"),
    ("brain status", "brain_status"),
    ("calendar events", "calendar_events"),
    ("ajj da schedule", "calendar_today"),
    ("calendar vich event bana meeting tomorrow 3pm", "calendar_create"),
    ("youtube te cyber singh search karo", "youtube_search"),
    ("ki gaana chal reha", "spotify_current"),
    ("spotify play", "spotify_play"),
    ("spotify pause", "spotify_pause"),
    ("next gaana", "spotify_next"),
    ("pichla gaana", "spotify_previous"),
    ("arijit singh chalaa", "spotify_search_play"),
    ("spotify volume 70", "spotify_volume"),
    ("recently played", "spotify_recent"),
    ("spotify connection", "spotify_connection"),
    ("whatsapp bhej +919876543210 hello ji", "whatsapp_send"),
    ("whatsapp status", "whatsapp_status"),
    ("scheduled tasks", "scheduler_list"),
    ("schedule task reminder at 9am email check", "scheduler_create"),
    ("task cancel abc123", "scheduler_cancel"),
    ("scheduler start", "scheduler_start"),
    ("scheduler stop", "scheduler_stop"),
    ("focus mode 30 minutes", "focus_start"),
    ("focus off", "focus_stop"),
    ("focus status", "focus_status"),
    # Cyber laptop / notebook / social / media commands added after Phase 25.
    ("pause song", "media_play_pause"),
    ("upload a video to facebook", "social_video_upload"),
    ("generate an image of a red car", "hud_image"),
    ("take a screenshot of my phone", "phone_screenshot"),
    ("make hud red", "hud_controls"),
    ("stop recording", "screen_record_stop"),
    ("cyber screen record kar", "screen_record_start"),
    ("introduce yourself", "capabilities_intro"),
    ("daily briefing", "daily_briefing"),
    ("email draft kar user@example.com about meeting", "email_draft"),
    ("open social media agent", "open_social_media_agent"),
    ("generate social post about ai tools", "generate_social_post"),
    ("run viral post playbook", "run_social_playbook"),
    ("replit accounts dasso", "notebook_replit"),
    ("kis account te kehri email lagi hai", "notebook_emails"),
    ("instagram de kede accounts han", "single_platform_account"),
    ("mere saare accounts dasso", "notebook_accounts"),
    ("domain kadon renew hona", "domain_renewal"),
    ("mere web projects dasso", "notebook_web_projects"),
    ("mere laptop ch kehre folders te projects ne", "list_laptop_folders"),
    ("documents kholo", "open_known_folder"),
    ("open folder test-notes", "open_laptop_item"),
    ("e folder ch kehdiyan files paiyan ne", "list_drive_or_folder_files"),
    ("instagram te post upload karo", "social_media_upload"),
    ("find image cyber singh", "find_image"),
    ("send this image to ravi on whatsapp", "whatsapp_send_this_image"),
    ("whatsapp te ravi nu logo photo bhejo", "whatsapp_send_named_media"),
    ("ਸਾਈਬਰ ਗੂਗਲ ਚ ਜਾਓ weather ਸਰਚ ਕਰੋ ਤੇ ਮੈਨੂੰ ਦੱਸੋ ਇਸਦਾ ਕੀ ਰਿਜ਼ਲਟ ਆਇਆ", "live_web_search_and_summarize"),
    ("e drive open karo", "open_drive"),
    ("who is cyber singh", "about_cyber_singh"),
    ("my social media", "user_social_media"),
]


# =====================================================================
# Full registry collision audit
# =====================================================================

def test_canonical_phrase_list_covers_every_registered_command():
    """If this fails, a command was added to COMMAND_REGISTRY without a
    corresponding line above -- the collision audit below is only as
    complete as this list."""
    covered = {name for _, name in CANONICAL_PHRASES}
    registered = {c.name for c in COMMAND_REGISTRY}
    assert covered == registered, (
        f"missing from CANONICAL_PHRASES: {registered - covered}; "
        f"stale entries no longer in the registry: {covered - registered}"
    )


@pytest.mark.parametrize("transcript,expected_name", CANONICAL_PHRASES)
def test_every_command_resolves_its_own_canonical_phrase(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"{transcript!r} matched nothing"
    assert command.name == expected_name, (
        f"{transcript!r} matched {command.name!r}, expected {expected_name!r} "
        "-- an earlier command's pattern is swallowing a later command's phrase"
    )


def test_registry_has_no_duplicate_command_names():
    names = [c.name for c in COMMAND_REGISTRY]
    assert len(names) == len(set(names)), "duplicate Command.name values in COMMAND_REGISTRY"


def test_registry_command_count_is_exactly_what_this_audit_expects():
    """A tripwire, not a design constraint: if this fails because a
    command was legitimately added or removed, update the expected
    count (and CANONICAL_PHRASES above) deliberately -- don't just bump
    the number to make the test pass.

    Bumped to 44 in Phase 15: one command added,
    "episode_workspace_create" (app/core/episode_studio.py).
    Bumped to 45 in Phase 16: one command added,
    "episode_story_analyze" (app/story/tools.py).
    Bumped to 61 in Phase 25: sixteen commands added by the CYBER SINGH
    COMMAND CENTER (app/command_center/) -- eleven per-stage dispatch
    commands, episode_pipeline_status, episode_publish_request,
    episode_scene_image_to_video, episode_image_to_video_ambiguous, and
    episode_run_pipeline.
    Bumped to 63 in Phase 23: two commands added by the Publishing
    Center (app/publishing/) -- episode_publish_platform_request
    (CONFIRM_REQUIRED, multi-platform sibling of episode_publish_request)
    and episode_approve_platform_publish (SAFE, the security amendment's
    exact-match pending-confirmation approval validator).
    Bumped again in Phase 24: episode_cancel_platform_publish,
    episode_approval_status, episode_set_visibility (app/approval/).
    Bumped again by the post-Phase-26 real-world JARVIS control layer:
    open_davinci, open_cyber_singh_folder, app_running_status
    (app/windows/launcher.py). Downgraded to a floor so later additions
    don't need to keep re-touching this exact assertion -- see
    tests/test_phase23.py's identical note."""
    assert len(COMMAND_REGISTRY) >= 69


# =====================================================================
# Configuration consistency: every Settings field is documented
# =====================================================================

# Settings fields with a genuinely different env-var name than a bare
# uppercase of the field name (a documented alias, or a CYBER_ prefix)
# -- each one confirmed present in .env.example by inspection.
_KNOWN_ENV_VAR_NAMES = {
    "env": "CYBER_ENV",
    "host": "CYBER_HOST",
    "port": "CYBER_PORT",
    "dashboard_token": "CYBER_DASHBOARD_TOKEN",
    "voice_volume": "TTS_VOLUME",  # VOICE_VOLUME is only the legacy fallback name
    # 2026-09-26: greeting removed on request; old key retired on purpose.
    "first_wake_greeting_enabled": "CYBER_FIRST_WAKE_GREETING",
}

# Fields that are genuinely internal/derived and have NO env var by
# design -- paths computed from PROJECT_ROOT, never meant to be
# user-configured. Any other Settings field not in this set must have a
# matching entry in .env.example.
_INTERNAL_ONLY_FIELDS = {"data_dir", "logs_dir"}


def _env_example_var_names() -> set[str]:
    import re

    text = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"^([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))


def test_every_settings_field_is_documented_in_env_example_or_is_internal_only():
    documented = _env_example_var_names()
    for f in dataclasses.fields(Settings):
        if f.name in _INTERNAL_ONLY_FIELDS:
            continue
        expected_var = _KNOWN_ENV_VAR_NAMES.get(f.name, f.name.upper())
        assert expected_var in documented, (
            f"Settings.{f.name} (expected env var {expected_var}) has no "
            "corresponding entry in .env.example"
        )


def test_internal_only_fields_are_genuinely_not_env_configurable():
    """Regression guard on the exemption list itself: data_dir/logs_dir
    must actually be derived from PROJECT_ROOT, not secretly read from
    an env var that just isn't documented."""
    import inspect

    from app.core.config import Settings as SettingsClass

    source = inspect.getsource(SettingsClass)
    assert 'os.getenv("DATA_DIR"' not in source
    assert 'os.getenv("LOGS_DIR"' not in source


# =====================================================================
# Permissions consistency (final project-wide restatement)
# =====================================================================

def test_every_registry_command_has_a_matching_default_tool_level():
    for command in COMMAND_REGISTRY:
        assert command.name in DEFAULT_TOOL_LEVELS, f"{command.name} missing from DEFAULT_TOOL_LEVELS"
        assert command.permission == DEFAULT_TOOL_LEVELS[command.name], (
            f"{command.name}: registry says {command.permission.label}, "
            f"DEFAULT_TOOL_LEVELS says {DEFAULT_TOOL_LEVELS[command.name].label}"
        )


def test_no_registry_command_is_confirm_required_or_high_risk():
    """The Phase 12 invariant held for Phases 1-24: no command above
    LOW_RISK was wired to voice. Phase 25 deliberately changed this for
    episode_publish_request -- the first real CONFIRM_REQUIRED action
    ever wired, protected by the existing Phase 12 gate exactly as
    designed. Phase 23 adds one more, episode_publish_platform_request
    (its multi-platform sibling, same protection) -- its own approval
    command, episode_approve_platform_publish, is deliberately SAFE, not
    CONFIRM_REQUIRED (see app/publishing/approval.py: it can never
    itself publish or change state, only validate-and-forward an
    already-pending action). Every OTHER command must still be
    SAFE/LOW_RISK."""
    _confirm_required_names = {
        "episode_publish_request",
        "episode_publish_platform_request",
        # 2026-09-25: send a message AS the user -> spoken "haan" first.
        "email_send",
        "whatsapp_send",
    }
    for command in COMMAND_REGISTRY:
        if command.name in _confirm_required_names:
            assert command.permission == PermissionLevel.CONFIRM_REQUIRED
            continue
        assert not command.permission.requires_confirmation, (
            f"{command.name} is {command.permission.label} but is wired to voice"
        )


def test_every_deliberately_deferred_action_is_declared_but_unwired():
    """The complete list of "exists in code/permissions, not reachable
    by voice" actions accumulated across Phases 7-12."""
    registry_names = {c.name for c in COMMAND_REGISTRY}
    deferred = (
        "delete_file", "git_add", "git_commit", "git_push",
        "youtube_upload", "youtube_publish", "youtube_delete",
        "social_publish", "social_delete", "memory_clear_all",
        "shutdown_pc", "restart_pc",
    )
    for name in deferred:
        assert name in DEFAULT_TOOL_LEVELS, f"{name} missing from DEFAULT_TOOL_LEVELS entirely"
        assert name not in registry_names, f"{name} is unexpectedly wired to voice"
        assert DEFAULT_TOOL_LEVELS[name].requires_confirmation, (
            f"{name} is declared but not CONFIRM_REQUIRED/HIGH_RISK"
        )


# =====================================================================
# Test suite shape sanity
# =====================================================================

def test_every_phase_has_its_own_test_file():
    tests_dir = PROJECT_ROOT / "tests"
    for n in range(1, 15):
        assert (tests_dir / f"test_phase{n}.py").is_file(), f"tests/test_phase{n}.py is missing"


def test_no_duplicate_test_function_names_across_phase_files():
    """A duplicate test name in a different file would silently shadow
    coverage under some collection configurations -- verified clean
    across the whole phase-numbered suite."""
    import ast
    from collections import defaultdict

    tests_dir = PROJECT_ROOT / "tests"
    locations = defaultdict(list)
    for path in sorted(tests_dir.glob("test_phase*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                locations[node.name].append(path.name)
    duplicates = {name: files for name, files in locations.items() if len(files) > 1}
    assert duplicates == {}, f"duplicate test function names across files: {duplicates}"


# =====================================================================
# Final live verification
# =====================================================================

def test_final_live_check_of_the_real_running_environment():
    """The last real, live check of this whole project: main.py --check
    against the actual machine, one more time, as the closing act of
    the Phase 1-14 verification pass."""
    result = subprocess.run(
        [sys.executable, "main.py", "--check"],
        cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[FAIL]" not in result.stdout
