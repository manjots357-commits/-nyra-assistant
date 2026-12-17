"""
Phase 4 command orchestrator: transcript -> matched Command -> executed
-> spoken response. This replaces Phase 2's fixed test acknowledgement
(the old `_build_test_response` in app/voice/pipeline.py) with real —
but strictly allowlisted — command execution. See app/ai/commands.py
for the registry itself and the "no shell execution from voice" design;
this module just walks that registry and reports the outcome.

Heavy/optional pieces (the real launcher, real system status) are
imported lazily inside `default_context()`, not at module load time,
consistent with the lazy-import pattern used throughout app/voice/* —
though in this case everything involved is stdlib/psutil, already a
hard dependency, so this is about keeping import-time side effects
minimal rather than making an optional dependency skippable.

Permission enforcement (Phase 12): execute_command() is the SOLE place
in this codebase that calls a Command's handler (verified by test —
see tests/test_phase12.py) -- app/voice/pipeline.py and everything else
that runs a voice command goes through this one function, so gating it
here gates every real path with no alternate bypass. A SAFE/LOW_RISK
command still runs immediately, exactly as always. A
CONFIRM_REQUIRED/HIGH_RISK command's handler is NOT called here at all
-- instead a PendingConfirmation is recorded (app/security/confirmation.py)
and a spoken "say yes/no" prompt is returned; the action only actually
runs if resolve_pending_confirmation(confirmed=True) is later called,
which app/ai/commands.py's confirm_yes/confirm_no commands do. See
_run_matched_command() and resolve_pending_confirmation() below.
"""
from __future__ import annotations

import re

from app.ai.commands import COMMAND_REGISTRY, Command, CommandContext, CommandError
from app.core.database import log_activity
from app.core.logging_setup import get_logger
from app.security.confirmation import (
    PendingConfirmation,
    audit_log_entry,
    get_confirmation_store,
)
from app.security.permissions import PermissionLevel

logger = get_logger("ai.orchestrator")


