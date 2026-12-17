"""
Permission model for CYBER AI tools.

LEVEL_0  SAFE                — no confirmation needed
LEVEL_1  LOW_RISK             — no confirmation needed, but logged
LEVEL_2  CONFIRM_REQUIRED     — must ask "Are you sure?" before running
LEVEL_3  HIGH_RISK            — must ask "Are you sure?" AND is logged
                                 to the audit table regardless of outcome

This module only defines the model. Enforcement (wiring it into the tool
registry / orchestrator) lands in Phase 4 and Phase 12. Defining it now
means every tool built in later phases already has a place to declare
its risk level instead of bolting security on at the end.
"""
from __future__ import annotations

from enum import IntEnum


class PermissionLevel(IntEnum):
    SAFE = 0
    LOW_RISK = 1
    CONFIRM_REQUIRED = 2
    HIGH_RISK = 3

    @property
    def requires_confirmation(self) -> bool:
        return self >= PermissionLevel.CONFIRM_REQUIRED

    @property
    def label(self) -> str:
        return {
            PermissionLevel.SAFE: "SAFE",
            PermissionLevel.LOW_RISK: "LOW RISK",
            PermissionLevel.CONFIRM_REQUIRED: "CONFIRMATION REQUIRED",
            PermissionLevel.HIGH_RISK: "HIGH RISK",
        }[self]


# Example classification table — populated for real as tools are added
# in later phases. Kept here so the whole system has one source of truth
# for "how dangerous is this action".
DEFAULT_TOOL_LEVELS: dict[str, PermissionLevel] = {
    "hud_controls": PermissionLevel.SAFE,
    "hud_image": PermissionLevel.SAFE,
    "phone_screenshot": PermissionLevel.SAFE,
    "open_application": PermissionLevel.SAFE,
    "search_web": PermissionLevel.SAFE,
    "system_status": PermissionLevel.SAFE,
    "tell_time": PermissionLevel.SAFE,          # Phase 4
    # open_chrome/open_youtube: added in Phase 12's permissions-consistency
    # audit -- both commands already existed (Phase 4/5) with these exact
    # permission levels declared directly on their Command entries in
    # app/ai/commands.py, but were never mirrored into this table. Filling
    # the gap, not changing either level.
    "open_chrome": PermissionLevel.SAFE,        # Phase 4
    "open_youtube": PermissionLevel.LOW_RISK,   # Phase 4
    "open_url": PermissionLevel.LOW_RISK,
    "open_downloads": PermissionLevel.LOW_RISK,  # Phase 4
    "open_vscode": PermissionLevel.SAFE,          # Phase 5
    "open_notepad": PermissionLevel.SAFE,         # Phase 5
    "open_calculator": PermissionLevel.SAFE,      # Phase 5
    "open_file_explorer": PermissionLevel.SAFE,   # Phase 5
    "open_terminal": PermissionLevel.SAFE,        # Phase 5
    "open_settings": PermissionLevel.SAFE,        # Phase 5
    "battery_status": PermissionLevel.SAFE,       # Phase 5
    "resource_status": PermissionLevel.SAFE,      # Phase 5
    # Hardware controls (JARVIS Stage 1)
    "volume_set": PermissionLevel.SAFE,
    "volume_up": PermissionLevel.SAFE,
    "volume_down": PermissionLevel.SAFE,
    "volume_status": PermissionLevel.SAFE,
    "mute_audio": PermissionLevel.SAFE,
    "media_play_pause": PermissionLevel.SAFE,
    "social_video_upload": PermissionLevel.LOW_RISK,
    "unmute_audio": PermissionLevel.SAFE,
    "brightness_set": PermissionLevel.SAFE,
    "brightness_up": PermissionLevel.SAFE,
    "brightness_down": PermissionLevel.SAFE,
    "brightness_status": PermissionLevel.SAFE,
    "browser_open": PermissionLevel.SAFE,           # Phase 6
    "browser_close": PermissionLevel.SAFE,          # Phase 6
    "browser_navigate": PermissionLevel.LOW_RISK,   # Phase 6
    "browser_search": PermissionLevel.LOW_RISK,     # Phase 6
    "browser_read_page": PermissionLevel.SAFE,      # Phase 6
    "browser_scroll_down": PermissionLevel.SAFE,    # Phase 6
    "browser_scroll_up": PermissionLevel.SAFE,      # Phase 6
    "browser_get_info": PermissionLevel.SAFE,       # Phase 6
    # --- Phase 7: file management (app/files/tools.py) ---
    # All non-destructive and confined to a small allowlist of approved
    # folders -- see app/files/tools.py's module docstring. No delete
    # command exists; "delete_file" below stays CONFIRM_REQUIRED and
    # unimplemented until Phase 12 wires up real confirmation
    # enforcement, exactly as it was before this phase.
    "file_create_folder": PermissionLevel.LOW_RISK,  # Phase 7
    "file_create": PermissionLevel.LOW_RISK,         # Phase 7
    "file_list": PermissionLevel.SAFE,               # Phase 7
    "file_read": PermissionLevel.SAFE,               # Phase 7
    "file_move": PermissionLevel.LOW_RISK,           # Phase 7
    "delete_file": PermissionLevel.CONFIRM_REQUIRED,
    # --- Phase 8: coding assistant (app/automation/tools.py) ---
    # All confined to a single approved root (PROJECTS_ROOT) -- see
    # app/automation/tools.py's module docstring. git_add/git_commit/
    # git_push below stay CONFIRM_REQUIRED and unimplemented/unwired
    # (no Command in app/ai/commands.py can reach them) until Phase 12
    # wires up real confirmation enforcement, exactly like delete_file.
    "automation_open_vscode": PermissionLevel.SAFE,     # Phase 8
    "automation_git_status": PermissionLevel.SAFE,      # Phase 8
    "automation_git_pull": PermissionLevel.LOW_RISK,    # Phase 8
    "automation_run_tests": PermissionLevel.LOW_RISK,   # Phase 8
    "automation_run_build": PermissionLevel.LOW_RISK,   # Phase 8
    "git_add": PermissionLevel.CONFIRM_REQUIRED,
    "git_commit": PermissionLevel.CONFIRM_REQUIRED,
    "git_push": PermissionLevel.CONFIRM_REQUIRED,
    # --- Phase 9: YouTube module + shared episode workflow foundation
    # (app/core/episodes.py, app/core/davinci.py, app/youtube/tools.py) ---
    # SAFE: local validation, status reporting, metadata preparation,
    # and provider-availability checks -- no network call, no
    # credentials touched. youtube_upload/publish/delete are
    # CONFIRM_REQUIRED / HIGH_RISK and stay unimplemented/unwired (no
    # Command references them) until Phase 12 wires up real
    # confirmation enforcement, exactly like delete_file/git_push.
    "episode_prepare": PermissionLevel.SAFE,           # Phase 9
    "episode_status": PermissionLevel.SAFE,            # Phase 9
    "youtube_check_ready": PermissionLevel.SAFE,       # Phase 9
    "youtube_prepare_upload": PermissionLevel.SAFE,    # Phase 9
    "davinci_check_status": PermissionLevel.SAFE,      # Phase 9
    "youtube_upload": PermissionLevel.CONFIRM_REQUIRED,
    "youtube_publish": PermissionLevel.CONFIRM_REQUIRED,
    "youtube_delete": PermissionLevel.HIGH_RISK,
    # --- Phase 10: social media + local notifications
    # (app/social/tools.py, app/notifications/tools.py) ---
    "social_prepare_posts": PermissionLevel.SAFE,      # Phase 10
    "notification_send": PermissionLevel.SAFE,         # Phase 10
    "social_publish": PermissionLevel.CONFIRM_REQUIRED,
    "social_delete": PermissionLevel.HIGH_RISK,
    # --- Phase 11: local memory (app/memory/tools.py) ---
    # memory_forget deletes one named fact from CYBER AI's OWN local
    # preference store (never a real file or external account) -- see
    # that module's docstring for why it's LOW_RISK and wired, unlike
    # every other delete in this project. memory_clear_all (wipe
    # everything) is the bulk/high-blast-radius equivalent and stays
    # CONFIRM_REQUIRED and unwired, like every other bulk action here.
    "memory_remember": PermissionLevel.LOW_RISK,   # Phase 11
    "memory_recall": PermissionLevel.SAFE,          # Phase 11
    "memory_forget": PermissionLevel.LOW_RISK,      # Phase 11
    "memory_list": PermissionLevel.SAFE,            # Phase 11
    "memory_clear_all": PermissionLevel.CONFIRM_REQUIRED,
    # --- Phase 12: confirmation resolution (app/security/confirmation.py) ---
    "confirm_yes": PermissionLevel.SAFE,   # Phase 12
    "confirm_no": PermissionLevel.SAFE,    # Phase 12
    "shutdown_pc": PermissionLevel.HIGH_RISK,
    "restart_pc": PermissionLevel.HIGH_RISK,
    # --- Phase 15: Episode Studio (app/core/episode_studio.py) ---
    # Local, idempotent directory creation only (mkdir with
    # exist_ok=True) -- never removes or overwrites anything, no
    # external write. Same risk class as automation_open_vscode.
    "episode_workspace_create": PermissionLevel.SAFE,   # Phase 15
    # --- Phase 16: AI Story Engine (app/story/tools.py) ---
    # LOW_RISK, not CONFIRM_REQUIRED: a configured-generation request
    # that only ever produces LOCAL output on the episode's own record
    # -- never publishes or writes to an external account -- same
    # bucket as automation_run_tests/automation_run_build. It can never
    # fake success (NullAIStoryProvider never returns SUCCESS), so
    # wiring it directly to voice is safe.
    "episode_story_analyze": PermissionLevel.LOW_RISK,   # Phase 16
    # --- Phase 25: CYBER SINGH COMMAND CENTER (app/command_center/) ---
    # LOW_RISK: every stage-dispatch/pipeline-run command either performs
    # a purely local check or calls an EXISTING already-classified-safe
    # module function (app.story.tools/app.youtube.tools/app.core.davinci)
    # -- never a network write, never a publish. episode_pipeline_status
    # is SAFE (strictly read-only, mirrors episode_status).
    # episode_image_to_video_ambiguous is SAFE (it never resolves an
    # episode/scene -- it can only ever ask a clarifying question, never
    # act). episode_publish_request is the ONE command here that
    # actually reaches a real publish action
    # (app.youtube.tools.request_youtube_upload) and is CONFIRM_REQUIRED
    # -- gated by the existing Phase 12 confirmation mechanism exactly
    # like youtube_upload/social_publish already were; the Command
    # Center does not weaken or bypass that classification.
    "episode_stage_scenes": PermissionLevel.LOW_RISK,          # Phase 25
    "episode_stage_image_prompts": PermissionLevel.LOW_RISK,   # Phase 25
    "episode_stage_image_generate": PermissionLevel.LOW_RISK,  # Phase 25
    "episode_stage_image_qc": PermissionLevel.LOW_RISK,        # Phase 25
    "episode_stage_video_generate": PermissionLevel.LOW_RISK,  # Phase 25
    "episode_stage_video_qc": PermissionLevel.LOW_RISK,        # Phase 25
    "episode_stage_davinci": PermissionLevel.LOW_RISK,         # Phase 25
    "episode_stage_sound_color": PermissionLevel.LOW_RISK,     # Phase 25
    "episode_stage_thumbnail": PermissionLevel.LOW_RISK,       # Phase 25
    "episode_stage_metadata": PermissionLevel.LOW_RISK,        # Phase 25
    "episode_stage_export": PermissionLevel.LOW_RISK,          # Phase 25
    "episode_pipeline_status": PermissionLevel.SAFE,           # Phase 25
    "episode_publish_request": PermissionLevel.CONFIRM_REQUIRED,  # Phase 25
    "episode_scene_image_to_video": PermissionLevel.LOW_RISK,  # Phase 25
    "episode_image_to_video_ambiguous": PermissionLevel.SAFE,  # Phase 25
    "episode_run_pipeline": PermissionLevel.LOW_RISK,          # Phase 25
    # --- Phase 23: Publishing Center (app/publishing/) ---
    # episode_publish_platform_request is the multi-platform sibling of
    # Phase 25's episode_publish_request -- same CONFIRM_REQUIRED
    # classification, same real Phase 12 gate, just parameterized by
    # platform. episode_approve_platform_publish (the security
    # amendment's "Approve Episode <N> <platform> publish") is SAFE --
    # same risk class as confirm_yes/confirm_no: it can never itself
    # publish or change state, only validate-and-forward an
    # already-pending, already-CONFIRM_REQUIRED-gated action. See
    # app/publishing/approval.py.
    "episode_publish_platform_request": PermissionLevel.CONFIRM_REQUIRED,  # Phase 23
    "episode_approve_platform_publish": PermissionLevel.SAFE,             # Phase 23
    # Phase 24: episode_cancel_platform_publish is the same risk class as
    # episode_approve_platform_publish above -- it can never itself
    # publish or change state, only validate-and-forward an exact-match
    # cancellation of an existing pending confirmation.
    # episode_approval_status is read-only. episode_set_visibility is a
    # single local field write (default stays "private"; never
    # publishes anything) -- LOW_RISK, same class as Phase 22's metadata
    # field generation.
    "episode_cancel_platform_publish": PermissionLevel.SAFE,   # Phase 24
    "episode_approval_status": PermissionLevel.SAFE,           # Phase 24
    "episode_set_visibility": PermissionLevel.LOW_RISK,        # Phase 24
    # Real-world JARVIS control layer: open_davinci is the same risk
    # class as open_chrome/open_vscode (a fixed allowlisted local
    # launch); open_cyber_singh_folder is the same class as
    # open_downloads (a fixed known folder); app_running_status is
    # read-only.
    "open_davinci": PermissionLevel.SAFE,
    "open_cyber_singh_folder": PermissionLevel.LOW_RISK,
    "app_running_status": PermissionLevel.SAFE,
    # --- Cyber Phase 4: JARVIS Computer Control ---
    "focus_application": PermissionLevel.LOW_RISK,
    "close_application": PermissionLevel.LOW_RISK,
    "open_spotify": PermissionLevel.SAFE,
    "open_chatgpt": PermissionLevel.LOW_RISK,
    "open_fiverr": PermissionLevel.LOW_RISK,
    "open_project_folder": PermissionLevel.SAFE,
    "open_approved_file": PermissionLevel.LOW_RISK,
    # --- Cyber Phase 5: Smart Browser ---
    "browser_back": PermissionLevel.SAFE,
    "browser_forward": PermissionLevel.SAFE,
    "browser_new_tab": PermissionLevel.SAFE,
    "browser_switch_tab": PermissionLevel.SAFE,
    "browser_close_tab": PermissionLevel.SAFE,
    "browser_list_tabs": PermissionLevel.SAFE,
    "browser_safe_click": PermissionLevel.LOW_RISK,
    "browser_safe_fill": PermissionLevel.LOW_RISK,
    # --- Cyber Phase 6: Universal Knowledge + Web Intelligence ---
    "web_research": PermissionLevel.SAFE,
    # --- Cyber Phases 1-10 + voice fix rounds: commands that existed in
    # app/ai/commands.py but were never mirrored here (found by the
    # phase12/14/24 consistency tests). Levels copied from each Command,
    # except email_send / whatsapp_send, raised to CONFIRM_REQUIRED: they
    # send a message AS the user, and a misheard name/number must not go
    # out without a spoken "haan".
    "eyes_look": PermissionLevel.SAFE,
    "watch_screen": PermissionLevel.SAFE,
    "telegram_start": PermissionLevel.SAFE,
    "telegram_stop": PermissionLevel.SAFE,
    "telegram_status": PermissionLevel.SAFE,
    "daily_briefing": PermissionLevel.SAFE,
    "capabilities_intro": PermissionLevel.SAFE,
    "email_inbox": PermissionLevel.SAFE,
    "email_count": PermissionLevel.SAFE,
    "email_search": PermissionLevel.SAFE,
    "email_send": PermissionLevel.CONFIRM_REQUIRED,
    "email_draft": PermissionLevel.SAFE,
    "drive_list": PermissionLevel.SAFE,
    "drive_search": PermissionLevel.SAFE,
    "drive_storage": PermissionLevel.SAFE,
    "screen_record_start": PermissionLevel.SAFE,
    "screen_record_stop": PermissionLevel.SAFE,
    "google_status": PermissionLevel.SAFE,
    "brain_show": PermissionLevel.SAFE,
    "brain_status": PermissionLevel.SAFE,
    "calendar_events": PermissionLevel.SAFE,
    "calendar_today": PermissionLevel.SAFE,
    "calendar_create": PermissionLevel.LOW_RISK,
    "youtube_search": PermissionLevel.LOW_RISK,
    "spotify_current": PermissionLevel.SAFE,
    "spotify_play": PermissionLevel.SAFE,
    "spotify_pause": PermissionLevel.SAFE,
    "spotify_next": PermissionLevel.SAFE,
    "spotify_previous": PermissionLevel.SAFE,
    "spotify_search_play": PermissionLevel.SAFE,
    "spotify_volume": PermissionLevel.SAFE,
    "spotify_recent": PermissionLevel.SAFE,
    "spotify_connection": PermissionLevel.SAFE,
    "whatsapp_send": PermissionLevel.CONFIRM_REQUIRED,
    "whatsapp_status": PermissionLevel.SAFE,
    "scheduler_list": PermissionLevel.SAFE,
    "scheduler_create": PermissionLevel.LOW_RISK,
    "scheduler_cancel": PermissionLevel.SAFE,
    "scheduler_start": PermissionLevel.SAFE,
    "scheduler_stop": PermissionLevel.SAFE,
    "focus_start": PermissionLevel.SAFE,
    "focus_stop": PermissionLevel.SAFE,
    "focus_status": PermissionLevel.SAFE,
    # --- Cyber voice commands (app/ai/commands.py); levels mirror each
    # Command's own `permission` so the registry and this table agree. ---
    "open_social_media_agent": PermissionLevel.SAFE,
    "generate_social_post": PermissionLevel.SAFE,
    "run_social_playbook": PermissionLevel.SAFE,
    "notebook_replit": PermissionLevel.SAFE,
    "notebook_emails": PermissionLevel.SAFE,
    "single_platform_account": PermissionLevel.SAFE,
    "notebook_accounts": PermissionLevel.SAFE,
    "domain_renewal": PermissionLevel.SAFE,
    "notebook_web_projects": PermissionLevel.SAFE,
    "list_laptop_folders": PermissionLevel.SAFE,
    "open_known_folder": PermissionLevel.SAFE,
    "open_laptop_item": PermissionLevel.SAFE,
    "list_drive_or_folder_files": PermissionLevel.SAFE,
    "social_media_upload": PermissionLevel.LOW_RISK,
    "find_image": PermissionLevel.SAFE,
    "whatsapp_send_this_image": PermissionLevel.LOW_RISK,
    "whatsapp_send_named_media": PermissionLevel.LOW_RISK,
    "live_web_search_and_summarize": PermissionLevel.SAFE,
    "open_drive": PermissionLevel.SAFE,
    "about_cyber_singh": PermissionLevel.SAFE,
    "user_social_media": PermissionLevel.SAFE,
}