def _episode_status_text(episode_number: int) -> str:
    """
    Composes the full spoken status for "check episode <N>" / "show
    episode <N> status": local workflow state (app/core/episodes.py) +
    computed YouTube readiness (app/youtube/tools.py) + any prepared
    social post states (app/social/tools.py). Lives here, not in
    app/core/episodes.py, so that shared foundation module never has to
    import back from app/youtube or app/social -- see episodes.py's
    module docstring on layering.
    """
    from app.core.episode_studio import workspace_status_text
    from app.core.episodes import get_episode, save_episode
    from app.story.tools import story_analysis_status_text
    from app.youtube.tools import check_episode_youtube_status

    episode = get_episode(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    youtube_status = check_episode_youtube_status(episode)
    parts = [
        f"state is {episode.state.value.replace('_', ' ').lower()}",
        f"YouTube status is {youtube_status.replace('_', ' ').lower()}",
        workspace_status_text(episode_number),
        story_analysis_status_text(episode),
    ]
    if episode.social_posts:
        platform_bits = ", ".join(
            f"{platform} {post.get('state', 'DRAFT').lower()}"
            for platform, post in sorted(episode.social_posts.items())
        )
        parts.append(f"social posts: {platform_bits}")
    save_episode(episode)
    return f"Episode {episode_number}: " + "; ".join(parts) + "."


def default_context() -> CommandContext:
    """The real CommandContext used in production — backed by the actual
    launcher functions and real system status. Tests should build their
    own CommandContext (or a duck-typed fake) instead of using this."""
    from datetime import datetime

    from app.automation.tools import (
        git_pull,
        git_status,
        open_project_in_vscode,
        run_build,
        run_tests,
    )
    from app.browser.tools import (
        browser_close_current_tab,
        browser_go_back,
        browser_go_forward,
        browser_list_all_tabs,
        browser_open_new_tab,
        browser_safe_click_element,
        browser_safe_fill_field,
        browser_switch_to_tab,
        close_browser,
        get_page_info,
        navigate,
        open_browser,
        read_page,
        scroll,
        search,
    )
    from app.command_center.tools import (
        voice_approval_preview,
        voice_approve_platform_publish,
        voice_cancel_platform_publish,
        voice_generate_metadata_fields,
        voice_image_to_video,
        voice_pipeline_status,
        voice_publish_request,
        voice_request_platform_publish,
        voice_run_pipeline,
        voice_run_stage,
        voice_set_episode_visibility,
    )
    from app.core.episode_studio import voice_create_episode_workspace
    from app.core.episodes import voice_prepare_episode
    from app.story.tools import voice_analyze_episode_story
    from app.core.config import PROJECT_ROOT
    from app.core.system_status import get_system_status
    from app.files.tools import create_file, create_folder, list_folder, move_file, open_approved_file, read_file
    from app.memory.tools import forget, list_memories, recall, remember
    from app.social.tools import voice_prepare_social_posts
    from app.windows.launcher import (
        close_application,
        downloads_path,
        focus_application,
        is_app_running,
        launch_application_verified,
        launch_youtube_verified,
        open_application,
        open_folder,
        open_url,
    )
    from app.youtube.tools import voice_check_youtube_ready, voice_prepare_youtube_upload

    def _cyber_singh_folder_path() -> str:
        from app.image.references import reference_root

        return str(reference_root())

    return CommandContext(
        open_application=open_application,
        open_url=open_url,
        open_folder=open_folder,
        downloads_path=downloads_path,
        get_system_status=get_system_status,
        now=datetime.now,
        browser_open=open_browser,
        browser_close=close_browser,
        browser_navigate=navigate,
        browser_search=search,
        browser_read_page=read_page,
        browser_scroll=scroll,
        browser_get_info=get_page_info,
        file_create_folder=create_folder,
        file_create=create_file,
        file_list=list_folder,
        file_read=read_file,
        file_move=move_file,
        automation_open_vscode=open_project_in_vscode,
        automation_git_status=git_status,
        automation_git_pull=git_pull,
        automation_run_tests=run_tests,
        automation_run_build=run_build,
        episode_prepare=voice_prepare_episode,
        episode_status=_episode_status_text,
        youtube_check_ready=voice_check_youtube_ready,
        youtube_prepare_upload=voice_prepare_youtube_upload,
        social_prepare_posts=voice_prepare_social_posts,
        memory_remember=remember,
        memory_recall=recall,
        memory_forget=forget,
        memory_list=list_memories,
        episode_workspace_create=voice_create_episode_workspace,
        episode_story_analyze=voice_analyze_episode_story,
        command_center_run_stage=voice_run_stage,
        command_center_run_pipeline=voice_run_pipeline,
        command_center_status=voice_pipeline_status,
        command_center_image_to_video=voice_image_to_video,
        command_center_publish=voice_publish_request,
        command_center_generate_metadata_fields=voice_generate_metadata_fields,
        command_center_request_platform_publish=voice_request_platform_publish,
        command_center_approve_platform_publish=voice_approve_platform_publish,
        command_center_cancel_platform_publish=voice_cancel_platform_publish,
        command_center_approval_preview=voice_approval_preview,
        command_center_set_visibility=voice_set_episode_visibility,
        app_launch_verified=launch_application_verified,
        app_is_running=is_app_running,
        cyber_singh_folder_path=_cyber_singh_folder_path,
        youtube_open_verified=launch_youtube_verified,
        app_focus=focus_application,
        app_close=close_application,
        file_open_approved=open_approved_file,
        project_folder_path=lambda: str(PROJECT_ROOT),
        browser_back=browser_go_back,
        browser_forward=browser_go_forward,
        browser_new_tab=browser_open_new_tab,
        browser_switch_tab=browser_switch_to_tab,
        browser_close_tab=browser_close_current_tab,
        browser_list_tabs=browser_list_all_tabs,
        browser_safe_click=browser_safe_click_element,
        browser_safe_fill=browser_safe_fill_field,
        web_research=lambda topic, engine=None: __import__("app.ai.knowledge", fromlist=["get_research_engine"]).get_research_engine().research_and_reply(prompt=topic, engine=engine or "duckduckgo"),
    )


class CommandResult:
    __slots__ = ("ok", "command_name", "response", "error")

    def __init__(self, ok: bool, command_name: str = "", response: str = "", error: str = ""):
        self.ok = ok
        self.command_name = command_name
        self.response = response
        self.error = error


def find_command(transcript: str, registry: list[Command] | None = None):
    """Return the (command, match) for the FIRST command in `registry`
    whose pattern matches `transcript`, or (None, None) if nothing
    matches. Order matters — see the comment in commands.py."""
    for command in (registry if registry is not None else COMMAND_REGISTRY):
        m = command.match(transcript)
        if m:
            return command, m
    if registry is None:
        # Smart fallback: Punjabi/Punglish/garbled phrasing -> canonical
        # command re-matched against the same allowlisted registry.
        try:
            from app.ai.os_router import route
            return route(transcript, COMMAND_REGISTRY)
        except Exception as exc:
            logger.debug("os_router fallback error: %s", exc)
    return None, None


def execute_command(
    transcript: str,
    *,
    context: CommandContext | None = None,
    registry: list[Command] | None = None,
    speak: bool = False,
    use_agent: bool = True,
) -> CommandResult:
    """
    Gemini function-calling agent first (app/ai/gemini_agent.py), then the
    legacy regex registry as offline fallback.
    Match `transcript` against the allowlisted command registry and run
    whichever command matches. Never raises: an unrecognized transcript,
    a command that fails, or a genuinely unexpected error all come back
    as `CommandResult(ok=False, error=<a spoken-friendly message>)`
    rather than propagating — the voice pipeline always has something
    safe to say back to the user.
    """
    context = context if context is not None else default_context()
    transcript = (transcript or "").strip()

    from app.voice.echo_guard import is_self_echo, record_assistant_reply

    def _dispatch_speak(res: CommandResult) -> CommandResult:
        if res.ok and res.response:
            record_assistant_reply(res.response)
        if speak and res.ok and res.response and res.response.strip():
            try:
                from app.core.playback_controller import get_playback_controller
                get_playback_controller().speak_async(res.response)
            except Exception as exc:
                logger.warning("execute_command TTS dispatch error: %s", exc)
        return res

    if not transcript:
        return CommandResult(ok=False, error="I didn't catch any words in that recording.")

    if is_self_echo(transcript):
        logger.info("execute_command: suppressed self-echo transcript %r", transcript)
        return CommandResult(ok=True, command_name="echo_suppressed", response="")

    from app.voice.speaker_verify import LOCKED_NOW_REPLY, speaker_gate

    gate_reply = speaker_gate.special_reply(transcript) or speaker_gate.blocked_reply(transcript)
    if gate_reply is not None:
        gate_command = "voice_lock" if gate_reply == LOCKED_NOW_REPLY else "voice_locked"
        return _dispatch_speak(CommandResult(ok=True, command_name=gate_command, response=gate_reply))

    if registry is None:
        # A pending email draft wins over EVERY other route (agent, browser,
        # open_url, cyber_feature): "guess send karo" / "email send karo" /
        # "hanji bhej do" must send the draft, never open guess.com or Gmail.
        # A corrected address / text while a draft waits -> re-draft, re-read, never send.
        correction = handle_pending_email_correction(transcript)
        if correction is not None:
            return _dispatch_speak(correction)
        pending_email = get_confirmation_store().get()
        email_intent = _pending_email_intent_for(transcript, pending_email)
        if email_intent is not None:
            logger.info("Pending email draft: %s via %r", "send" if email_intent else "cancel", transcript)
            return _dispatch_speak(resolve_pending_confirmation(email_intent, expected_id=pending_email.id))
        # Voice email dictation with a remembered recipient -> draft + ask "yes",
        # never a bare Gmail tab (live run 2026-11-30).
        compose = handle_email_compose(transcript)
        if compose is not None:
            return _dispatch_speak(compose)
        # "YOUTUBE BAND KRO" closes ONE tab -- decided here, before Gemini can
        # pick manage_application(close, Chrome) and kill the whole browser.
        site = website_close_target(transcript)
        if site is not None:
            from app.ai.gemini_agent import browser_control
            res = browser_control("close_tab", site)
            logger.info("Website close %r -> close_tab(%s): %s", transcript, site, res.get("message"))
            return _dispatch_speak(CommandResult(
                ok=True, command_name="browser_close_website_tab", response=res.get("message", "")))
        # "pause song" / "gaana roko" -> the real Play/Pause media key, decided
        # here so Gemini can never turn it into mute_audio or "no command".
        from app.ai.commands import MEDIA_PLAY_PAUSE_COMMAND, media_play_pause_match
        media_match = media_play_pause_match(transcript)
        if media_match is not None:
            return _dispatch_speak(_run_matched_command(MEDIA_PLAY_PAUSE_COMMAND, media_match, context, transcript))
        # "ek video D drive chhun ke Facebook te upload karo" -> find a real
        # video (never an image) before Gemini can open a .png or bare facebook.com.
        from app.ai.commands import SOCIAL_VIDEO_UPLOAD_COMMAND, social_video_upload_match
        video_match = social_video_upload_match(transcript)
        if video_match is not None:
            return _dispatch_speak(_run_matched_command(SOCIAL_VIDEO_UPLOAD_COMMAND, video_match, context, transcript))
        # Bare wake word ("Cyber" / "Saiber") -> a warm "I'm listening".
        if is_bare_wake_word(transcript):
            return _dispatch_speak(CommandResult(ok=True, command_name="wake_ack", response=WAKE_ACK_REPLY))

    if registry is None and use_agent:
        agent_result = _try_gemini_agent(transcript)
        if agent_result is not None:
            return _dispatch_speak(agent_result)

    command, match = find_command(transcript, registry)
    if command is None:
        # Check fast-path local conversational fallback (< 0.01s) and rich local Gurmukhi Punjabi brain
        try:
            from app.ai.brain import (
                build_local_punjabi_brain_reply,
                is_provider_error_message,
                match_local_punjabi_brain_topic,
            )
            from app.ai.conversation import (
                ConversationIntent,
                build_fast_local_reply,
                classify_intent,
                get_conversation_session,
            )
            intent = classify_intent(transcript, registry=registry)
            if intent is ConversationIntent.CONVERSATION:
                session = get_conversation_session()
                conv_reply = build_fast_local_reply(transcript, session)
                if conv_reply and conv_reply.strip() and not is_provider_error_message(conv_reply):
                    logger.info("Fast conversational fallback matched for %r: %r", transcript, conv_reply[:60])
                    return _dispatch_speak(CommandResult(ok=True, command_name="conversational_reply", response=conv_reply))

                topic_reply = match_local_punjabi_brain_topic(transcript)
                if topic_reply:
                    logger.info("Local Punjabi brain topic matched for %r: %r", transcript, topic_reply[:60])
                    return _dispatch_speak(CommandResult(ok=True, command_name="local_punjabi_brain", response=topic_reply))

                if speak or is_provider_error_message(transcript):
                    brain_reply = build_local_punjabi_brain_reply(transcript)
                    return _dispatch_speak(CommandResult(ok=True, command_name="local_punjabi_brain", response=brain_reply))
        except Exception as exc:
            logger.debug("Orchestrator conversational fallback error: %s", exc)

        if is_bare_wake_word(transcript):
            return _dispatch_speak(CommandResult(ok=True, command_name="wake_ack", response=WAKE_ACK_REPLY))
        logger.info("No command matched transcript: %r", transcript)
        return CommandResult(
            ok=False,
            error=f'Sorry, I didn\'t understand that command: "{transcript}".',
        )

    if command.name == "email_send":
        # Same spoken-yes draft as email_draft: spelled address read back first.
        from app.ai.commands import email_send_needs_readback
        return _dispatch_speak(CommandResult(
            ok=True, command_name=command.name, response=email_send_needs_readback(match, context)))

    if command.permission.requires_confirmation:
        return _dispatch_speak(_request_confirmation(command, match, context, transcript))

    return _dispatch_speak(_run_matched_command(command, match, context, transcript))


_YES_WORDS = re.compile(
    r"^(?:yes|yeah|yep|confirm(?:ed)?|do it|go ahead|haan(?:\s*ji)?|haanji|ha+n?|han\s*ji|theek\s*hai|kar\s*do|"
    r"ਹਾਂ(?:\s*ਜੀ)?|ਹਾਂਜੀ|ਠੀਕ\s*ਹੈ|हाँ(?:\s*जी)?|हां)$",
    re.IGNORECASE,
)
_NO_WORDS = re.compile(
    r"^(?:no|nope|cancel|never\s*mind|nahi|nahin|na|naa|rehan\s*de|rehne\s*do|ruk\s*ja(?:o)?|ruko|"
    r"ਨਹੀਂ|ਨਾ|ਰਹਿਣ\s*ਦੇ|ਰੁਕ\s*ਜਾ(?:ਓ)?|ਰੁਕੋ|नहीं|ना|रुक\s*जा(?:ओ)?|रुको)$",
    re.IGNORECASE,
)
# Commands that must stay deterministic (never routed through Gemini).
_AGENT_BYPASS_COMMANDS = {"confirm_yes", "confirm_no", "capabilities_intro"}

EMAIL_DRAFT_COMMAND = "email_send_draft"
_EMAIL_ADDRESS_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
# Send/confirm words, incl. common STT mishearings of "yes" (guess, jess...).
_EMAIL_SEND_TOKENS = {
    "yes", "yeah", "yep", "yess", "yas", "yah", "guess", "jess", "jes", "yesh", "ges",
    "haan", "haanji", "hanji", "han", "ha", "haa", "ok", "okay", "theek", "thik",
    "send", "sent", "sende", "confirm", "confirmed", "approve", "approved",
    "ਹਾਂ", "ਹਾਂਜੀ", "ਸੈਂਡ", "ਸੇਂਡ", "ਠੀਕ", "हाँ", "हां", "हाँजी", "सेंड", "ठीक",
}
_EMAIL_SEND_PREFIXES = ("bhej", "ਭੇਜ", "भेज")
_EMAIL_NEGATIVE_TOKENS = {
    "no", "nope", "nahi", "nahin", "nai", "nhi", "mat", "cancel", "cancelled", "rehan",
    "rehne", "dont", "don't", "stop", "ruk", "ruko", "rukja", "ਨਹੀਂ", "ਨਹੀ", "ਮਤ", "ਰਹਿਣ", "ਕੈਂਸਲ",
    "ਰੁਕ", "ਰੁਕੋ", "नहीं", "मत", "रहने", "रुक", "रुको",
}
_EMAIL_NEGATIVE_ALONE = {"na", "naa", "ਨਾ", "ना"}
# Edits ("subject badal do", "body vich add karo") go to the agent to re-draft.
_EMAIL_EDIT_TOKENS = {
    "change", "badal", "badlo", "edit", "update", "likh", "likho", "likhna", "add", "replace",
    "subject", "body", "ਬਦਲ", "ਬਦਲੋ", "ਲਿਖ", "ਲਿਖੋ", "ਲਿਖਣਾ",
}
# A different channel ("whatsapp message send karo") is not about the email.
_EMAIL_OTHER_CHANNEL_TOKENS = {"whatsapp", "message", "msg", "sms", "file", "photo", "video", "song"}


def is_pending_email(pending) -> bool:
    return pending is not None and getattr(pending.command, "name", "") == EMAIL_DRAFT_COMMAND


WAKE_ACK_REPLY = "ਹਾਂਜੀ ਦੱਸੋ, ਮੈਂ ਸੁਣ ਰਹੀ ਹਾਂ।"
_WAKE_NAME_RE = re.compile(r"\b(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|siber|syber)\b|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ)|साइबर(?!\s+सिंह)", re.IGNORECASE)


def is_bare_wake_word(transcript: str) -> bool:
    """'Cyber' / 'Cyber!' / 'Hey Cyber' -- only the name, no request."""
    text = (transcript or "").strip()
    if not text or not _WAKE_NAME_RE.search(text):
        return False
    from app.ai.gemini_agent import _strip_wake_words
    return _strip_wake_words(text) == ""


def website_close_target(transcript: str) -> str | None:
    """'YouTube band karo' -> 'youtube' (close that TAB only), else None."""
    try:
        from app.ai.os_router import website_close_target as _target
        return _target(transcript)
    except Exception as exc:
        logger.debug("website_close_target failed: %s", exc)
        return None


def pending_email_intent(transcript: str) -> bool | None:
    return _pending_email_intent_for(transcript, get_confirmation_store().get())


def _pending_email_intent_for(transcript: str, pending: PendingConfirmation | None) -> bool | None:
    """With an email draft pending: True = send it, False = cancel it,
    None = not about the pending draft (route normally). Deliberately loose
    on the "send" side because STT mangles "yes" (guess/jess), but only
    ever acts on the one draft the user already heard read aloud."""
    if not is_pending_email(pending):
        return None
    text = (transcript or "").lower()
    if _EMAIL_ADDRESS_RE.search(text):
        return None  # a new recipient = a new draft, not a confirmation
    clean = re.sub(r"[^\w\s'ऀ-੿]", " ", text)
    words = clean.split()
    if words and words[0] in {"cyber", "saiber", "ਸਾਈਬਰ", "ਸਾਇਬਰ", "साइबर"} and (len(words) == 1 or words[1] not in {"singh", "ਸਿੰਘ", "सिंह"}):
        words = words[1:]
    if not words:
        return None
    joined = " ".join(words)
    if _NO_WORDS.match(joined) or (len(words) == 1 and words[0] in _EMAIL_NEGATIVE_ALONE):
        return False
    if any(w in _EMAIL_NEGATIVE_TOKENS for w in words):
        return False
    if _YES_WORDS.match(joined):
        return True
    mentions_email = any("mail" in w or "ਮੇਲ" in w or "मेल" in w for w in words)
    if not mentions_email and any(w in _EMAIL_OTHER_CHANNEL_TOKENS for w in words):
        return None
    wants_send = any(w in _EMAIL_SEND_TOKENS or w.startswith(_EMAIL_SEND_PREFIXES) for w in words)
    if not wants_send:
        return None
    if any(w.startswith(tuple(_EMAIL_EDIT_TOKENS)) for w in words if w not in _EMAIL_SEND_TOKENS):
        return None
    return True


# ---- voice email dictation: "X@gmail.com" ... "ਮੇਲ ਕਰੋ ਤੇ ਲਿਖੋ ਹੈਲੋ ਸਾਈਬਰ ਸਿੰਘ" ----------
# Live run 2026-11-30: the address and the text came in separate turns, and
# Gemini only opened Gmail. These turns are decided here, before the agent:
# remember the address, draft with the dictated text, ask for a spoken "yes".
_EMAIL_MEMORY: dict = {"to": None, "to_at": 0.0, "body": None, "body_at": 0.0, "awaiting_body_at": 0.0}
_EMAIL_RECIPIENT_TTL = 15 * 60.0
_EMAIL_BODY_TTL = 3 * 60.0
_EMAIL_AWAIT_BODY_TTL = 90.0
_MAIL_WORD_RE = re.compile(r"\b(?:e-?mails?|gmail|mails?)\b|ਈ-?ਮੇਲ|ਮੇਲ(?!ਾ)|ई-?मेल|मेल", re.IGNORECASE)
_EMAIL_WRITE_RE = re.compile(
    r"(?:^|\s)(?:likho|likh\s*do|likh\s*deo|likh\s*dio|likhdo|likh|write|type\s+karo|"
    r"ਲਿਖੋ|ਲਿਖ\s*ਦਿਓ|ਲਿਖ\s*ਦੋ|ਲਿਖ\s*ਦੇ|ਲਿਖ|लिखो|लिख\s*दो|लिख)"
    r"(?:\s+(?:ki|ke|that|ਕਿ|कि))?\s+",
    re.IGNORECASE,
)
_EMAIL_COMPOSE_RE = re.compile(
    r"\b(?:e-?mail|mail)\s+(?:kar|karo|kardo|kar\s+do|bhej|bhejo|bhej\s+do|send)\b|\bsend\s+(?:an?\s+)?e-?mail\b|"
    r"\bcompose\b|ਮੇਲ\s+ਕਰ|ਮੇਲ\s+ਭੇਜ|ਈਮੇਲ\s+ਕਰ|ਈਮੇਲ\s+ਭੇਜ|मेल\s+कर|मेल\s+भेज",
    re.IGNORECASE,
)
_EMAIL_TRAILING_SEND_RE = re.compile(
    r"[\s,.]*(?:(?:te|ate|and|aur|ਤੇ|ਅਤੇ|और)\s+)?(?:send|bhej|ਭੇਜ|भेज|ਸੈਂਡ)\S*"
    r"(?:\s+(?:karo|kar|do|deo|dio|dena|ਕਰੋ|ਕਰ|ਦਿਓ|ਦੋ|ਦੇਣਾ|दो|करो|ਜੀ|ji))*[\s.!?।]*$",
    re.IGNORECASE,
)
# "new mail type karo" / "mail likho" / "ਨਵੀਂ ਮੇਲ" with nothing else: start the
# draft flow (ask for the address) instead of letting the agent click Gmail's
# Compose button, which the browser automation blocks.
_EMAIL_NEW_RE = re.compile(
    r"\bnew\s+e-?mail\b|\bnew\s+mail\b|\bcompose\b|\b(?:e-?mail|mail)\s+(?:type|likh|likho|likhna|write|compose|draft)\b|"
    r"ਨਵੀਂ\s+ਈ?-?ਮੇਲ|ਨਵਾਂ\s+ਈ?-?ਮੇਲ|ਈ?-?ਮੇਲ\s+(?:ਟਾਈਪ|ਲਿਖ)|नया\s+ई?-?मेल|नई\s+ई?-?मेल|ई?-?मेल\s+(?:टाइप|लिख)",
    re.IGNORECASE,
)
_EMAIL_TOPIC_WORDS = (" about ", " bare ", " baare ", " regarding ", " ਬਾਰੇ ", " बारे ")
EMAIL_AGENT_FAILED_REPLY = "ਮਾਫ਼ ਕਰਨਾ, ਮੇਲ ਉੱਥੇ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ। ਈਮੇਲ ਐਡਰੈੱਸ ਦੱਸੋ, ਮੈਂ ਡਰਾਫਟ ਬਣਾ ਦਿੰਦੀ ਹਾਂ।"


def _email_now() -> float:
    import time
    return time.monotonic()


def remembered_email_recipient() -> str | None:
    to = _EMAIL_MEMORY.get("to")
    if to and _email_now() - _EMAIL_MEMORY.get("to_at", 0.0) <= _EMAIL_RECIPIENT_TTL:
        return to
    return None


def _remembered_email_body() -> str | None:
    body = _EMAIL_MEMORY.get("body")
    if body and _email_now() - _EMAIL_MEMORY.get("body_at", 0.0) <= _EMAIL_BODY_TTL:
        return body
    return None


def _awaiting_email_body() -> bool:
    at = _EMAIL_MEMORY.get("awaiting_body_at", 0.0)
    return bool(at) and _email_now() - at <= _EMAIL_AWAIT_BODY_TTL and remembered_email_recipient() is not None


def clear_email_memory() -> None:
    _EMAIL_MEMORY.update(to=None, to_at=0.0, body=None, body_at=0.0, awaiting_body_at=0.0)


def _dictated_email_body(transcript: str) -> str:
    """Text after the last 'likho/ਲਿਖੋ/write', minus a trailing 'te bhej do'."""
    text = (transcript or "").strip()
    matches = list(_EMAIL_WRITE_RE.finditer(text))
    if not matches:
        return ""
    body = text[matches[-1].end():]
    body = _EMAIL_ADDRESS_RE.sub(" ", body)
    body = _EMAIL_TRAILING_SEND_RE.sub("", body)
    return re.sub(r"\s+", " ", body).strip(" \t\"'“”‘’.,।")


def _other_registry_hit(transcript: str) -> bool:
    return any(c.name not in _AGENT_BYPASS_COMMANDS and c.match(transcript) for c in COMMAND_REGISTRY)


_SPOKEN_EMAIL_RE = re.compile(
    r"\b([a-z0-9._+-]+(?:\s+[0-9]+)?)\s+(?:at\s+the\s+rate(?:\s+of)?|at\s*the\s*rate|attherate|at)\s+"
    r"(gmail|yahoo|outlook|hotmail|icloud)\s*(?:dot|\.)\s*(com|in|co\.in)\b",
    re.IGNORECASE,
)


def _spoken_email_to_text(text: str) -> str:
    """'cybersinghai0506 at the rate gmail dot com' -> 'cybersinghai0506@gmail.com'."""
    return _SPOKEN_EMAIL_RE.sub(
        lambda m: f"{m.group(1).replace(' ', '').lower()}@{m.group(2).lower()}.{m.group(3).lower()}", text or "")


def _email_compose_plan(transcript: str) -> tuple[str, str | None, str] | None:
    """Pure check (no side effects): (kind, recipient, body) when this turn is
    voice email dictation Cyber should handle itself, else None."""
    text = _spoken_email_to_text((transcript or "").strip())
    if not text or is_pending_email(get_confirmation_store().get()):
        return None
    low = f" {text.lower()} "
    address = (_EMAIL_ADDRESS_RE.search(text) or [None])[0]
    address = address.rstrip(".,") if address else None
    mail_word = bool(_MAIL_WORD_RE.search(text.replace(address or "\0", " ")))
    if not mail_word and any(w in low.split() for w in _EMAIL_OTHER_CHANNEL_TOKENS):
        return None
    body = _dictated_email_body(text) if (mail_word or address) else ""
    recipient = address or remembered_email_recipient()
    if body:
        return ("draft" if recipient else "ask_recipient", recipient, body)
    if address:
        if any(w in low for w in _EMAIL_TOPIC_WORDS):
            return None  # "mail X about the meeting" -> the agent writes the text
        if any(c.name in ("email_send", "email_draft") and c.match(text) for c in COMMAND_REGISTRY):
            return None
        return ("draft" if _remembered_email_body() else "noted", address, _remembered_email_body() or "")
    compose_intent = _EMAIL_COMPOSE_RE.search(text) or _EMAIL_NEW_RE.search(text)
    if mail_word and recipient and compose_intent and not any(w in low for w in _EMAIL_TOPIC_WORDS):
        return ("ask_body", recipient, "")
    if mail_word and not recipient and _EMAIL_NEW_RE.search(text) and not any(w in low for w in _EMAIL_TOPIC_WORDS):
        return ("ask_recipient", None, "")
    if _awaiting_email_body() and not mail_word and not _NO_WORDS.match(text.lower().strip(" .!?।"))\
            and not _other_registry_hit(text) and not is_bare_wake_word(text):
        return ("draft", recipient, text.strip(" \"'“”.,।"))
    return None


def _pending_email_correction(transcript: str) -> tuple[str, str, str] | None:
    """Pure check: with a draft pending, a new address and/or 'likho <text>'
    -> the corrected (to, subject, body). None = not a correction."""
    pending = get_confirmation_store().get()
    if not is_pending_email(pending):
        return None
    from app.google.drafting import get_draft_preview
    draft = get_draft_preview(pending.id)
    if not draft:
        return None
    text = _spoken_email_to_text((transcript or "").strip())
    address = (_EMAIL_ADDRESS_RE.search(text) or [None])[0]
    address = address.rstrip(".,") if address else None
    new_body = _dictated_email_body(text)
    to = address if address and address.lower() != draft["to"].lower() else draft["to"]
    if to == draft["to"] and not new_body:
        return None
    subject, body = draft["subject"], draft["body"]
    if new_body:
        if subject == body.splitlines()[0][:60]:
            subject = new_body.splitlines()[0][:60]  # subject was derived from the old text
        body = new_body
    return to, subject, body


def handle_pending_email_correction(transcript: str) -> CommandResult | None:
    """Re-park the pending draft with the corrected address/text and read it
    back again. Never sends: a fresh spoken "yes" is still required."""
    try:
        fixed = _pending_email_correction(transcript)
    except Exception as exc:
        logger.debug("pending email correction check failed: %s", exc)
        return None
    if fixed is None:
        return None
    to, subject, body = fixed
    from app.ai.commands import park_email_draft
    ctx = getattr(get_confirmation_store().get(), "context", None) or default_context()
    _EMAIL_MEMORY.update(to=to, to_at=_email_now())
    logger.info("Pending email draft corrected -> to=%s (%d chars); waiting for a spoken yes.", to, len(body))
    return CommandResult(ok=True, command_name="email_draft",
                         response=park_email_draft(to, subject, body, ctx, transcript=transcript))


def is_email_compose_turn(transcript: str) -> bool:
    try:
        return _email_compose_plan(transcript) is not None or _pending_email_correction(transcript) is not None
    except Exception as exc:
        logger.debug("email compose check failed: %s", exc)
        return False


def handle_email_compose(transcript: str) -> CommandResult | None:
    """Act on _email_compose_plan(): remember the address / text, or park a
    draft behind the existing spoken-yes approval. Never opens a browser."""
    plan = _email_compose_plan(transcript)
    if plan is None:
        return None
    kind, to, body = plan
    now = _email_now()
    if to:
        _EMAIL_MEMORY.update(to=to, to_at=now)
    if kind == "noted":
        _EMAIL_MEMORY["awaiting_body_at"] = now
        return CommandResult(ok=True, command_name="email_recipient_noted",
                             response=f"ਠੀਕ ਹੈ, ਈਮੇਲ ਐਡਰੈੱਸ ਨੋਟ ਕਰ ਲਿਆ: {to}। ਦੱਸੋ ਈਮੇਲ ਵਿੱਚ ਕੀ ਲਿਖਣਾ ਹੈ?")
    if kind == "ask_body":
        _EMAIL_MEMORY["awaiting_body_at"] = now
        return CommandResult(ok=True, command_name="email_ask_body",
                             response=f"{to} ਨੂੰ ਈਮੇਲ ਵਿੱਚ ਕੀ ਲਿਖਣਾ ਹੈ? ਦੱਸੋ।")
    if kind == "ask_recipient":
        if body:
            _EMAIL_MEMORY.update(body=body, body_at=now)
        return CommandResult(ok=True, command_name="email_ask_recipient",
                             response="ਈਮੇਲ ਕਿਸ ਨੂੰ ਭੇਜਣੀ ਹੈ? ਈਮੇਲ ਐਡਰੈੱਸ ਦੱਸੋ।")
    from app.ai.gemini_agent import draft_email
    _EMAIL_MEMORY.update(body=None, body_at=0.0, awaiting_body_at=0.0)
    try:
        res = draft_email(to, body=body)
    except Exception as exc:
        logger.warning("Voice email draft failed: %s", exc)
        return CommandResult(ok=False, command_name="email_draft",
                             error="ਮਾਫ਼ ਕਰਨਾ, ਈਮੇਲ ਡਰਾਫਟ ਨਹੀਂ ਬਣ ਸਕਿਆ। ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।")
    logger.info("Voice email dictation: draft to %s (%d chars), waiting for a spoken yes.", to, len(body))
    return CommandResult(ok=True, command_name="email_draft", response=res.get("message") or "")


def _try_gemini_agent(transcript: str) -> CommandResult | None:
    """Yes/No for a pending action, capability intro, then the Gemini agent.
    Returns None to let the legacy registry handle the transcript."""
    clean = re.sub(r"[^\w\sऀ-੿]", "", transcript).strip().lower()
    clean = re.sub(r"^(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ)|साइबर(?!\s+सिंह))\s+", "", clean)
    for command in COMMAND_REGISTRY:
        if command.name in _AGENT_BYPASS_COMMANDS and command.match(transcript):
            return None  # legacy confirm_yes / confirm_no / capabilities_intro
    pending = get_confirmation_store().get()
    if pending is not None:
        if _YES_WORDS.match(clean):
            return resolve_pending_confirmation(True, expected_id=pending.id)
        if _NO_WORDS.match(clean):
            return resolve_pending_confirmation(False, expected_id=pending.id)
    try:
        from app.ai.gemini_agent import run_agent

        reply = run_agent(transcript)
    except Exception as exc:
        logger.warning("Gemini agent error, using legacy commands: %s", exc)
        return None
    if reply is None or not (reply.text or "").strip():
        return None
    names = "+".join(name for name, _a, _r in reply.tool_calls) or "chat"
    if reply.ok:
        return CommandResult(ok=True, command_name=f"agent:{names}", response=reply.text)
    if _MAIL_WORD_RE.search(transcript or ""):
        # A blocked/failed Gmail click is not shown as a raw error: one short
        # Gurmukhi line that hands over to the spoken-yes draft flow.
        logger.info("Agent mail action failed (%s: %r); offering the draft flow.", names, (reply.text or "")[:120])
        return CommandResult(ok=True, command_name="email_ask_recipient", response=EMAIL_AGENT_FAILED_REPLY)
    return CommandResult(ok=False, command_name=f"agent:{names}", error=reply.text)


def _run_matched_command(
    command: Command, match: "object", context: CommandContext, transcript: str
) -> CommandResult:
    """
    The actual execute-and-format-result step -- shared by the normal
    SAFE/LOW_RISK path above and by resolve_pending_confirmation()'s
    later re-execution of a previously gated CONFIRM_REQUIRED/HIGH_RISK
    command. Never raises: see execute_command()'s own docstring.
    """
    try:
        response = command.handle(match, context)
        logger.info("Executed command %r for transcript %r", command.name, transcript)
        log_activity("ai", f"Command executed: {command.name}", transcript)
        return CommandResult(ok=True, command_name=command.name, response=response)
    except CommandError as exc:
        logger.warning("Command %r failed: %s", command.name, exc)
        log_activity("ai", f"Command failed: {command.name}", str(exc), level="error")
        return CommandResult(ok=False, command_name=command.name, error=str(exc))
    except Exception as exc:  # pragma: no cover - safety net for the unexpected
        logger.exception("Unexpected error executing command %r", command.name)
        log_activity(
            "ai", f"Command failed (unexpected): {command.name}", str(exc), level="error"
        )
        return CommandResult(
            ok=False,
            command_name=command.name,
            error=f"Something went wrong running that command: {exc}",
        )


def _request_confirmation(
    command: Command, match: "object", context: CommandContext, transcript: str
) -> CommandResult:
    """
    Called instead of running the handler when command.permission is
    CONFIRM_REQUIRED or HIGH_RISK. Records a PendingConfirmation (see
    app/security/confirmation.py) and returns a spoken prompt -- the
    handler is never invoked here. If another confirmation was already
    pending, it is superseded (replaced) and audit-logged as such
    rather than silently dropped.
    """
    store = get_confirmation_store()
    pending = PendingConfirmation(command=command, match=match, context=context, transcript=transcript)
    previous = store.set(pending)
    if previous is not None:
        audit_log_entry(
            previous.command.name, previous.command.permission,
            confirmed=False, result="superseded", detail=previous.transcript,
        )

    audit_log_entry(command.name, command.permission, confirmed=False, result="pending", detail=transcript)
    logger.info("Command %r requires confirmation (%s); awaiting yes/no.", command.name, pending.id)

    verb = "high-risk action" if command.permission == PermissionLevel.HIGH_RISK else "action"
    description = command.description or command.name
    message = (
        f'That\'s a {verb} that requires confirmation: "{description}". '
        'Say "yes" to confirm, or "no" to cancel.'
    )
    return CommandResult(ok=True, command_name=command.name, response=message)


def resolve_pending_confirmation(confirmed: bool, *, expected_id: str | None = None) -> CommandResult:
    """
    Resolves whatever confirmation is currently pending: if `confirmed`
    is True, actually runs the gated command now (via
    _run_matched_command(), the same execution/error-formatting path
    every normal command uses) and audit-logs the real outcome; if
    False, discards it and audit-logs a cancellation. Returns a plain
    informational CommandResult (never an error) if nothing was
    pending -- that's a normal condition (a stray "yes"/"no" with
    nothing waiting on it), not a failure.
    """
    store = get_confirmation_store()
    pending = store.consume(expected_id=expected_id)
    if pending is None:
        if expected_id is not None and store.get() is not None:
            return CommandResult(ok=False, error="The pending action changed. Review it before confirming or cancelling.")
        return CommandResult(ok=True, response="There's nothing waiting for confirmation.")

    command: Command = pending.command  # type: ignore[assignment]

    if not confirmed:
        audit_log_entry(command.name, command.permission, confirmed=False, result="cancelled", detail=pending.transcript)
        logger.info("Cancelled pending action %r (%s)", command.name, pending.id)
        if command.name == EMAIL_DRAFT_COMMAND:
            return CommandResult(ok=True, command_name=command.name,
                                 response="ਠੀਕ ਹੈ, ਈਮੇਲ ਨਹੀਂ ਭੇਜੀ। ਡਰਾਫਟ ਰੱਦ ਕਰ ਦਿੱਤਾ।")
        description = command.description or command.name
        return CommandResult(ok=True, command_name=command.name, response=f'Cancelled: "{description}".')

    logger.info("Confirmed pending action %r (%s)", command.name, pending.id)
    result = _run_matched_command(command, pending.match, pending.context, pending.transcript)
    audit_log_entry(
        command.name, command.permission, confirmed=True,
        result="success" if result.ok else "failed",
        detail=result.response if result.ok else result.error,
    )
    return result
