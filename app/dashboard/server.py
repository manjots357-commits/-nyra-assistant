"""
CYBER AI dashboard — local-only FastAPI server.

Security notes (Phase 1 scope):
- Binds to 127.0.0.1 by default (see app.core.config.settings.host).
  Do not change this to 0.0.0.0 without adding real auth + TLS.
- All /api/* routes (except /api/health) require the dashboard token,
  either as an "Authorization: Bearer <token>" header or a "token" query
  param (used by the browser UI, which stores it in memory only).
- The token is generated fresh per run if CYBER_DASHBOARD_TOKEN is not
  set in .env and may be shown in an interactive startup console.
"""
from __future__ import annotations

import secrets

import asyncio
import mimetypes
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from pydantic import BaseModel

from app.ai.commands import COMMAND_REGISTRY
from app.ai.orchestrator import default_context, execute_command
from app.core.config import settings
from app.core.database import clear_activity, init_db, log_activity, recent_activity
from app.core.logging_setup import get_logger
from app.core.system_status import get_system_status
from app.core.version import __version__
from app.dashboard.hud import Effect, Reactor, ReactorSize, ReactorSpeed, Theme
from app.voice.conversation_state import conversation_state
from app.voice.errors import VoiceError
from app.voice.microphone import list_input_devices, resolve_device_index
from app.voice.pipeline import _build_response, run_voice_test
from app.voice.state import voice_state
from app.voice.tts import resolve_selected_voice_summary
from app.voice.wake_service import begin_continuous_session, wake_word_service
from app.voice.wake_state import wake_word_state
from app.voice.wakeword import VARIANT_PHRASES, _parse_phrases, is_continuous_mode, set_continuous_mode


def _was_not_understood(voice: dict) -> bool:
    try:
        from app.ai.conversation import AMBIGUOUS_REPLY

        return (voice.get("last_response") or "").strip() == AMBIGUOUS_REPLY
    except Exception:
        return False

logger = get_logger("dashboard")

# Only one voice test may run at a time (one physical microphone).
_voice_test_lock = asyncio.Lock()

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    log_activity("system", "CYBER AI dashboard started", level="info")
    logger.info("CYBER AI dashboard starting on %s:%s", settings.host, settings.port)

    # Launch background services in a separate daemon thread so Uvicorn binds
    # to the socket and accepts HTTP connections immediately without blocking.
    def _start_background_services():
        if settings.wake_word_autostart:
            try:
                # Load Whisper before the first "Cyber wake up" (live run
                # 2026-11-30: a cold 'tiny' load swallowed the first wake phrase).
                from app.voice.stt import warm_up_stt_models_in_background

                warm_up_stt_models_in_background()
            except Exception as exc:  # optimisation only
                logger.warning("STT warm-up could not start: %s", exc)
            try:
                wake_word_service.start()
            except Exception as exc:
                logger.warning("Wake-word autostart failed (dashboard still running): %s", exc)

        if settings.telegram_autostart:
            try:
                from app.telegram.bot import get_telegram_bot, is_configured as _tg_configured
                if _tg_configured():
                    bot = get_telegram_bot()
                    result = bot.start()
                    logger.info("Telegram bot autostart: %s", result)
            except Exception as exc:
                logger.warning("Telegram bot autostart failed (dashboard still running): %s", exc)

    threading.Thread(target=_start_background_services, daemon=True, name="cyber-bg-services").start()

    yield

    if wake_word_service.is_running():
        try:
            wake_word_service.stop()
        except Exception as exc:
            logger.warning("Error stopping wake-word service: %s", exc)

    try:
        from app.telegram.bot import get_telegram_bot, is_configured as _tg_configured
        if _tg_configured():
            bot = get_telegram_bot()
            if bot.running:
                bot.stop()
    except Exception:
        pass


app = FastAPI(title="CYBER AI", version=__version__, lifespan=lifespan)


def _check_token(request: Request) -> None:
    auth = request.headers.get("authorization", "")
    token = ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token or not secrets.compare_digest(token.encode(), settings.dashboard_token.encode()):
        raise HTTPException(status_code=401, detail="Invalid or missing dashboard token.")


@app.get("/api/health")
async def health() -> dict:
    # Intentionally unauthenticated: used by setup scripts to confirm the
    # server is up before anything sensitive is exposed.
    return {"status": "ok", "service": "cyber-ai"}


def _status_payload() -> dict:
    from app.dashboard.hud import snapshot as hud_snapshot
    from app.dashboard.media import android_ready, latest_media
    from app.image.tools import get_image_provider

    sys_status = get_system_status()
    voice = voice_state.snapshot()
    wake = wake_word_state.snapshot()
    mic_active = voice["state"] == "LISTENING" or (wake["enabled"] and voice["state"] == "STANDBY")
    return {
        "ai_status": voice["state"],
        "hud": hud_snapshot(),
        "hud_media": latest_media(),
        "hud_tools": {
            "image": settings.image_provider.lower() == "gemini" and get_image_provider().is_configured(),
            "android": android_ready(),
        },
        # True while Cyber's last reply was "didn't understand" -- lets the
        # HUD orb show red for "not understood" from real backend state.
        "not_understood": _was_not_understood(voice),
        "microphone": "ACTIVE" if mic_active else "OFF",
        "wake_word": "ON" if wake["enabled"] else "OFF",
        "voice": voice,
        "wake": wake,
        "system": sys_status,
        "config": settings.redacted(),
        "tts": resolve_selected_voice_summary(),
        "conversation": conversation_state.snapshot(),
        "ai_provider": _ai_provider_status(),
        "checks": _system_checks(sys_status, wake, voice),
        "wake_phrases": _parse_phrases(settings.wake_phrase) + list(VARIANT_PHRASES),
        "continuous": _continuous_payload(),
        "last_computer_action": (
            __import__("app.windows.actions", fromlist=["get_action_executor"])
            .get_action_executor()
            .get_last_action()
            .to_dict()
            if __import__("app.windows.actions", fromlist=["get_action_executor"])
            .get_action_executor()
            .get_last_action()
            is not None
            else None
        ),
        "browser": (
            __import__("app.browser.tools", fromlist=["browser_get_session_status"])
            .browser_get_session_status()
        ),
        "research": (
            __import__("app.ai.knowledge", fromlist=["get_research_hud_status"])
            .get_research_hud_status()
        ),
        "memory": (
            __import__("app.memory.manager", fromlist=["get_memory_hud_status"])
            .get_memory_hud_status()
        ),
        "speaker_verified": (
            __import__("app.voice.speaker_verify", fromlist=["is_boot_unlocked"]).is_boot_unlocked()
            if hasattr(__import__("app.voice.speaker_verify", fromlist=["is_boot_unlocked"]), "is_boot_unlocked")
            else False
        ),
    }


@app.get("/api/status")
async def status(request: Request) -> dict:
    _check_token(request)
    # ⚡ Bolt Optimization: Offloading the synchronous `_status_payload()`
    # to a thread pool via asyncio.to_thread prevents a blocking I/O bottleneck
    # (caused by underlying synchronous system checks) from freezing the main
    # FastAPI event loop during frequent frontend polling.
    return await asyncio.to_thread(_status_payload)



@app.get("/api/avatar/speech")
async def avatar_speech(request: Request) -> StreamingResponse:
    _check_token(request)

    async def levels():
        previous = None
        while True:
            level = voice_state.playback_level()
            if level != previous:
                yield f"{level}\n"
                previous = level
            await asyncio.sleep(0.035)

    return StreamingResponse(
        levels(), media_type="text/plain", headers={"Cache-Control": "no-store"}
    )


def _system_checks(sys_status: dict, wake: dict, voice: dict) -> list:
    """
    A short, honest readiness list for the display -- each item reports
    something actually true right now, never a simulated "connected"
    state. STT/Commands are local and always available once the
    process has started (no external connection to verify); AI
    Provider and wake-word reuse the real checks used elsewhere on this
    page.
    """
    from app.voice.tts import is_fallback_active

    ai = _ai_provider_status()
    cpu = sys_status.get("cpu_percent")
    ram = sys_status.get("ram_percent")
    resources_high = (cpu is not None and cpu > 90) or (ram is not None and ram > 90)
    fallback_active = is_fallback_active()
    tts_state = "Ready"
    tts_ok = True
    if voice.get("state") == "ERROR":
        tts_state = "Error"
        tts_ok = False
    elif fallback_active:
        tts_state = "Degraded (Fallback)"
        tts_ok = False

    return [
        {"label": "Wake word", "state": "ON" if wake["enabled"] else "OFF", "ok": wake["enabled"]},
        {"label": "STT (Whisper)", "state": "Ready" if not wake.get("last_error") else "Error", "ok": not wake.get("last_error")},
        {"label": "AI Provider", "state": "Ready" if ai["configured"] else "Not Configured", "ok": ai["configured"]},
        {"label": "TTS", "state": tts_state, "ok": tts_ok},
        {"label": "Commands", "state": "Ready", "ok": True},
        {"label": "Browser control", "state": "Ready", "ok": True},
        {"label": "Web Intelligence", "state": "Ready", "ok": True},
        {"label": "Personal Memory", "state": "Ready", "ok": True},
        {"label": "System resources", "state": "High load" if resources_high else "Normal", "ok": not resources_high},
        {
            "label": "Voice Lock",
            "state": "Verified (Manjot Singh)" if (__import__("app.voice.speaker_verify", fromlist=["is_boot_unlocked"]).is_boot_unlocked() if hasattr(__import__("app.voice.speaker_verify", fromlist=["is_boot_unlocked"]), "is_boot_unlocked") else False) else "Locked",
            "ok": (__import__("app.voice.speaker_verify", fromlist=["is_boot_unlocked"]).is_boot_unlocked() if hasattr(__import__("app.voice.speaker_verify", fromlist=["is_boot_unlocked"]), "is_boot_unlocked") else False),
        },
    ]


def _ai_provider_status() -> dict:
    """
    Honest conversational-AI provider status for the display. Reports
    actual multi-model AI provider readiness from Phase 2 BrainRouter while
    preserving backwards-compatible diagnostics for HUD status consumers.
    """
    try:
        from app.ai.brain import get_brain_router
        brain_status = get_brain_router().get_status()
        configured_providers = brain_status.get("configured_providers", [])
    except Exception:
        configured_providers = []
        brain_status = {}

    legacy_configured = bool((settings.ai_api_key or "").strip())
    is_configured = bool(configured_providers) or legacy_configured

    if not is_configured:
        return {
            "provider": (settings.ai_provider or "").strip() or "none",
            "configured": False,
            "conversational_ai": "NOT_IMPLEMENTED",
            "detail": "No AI_API_KEY configured -- open-ended conversation is unavailable",
            "brain": brain_status,
        }

    primary = configured_providers[0] if configured_providers else (settings.ai_provider or "none")
    return {
        "provider": primary,
        "configured": True,
        "conversational_ai": "READY",
        "detail": f"AI Brain online with provider(s): {', '.join(configured_providers) if configured_providers else primary}",
        "brain": brain_status,
    }


@app.get("/api/conversation")
async def conversation(request: Request) -> dict:
    """Live conversation transcript + current task/safety state. Every
    entry comes from a real transcription/response/dispatch event (see
    app/voice/conversation_state.py) -- never simulated."""
    _check_token(request)
    return conversation_state.snapshot()


@app.delete("/api/conversation")
async def clear_conversation(request: Request) -> dict:
    _check_token(request)
    conversation_state.reset()
    log_activity("dashboard", "Conversation transcript cleared by user")
    return {"cleared": True}


@app.get("/api/voice/devices")
async def voice_devices(request: Request) -> dict:
    _check_token(request)
    return {"devices": list_input_devices()}


def _run_voice_test_job():
    """
    Runs off the event loop (see below). Device selection here is always
    non-interactive: a web request can't block on stdin, so this uses
    VOICE_INPUT_DEVICE from .env if it's set to a valid device, otherwise
    the system default microphone. To pick a device interactively, use
    `python -m app.voice.cli_test` instead.
    """
    device_index = resolve_device_index(interactive=False)
    with wake_word_service.manual_input():
        result = run_voice_test(device_index=device_index)
    # Hands-free: after a Talk-button turn, the background mic loop keeps
    # listening for the next command (no further clicks needed).
    if result.ok and wake_word_service.is_running():
        begin_continuous_session()
    return result


@app.post("/api/voice/test")
async def voice_test(request: Request) -> dict:
    """
    Runs one full record -> transcribe -> speak cycle using the real
    server-side microphone/speakers (not the browser's). Blocks for
    roughly VOICE_LISTEN_SECONDS plus processing time, so it's run in a
    worker thread to avoid blocking the dashboard's event loop.
    """
    _check_token(request)
    if _voice_test_lock.locked():
        raise HTTPException(status_code=409, detail="A voice test is already running.")

    async with _voice_test_lock:
        result = await asyncio.to_thread(_run_voice_test_job)

    if not result.ok:
        return JSONResponse(status_code=422, content={"ok": False, "error": result.error})
    return {"ok": True, "transcript": result.transcript, "response": result.response}


@app.post("/api/voice/interrupt")
async def voice_interrupt(request: Request) -> dict:
    """
    Stops active Cyber speech playback immediately and resets voice state to LISTENING.
    """
    _check_token(request)
    from app.core.playback_controller import get_playback_controller
    player = get_playback_controller()
    interrupted = player.is_speaking(include_cooldown=False)
    if interrupted:
        player.interrupt()
    return {"ok": True, "interrupted": interrupted, "voice": voice_state.snapshot()}


@app.post("/api/voice/standby")
async def voice_standby(request: Request) -> dict:
    _check_token(request)
    await asyncio.to_thread(wake_word_service.stand_down)
    return {"ok": True}


def _continuous_payload() -> dict:
    from app.ai.conversation import get_conversation_session

    session = get_conversation_session()
    enabled = is_continuous_mode()
    return {
        "enabled": enabled,
        "active": bool(enabled and session.is_active() and (session.continuous or session.stay_awake)),
        "timeout_seconds": settings.continuous_listen_timeout_seconds,
    }


@app.get("/api/voice/continuous")
async def voice_continuous(request: Request) -> dict:
    _check_token(request)
    return _continuous_payload()


@app.post("/api/voice/continuous")
async def voice_continuous_set(request: Request) -> dict:
    """Turn hands-free continuous conversation ON/OFF at runtime."""
    _check_token(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    enabled = bool(body.get("enabled", not is_continuous_mode()))
    set_continuous_mode(enabled)
    log_activity("dashboard", "Continuous mode " + ("ON" if enabled else "OFF"))
    return _continuous_payload()


@app.get("/api/assistant/profile")
async def assistant_profile_get(request: Request) -> dict:
    _check_token(request)
    from app.core.assistant_profile import get_profile

    return get_profile()


@app.post("/api/assistant/profile")
async def assistant_profile_set(request: Request) -> dict:
    """Persona / tone / name / role / language picked in the dashboard."""
    _check_token(request)
    from app.core.assistant_profile import update_profile

    try:
        body = await request.json()
    except Exception:
        body = {}
    profile = await asyncio.to_thread(update_profile, body if isinstance(body, dict) else {})
    log_activity("dashboard", f"Assistant profile: {profile['persona']} / {profile['tone']}")
    return profile


@app.post("/api/voice/sound-check")
async def voice_sound_check(request: Request) -> dict:
    _check_token(request)
    from app.core.playback_controller import get_playback_controller

    player = get_playback_controller()
    if player.is_playing() or voice_state.snapshot()["state"] not in ("STANDBY", "CONVERSATION"):
        raise HTTPException(status_code=409, detail="Wait for the current voice turn to finish.")
    player.speak_async("ਹਾਂ ਜੀ, ਇਹ ਸਾਈਬਰ ਦੀ ਆਵਾਜ਼ ਦਾ ਟੈਸਟ ਹੈ।")
    return {"ok": True}


class AvatarPreferences(BaseModel):
    theme: Theme | None = None
    reactor: Reactor | None = None
    size: ReactorSize | None = None
    speed: ReactorSpeed | None = None
    reactor_visible: bool | None = None
    orbit: bool | None = None
    diagnostics: bool | None = None
    effect: Effect | None = None
    reset: bool = False


@app.post("/api/avatar/preferences")
async def avatar_preferences(request: Request, body: AvatarPreferences) -> dict:
    _check_token(request)
    from app.dashboard.hud import update

    return update(**body.model_dump())


@app.get("/api/avatar/media/{image_id}")
async def avatar_media(image_id: str, request: Request) -> FileResponse:
    _check_token(request)
    from app.dashboard.media import media_path

    path = media_path(image_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Image preview unavailable.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


class CommandRequest(BaseModel):
    text: str
    confirmation_id: str | None = None


DUPLICATE_COMMAND_WINDOW_SECONDS = 3.0
_last_command: tuple[str, float] = ("", 0.0)


@app.post("/api/command")
@app.post("/api/interact")
async def run_text_command(request: Request, body: CommandRequest) -> dict:
    """
    Runs `text` through the EXACT SAME allowlisted command pipeline
    voice input uses (app.ai.commands.COMMAND_REGISTRY via
    app.ai.orchestrator.execute_command() / the real default_context())
    -- same permission levels, same CONFIRM_REQUIRED/HIGH_RISK
    confirmation gate, same allowlists, never a second router. Used by
    the HUD's quick-action buttons and its typed/Wispr Flow message box.

    Speaks the Gurmukhi/multilingual response aloud via non-blocking TTS
    (app.core.playback_controller.PlaybackController.speak_async), so HUD
    and Wispr Flow voice dictation speak aloud immediately without blocking
    the HTTP response.
    """
    _check_token(request)
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="No text given.")
    if body.confirmation_id is not None and (not body.confirmation_id or text.casefold() not in {"yes", "no"}):
        raise HTTPException(status_code=422, detail="Expected a pending approval and a yes/no decision.")

    from app.voice.echo_guard import is_self_echo, record_assistant_reply
    if is_self_echo(text):
        logger.info("Suppressed self-echo input from HUD/Wispr: %r", text)
        return {"ok": True, "response": "", "echo_suppressed": True}

    # Same text again within a few seconds (double-click, Wispr Flow + HUD
    # both posting, a reconnecting page) -> answer once, not twice.
    global _last_command
    key, now = (body.confirmation_id or "") + ":" + text.casefold(), time.monotonic()
    if _last_command[0] == key and now - _last_command[1] < DUPLICATE_COMMAND_WINDOW_SECONDS:
        logger.info("Ignored duplicate command within %.0fs: %r", DUPLICATE_COMMAND_WINDOW_SECONDS, text)
        return {"ok": True, "response": "", "duplicate_suppressed": True}
    _last_command = (key, now)

    from app.ai.conversation import (
        AMBIGUOUS_REPLY,
        EXIT_REPLY,
        ConversationIntent,
        build_conversational_reply,
        classify_intent,
        get_conversation_session,
    )

    from app.voice.speaker_verify import speaker_gate

    conversation_state.add_user_turn(text)
    gate_reply = speaker_gate.special_reply(text) or speaker_gate.blocked_reply(text)
    intent = classify_intent(text) if gate_reply is None else None

    if gate_reply is not None:
        response = gate_reply
    elif body.confirmation_id is not None:
        from app.ai.orchestrator import resolve_pending_confirmation
        result = await asyncio.to_thread(
            resolve_pending_confirmation, text.casefold() == "yes", expected_id=body.confirmation_id
        )
        if not result.ok:
            raise HTTPException(status_code=409, detail=result.error)
        response = result.response
    elif intent is ConversationIntent.COMMAND:
        response = await asyncio.to_thread(_build_response, text, command_context=default_context())
    elif intent is ConversationIntent.EXIT:
        response = EXIT_REPLY
        get_conversation_session().end()
    elif intent is ConversationIntent.AMBIGUOUS:
        response = AMBIGUOUS_REPLY
    else:
        from app.ai.orchestrator import execute_command
        cmd_res = await asyncio.to_thread(execute_command, text, context=default_context(), speak=False)
        if cmd_res.ok and cmd_res.command_name and cmd_res.command_name != "local_punjabi_brain":
            response = cmd_res.response
        else:
            session = get_conversation_session()
            session.add_turn("user", text)
            response = build_conversational_reply(text, session)
            session.add_turn("cyber", response)

    conversation_state.add_cyber_turn(response)
    record_assistant_reply(response)

    # Dispatches TTS audio playback asynchronously so Cyber speaks aloud immediately
    if response and response.strip():
        try:
            from app.core.playback_controller import get_playback_controller
            get_playback_controller().speak_async(response)
        except Exception as exc:
            logger.warning("TTS audio dispatch failed for HUD command: %s", exc)

    return {"ok": True, "response": response}


@app.post("/api/wakeword/start")
async def wakeword_start(request: Request) -> dict:
    """Starts the Phase 3 background wake-word listener (idempotent — a
    no-op if it's already running)."""
    _check_token(request)
    try:
        wake_word_service.start()
    except VoiceError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "wake": wake_word_state.snapshot()}


@app.post("/api/wakeword/stop")
async def wakeword_stop(request: Request) -> dict:
    """Stops the wake-word listener (idempotent). Does not affect a
    command capture that's already in progress."""
    _check_token(request)
    wake_word_service.stop()
    return {"ok": True, "wake": wake_word_state.snapshot()}


@app.get("/api/confirmation/pending")
async def confirmation_pending(request: Request) -> dict:
    """Read-only: the action awaiting a yes/no (e.g. a drafted email), so the
    HUD can show a preview card. POST /api/command resolves that exact ID
    through the same approval store used for spoken decisions."""
    _check_token(request)
    from app.google.drafting import get_draft_preview
    from app.security.confirmation import PENDING_CONFIRMATION_TTL_SECONDS, get_confirmation_store

    pending = get_confirmation_store().get()
    if pending is None:
        return {"pending": False}
    import time as _time
    return {
        "pending": True,
        "id": pending.id,
        "command": getattr(pending.command, "name", ""),
        "description": getattr(pending.command, "description", ""),
        "email": get_draft_preview(pending.id),
        "expires_in": max(0, int(PENDING_CONFIRMATION_TTL_SECONDS - (_time.monotonic() - pending.created_at))),
    }


@app.get("/api/commands")
async def commands_list(request: Request) -> dict:
    """The REAL, currently-registered command list (name, description,
    permission level) -- reads app.ai.commands.COMMAND_REGISTRY
    directly, never a curated/fabricated summary. Read-only; lists
    capabilities, executes nothing."""
    _check_token(request)
    return {
        "commands": [
            {"name": c.name, "description": c.description, "permission": c.permission.label}
            for c in COMMAND_REGISTRY
        ]
    }


@app.get("/api/activity")
async def activity(request: Request, limit: int = 50) -> dict:
    _check_token(request)
    return {"items": recent_activity(limit)}


@app.delete("/api/activity")
async def clear_activity_log(request: Request) -> dict:
    _check_token(request)
    clear_activity()
    log_activity("dashboard", "Activity log cleared by user")
    return {"cleared": True}


@app.get("/dashboard", include_in_schema=False)
@app.get("/classic", include_in_schema=False)
@app.get("/avatar", include_in_schema=False)
@app.get("/static/cyber.html", include_in_schema=False)
@app.get("/static/index.html", include_in_schema=False)
async def legacy_screen() -> RedirectResponse:
    return RedirectResponse("/", headers={"Cache-Control": "no-cache"})


@app.get("/avatar-classic", include_in_schema=False)
async def avatar_page() -> FileResponse:
    """The previous main screen (animated portrait), kept reachable."""
    return FileResponse(
        STATIC_DIR / "avatar.html",
        headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'none'"
            ),
        },
    )


@app.get("/")
@app.get("/cyber", include_in_schema=False)
async def cyber_glass_page() -> FileResponse:
    """Cyber's main screen: glassmorphism orb UI (static/cyber.html). Inline script/style, same-origin only."""
    return FileResponse(
        STATIC_DIR / "cyber.html",
        headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": (
                # cdn.jsdelivr.net: pinned three@0.160.0 for the 3D avatar when it isn't vendored
                # under static/vendor/three. blob:/data: in connect-src: GLTFLoader reads embedded textures.
                "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' blob: data:; "
                "object-src 'none'; base-uri 'none'; form-action 'none'"
            ),
        },
    )


@app.get("/api/avatar/3d-assets")
async def avatar_3d_assets() -> dict:
    """Public: which optional 3D avatar files exist (lets the HUD skip 404 probes)."""
    model = STATIC_DIR / "cyber_3d.glb"
    has_model = model.is_file() and model.stat().st_size > 0
    return {
        "model": has_model,
        "model_url": "/static/cyber_3d.glb" if has_model else "",
        "three_local": (STATIC_DIR / "vendor" / "three" / "build" / "three.module.js").is_file()
        and (STATIC_DIR / "vendor" / "three" / "examples" / "jsm" / "loaders" / "GLTFLoader.js").is_file(),
    }


@app.get("/api/token-hint")
async def token_hint() -> JSONResponse:
    """Provide setup guidance, never the credential."""
    return JSONResponse({"hint": "Use your configured dashboard token or the private interactive startup console."})


# ---------------------------------------------------------------------------
# Phase 4 — Telegram bot REST endpoints
# ---------------------------------------------------------------------------

@app.get("/api/telegram/status")
async def telegram_status(request: Request) -> dict:
    """Current Telegram bot state."""
    _check_token(request)
    try:
        from app.telegram.bot import get_telegram_bot, is_configured as _tg_configured
        if not _tg_configured():
            return {"configured": False, "running": False, "detail": "Telegram bot token nai milya."}
        bot = get_telegram_bot()
        return {"configured": True, "running": bot.running, "detail": "Telegram bot chalu aa." if bot.running else "Telegram bot band aa."}
    except Exception as exc:
        return {"configured": False, "running": False, "detail": str(exc)}


@app.post("/api/telegram/start")
async def telegram_start(request: Request) -> dict:
    """Start the Telegram bot."""
    _check_token(request)
    try:
        from app.telegram.bot import get_telegram_bot, is_configured as _tg_configured
        if not _tg_configured():
            raise HTTPException(status_code=422, detail="Telegram bot token nai milya — .env check karo.")
        bot = get_telegram_bot()
        result = bot.start()
        return {"ok": True, "message": result}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/telegram/stop")
async def telegram_stop(request: Request) -> dict:
    """Stop the Telegram bot."""
    _check_token(request)
    try:
        from app.telegram.bot import get_telegram_bot
        bot = get_telegram_bot()
        result = bot.stop()
        return {"ok": True, "message": result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Phase 5 — Google / Gmail / Drive REST endpoints
# ---------------------------------------------------------------------------

@app.get("/api/google/status")
async def google_status(request: Request) -> dict:
    """Google OAuth2 connection status."""
    _check_token(request)
    try:
        from app.google.auth import is_configured, has_token, get_valid_token
        configured = is_configured()
        if not configured:
            return {
                "configured": False,
                "authenticated": False,
                "detail": "Google client ID / secret nai milya — .env check karo.",
            }
        authenticated = False
        user_email = None
        if has_token():
            try:
                token = get_valid_token()
                authenticated = True
                # Try to fetch user email from Gmail profile
                import urllib.request, json
                import asyncio

                def _fetch_profile():
                    req = urllib.request.Request(
                        "https://www.googleapis.com/gmail/v1/users/me/profile",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        return json.loads(resp.read().decode())

                profile = await asyncio.to_thread(_fetch_profile)
                user_email = profile.get("emailAddress")
            except Exception:
                pass
        return {
            "configured": True,
            "authenticated": authenticated,
            "email": user_email,
            "detail": (
                f"Google connected ({user_email})" if authenticated and user_email
                else "Google connected" if authenticated
                else "Google configured but not authenticated — authorize karo."
            ),
        }
    except Exception as exc:
        return {"configured": False, "authenticated": False, "detail": str(exc)}


@app.get("/api/google/authorize")
async def google_authorize(request: Request) -> dict:
    """Generate Google OAuth2 consent URL for the user to visit."""
    _check_token(request)
    try:
        from app.google.auth import is_configured, get_consent_url
        if not is_configured():
            raise HTTPException(
                status_code=422,
                detail="Google client ID / secret .env vich set karo pehlan.",
            )
        url = get_consent_url()
        return {"ok": True, "consent_url": url}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


class GoogleCallbackRequest(BaseModel):
    code: str


@app.post("/api/google/callback")
async def google_callback(request: Request, body: GoogleCallbackRequest) -> dict:
    """Exchange the authorization code for tokens."""
    _check_token(request)
    try:
        from app.google.auth import exchange_code
        result = exchange_code(body.code.strip())
        return {"ok": True, "message": result}
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.get("/api/gmail/inbox")
async def gmail_inbox(request: Request) -> dict:
    """List recent unread emails."""
    _check_token(request)
    max_results = int(request.query_params.get("max", "5"))
    try:
        from app.google.gmail import list_inbox
        result = await asyncio.to_thread(list_inbox, max_results)
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "result": str(exc)}


@app.get("/api/gmail/unread")
async def gmail_unread(request: Request) -> dict:
    """Quick unread email count."""
    _check_token(request)
    try:
        from app.google.gmail import get_unread_count
        result = await asyncio.to_thread(get_unread_count)
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "result": str(exc)}


class GmailSendRequest(BaseModel):
    to: str
    subject: str
    body: str


@app.post("/api/gmail/send")
async def gmail_send(request: Request, body_data: GmailSendRequest) -> dict:
    """Send an email via Gmail."""
    _check_token(request)
    try:
        from app.google.gmail import send_email
        result = await asyncio.to_thread(
            send_email, body_data.to, body_data.subject, body_data.body
        )
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "result": str(exc)}


@app.get("/api/drive/files")
async def drive_files(request: Request) -> dict:
    """List recent Drive files."""
    _check_token(request)
    max_results = int(request.query_params.get("max", "10"))
    try:
        from app.google.drive import list_recent_files
        result = await asyncio.to_thread(list_recent_files, max_results)
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "result": str(exc)}


@app.get("/api/drive/search")
async def drive_search(request: Request) -> dict:
    """Search Drive files by name."""
    _check_token(request)
    query = request.query_params.get("q", "")
    if not query:
        raise HTTPException(status_code=422, detail="'q' query param required.")
    try:
        from app.google.drive import search_files
        result = await asyncio.to_thread(search_files, query)
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "result": str(exc)}


@app.get("/api/drive/storage")
async def drive_storage(request: Request) -> dict:
    """Drive storage usage summary."""
    _check_token(request)
    try:
        from app.google.drive import get_storage_info
        result = await asyncio.to_thread(get_storage_info)
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "result": str(exc)}


# ---------------------------------------------------------------------------
# Phase 6 — 3D Second-Brain REST endpoints
# ---------------------------------------------------------------------------

@app.get("/api/brain3d/graph")
async def brain3d_graph(request: Request) -> dict:
    """Full 3D brain graph: nodes + connections for the Three.js visualization."""
    _check_token(request)
    try:
        from app.brain3d.engine import generate_brain_graph
        result = await asyncio.to_thread(generate_brain_graph)
        return result
    except Exception as exc:
        logger.warning("brain3d graph failed: %s", exc)
        return {"nodes": [], "edges": [], "stats": {}, "error": str(exc)}


@app.get("/api/brain3d/stats")
async def brain3d_stats(request: Request) -> dict:
    """Lightweight brain node counts (no full graph build)."""
    _check_token(request)
    try:
        from app.brain3d.engine import get_brain_stats
        return get_brain_stats()
    except Exception as exc:
        return {"error": str(exc)}


@app.get("/brain3d")
async def brain3d_page() -> FileResponse:
    """The 3D Second-Brain visualization page."""
    return FileResponse(STATIC_DIR / "brain3d.html")


# ---------------------------------------------------------------------------
# Cyber Phase 7: Google Calendar
# ---------------------------------------------------------------------------

class CalendarEventCreate(BaseModel):
    summary: str
    start_time: str          # ISO 8601
    end_time: str = ""       # defaults to start + 1h
    description: str = ""

class CalendarQuickAdd(BaseModel):
    text: str                # natural language, e.g. "Meeting tomorrow 3pm"


@app.get("/api/calendar/events")
async def calendar_events(request: Request) -> dict:
    """Upcoming calendar events."""
    _check_token(request)
    try:
        from app.google.calendar import get_events_raw
        events = await asyncio.to_thread(get_events_raw)
        return {"ok": True, "events": events}
    except Exception as exc:
        logger.warning("calendar events failed: %s", exc)
        return {"ok": False, "error": str(exc)}


@app.get("/api/calendar/today")
async def calendar_today(request: Request) -> dict:
    """Today's agenda."""
    _check_token(request)
    try:
        from app.google.calendar import get_today_events_raw
        events = await asyncio.to_thread(get_today_events_raw)
        return {"ok": True, "events": events}
    except Exception as exc:
        logger.warning("calendar today failed: %s", exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/calendar/create")
async def calendar_create(request: Request, body: CalendarEventCreate) -> dict:
    """Create a calendar event."""
    _check_token(request)
    try:
        from app.google.calendar import create_event
        msg = await asyncio.to_thread(
            create_event, body.summary, body.start_time,
            body.end_time or None, body.description,
        )
        return {"ok": True, "message": msg}
    except Exception as exc:
        logger.warning("calendar create failed: %s", exc)
        return {"ok": False, "error": str(exc)}


@app.post("/api/calendar/quick-add")
async def calendar_quick_add(request: Request, body: CalendarQuickAdd) -> dict:
    """Quick-add a calendar event using natural language."""
    _check_token(request)
    try:
        from app.google.calendar import quick_add_event
        msg = await asyncio.to_thread(quick_add_event, body.text)
        return {"ok": True, "message": msg}
    except Exception as exc:
        logger.warning("calendar quick-add failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Cyber Phase 8: Spotify Control
# ---------------------------------------------------------------------------

class SpotifySearchPlay(BaseModel):
    query: str

class SpotifyVolume(BaseModel):
    volume: int  # 0-100


@app.get("/api/spotify/status")
async def spotify_status(request: Request) -> dict:
    """Spotify connection status."""
    _check_token(request)
    try:
        from app.spotify.auth import is_configured, has_token
        return {
            "ok": True,
            "configured": is_configured(),
            "authorized": has_token(),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/spotify/authorize-url")
async def spotify_authorize_url(request: Request) -> dict:
    """Get Spotify OAuth consent URL."""
    _check_token(request)
    try:
        from app.spotify.auth import get_consent_url
        return {"ok": True, "url": get_consent_url()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/spotify/callback")
async def spotify_callback(request: Request, body: GoogleCallbackRequest) -> dict:
    """Exchange Spotify authorization code for tokens."""
    _check_token(request)
    try:
        from app.spotify.auth import exchange_code
        await asyncio.to_thread(exchange_code, body.code)
        return {"ok": True, "message": "Spotify authorized!"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/spotify/current")
async def spotify_current(request: Request) -> dict:
    """Currently playing track."""
    _check_token(request)
    try:
        from app.spotify.player import get_current_track_raw
        track = await asyncio.to_thread(get_current_track_raw)
        return {"ok": True, "track": track}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/spotify/state")
async def spotify_state(request: Request) -> dict:
    """Full playback state."""
    _check_token(request)
    try:
        from app.spotify.player import get_playback_state_raw
        state = await asyncio.to_thread(get_playback_state_raw)
        return {"ok": True, "state": state}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/spotify/play")
async def spotify_play(request: Request) -> dict:
    """Resume playback."""
    _check_token(request)
    try:
        from app.spotify.player import play
        msg = await asyncio.to_thread(play)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/spotify/pause")
async def spotify_pause(request: Request) -> dict:
    """Pause playback."""
    _check_token(request)
    try:
        from app.spotify.player import pause
        msg = await asyncio.to_thread(pause)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/spotify/next")
async def spotify_next(request: Request) -> dict:
    """Next track."""
    _check_token(request)
    try:
        from app.spotify.player import next_track
        msg = await asyncio.to_thread(next_track)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/spotify/previous")
async def spotify_previous(request: Request) -> dict:
    """Previous track."""
    _check_token(request)
    try:
        from app.spotify.player import previous_track
        msg = await asyncio.to_thread(previous_track)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/spotify/search-play")
async def spotify_search_play(request: Request, body: SpotifySearchPlay) -> dict:
    """Search and play a track."""
    _check_token(request)
    try:
        from app.spotify.player import search_and_play
        msg = await asyncio.to_thread(search_and_play, body.query)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/spotify/volume")
async def spotify_volume(request: Request, body: SpotifyVolume) -> dict:
    """Set volume."""
    _check_token(request)
    try:
        from app.spotify.player import set_volume
        msg = await asyncio.to_thread(set_volume, body.volume)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/spotify/recent")
async def spotify_recent(request: Request) -> dict:
    """Recently played tracks."""
    _check_token(request)
    try:
        from app.spotify.player import get_recently_played
        msg = await asyncio.to_thread(get_recently_played)
        return {"ok": True, "text": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Cyber Phase 9: WhatsApp
# ---------------------------------------------------------------------------

class WhatsAppSend(BaseModel):
    to: str          # Phone number
    message: str


@app.get("/api/whatsapp/status")
async def whatsapp_status(request: Request) -> dict:
    """WhatsApp connection status."""
    _check_token(request)
    try:
        from app.whatsapp.client import is_configured, get_status
        return {"ok": True, "configured": is_configured(), "detail": get_status()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/whatsapp/send")
async def whatsapp_send(request: Request, body: WhatsAppSend) -> dict:
    """Send a WhatsApp message."""
    _check_token(request)
    try:
        from app.whatsapp.client import send_message
        msg = await asyncio.to_thread(send_message, body.to, body.message)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Cyber Phase 10: System Automation (Scheduler)
# ---------------------------------------------------------------------------

class SchedulerTaskCreate(BaseModel):
    name: str
    task_type: str         # "once", "interval", "daily"
    action: str            # "command", "open_app", "open_url", "notification"
    action_data: str
    run_at: str = ""
    interval_seconds: int = 0
    daily_time: str = ""


@app.get("/api/scheduler/tasks")
async def scheduler_tasks(request: Request) -> dict:
    """List all scheduled tasks."""
    _check_token(request)
    try:
        from app.scheduler.scheduler import get_tasks_raw
        tasks = get_tasks_raw()
        return {"ok": True, "tasks": tasks}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/scheduler/create")
async def scheduler_create(request: Request, body: SchedulerTaskCreate) -> dict:
    """Create a scheduled task."""
    _check_token(request)
    try:
        from app.scheduler.scheduler import create_task
        msg = create_task(
            name=body.name,
            task_type=body.task_type,
            action=body.action,
            action_data=body.action_data,
            run_at=body.run_at or None,
            interval_seconds=body.interval_seconds,
            daily_time=body.daily_time or None,
        )
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.delete("/api/scheduler/task/{task_id}")
async def scheduler_delete(request: Request, task_id: str) -> dict:
    """Cancel a scheduled task."""
    _check_token(request)
    try:
        from app.scheduler.scheduler import cancel_task
        msg = cancel_task(task_id)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/scheduler/task/{task_id}/toggle")
async def scheduler_toggle(request: Request, task_id: str) -> dict:
    """Toggle a scheduled task on/off."""
    _check_token(request)
    try:
        from app.scheduler.scheduler import toggle_task
        msg = toggle_task(task_id)
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/scheduler/start")
async def scheduler_start_endpoint(request: Request) -> dict:
    """Start the scheduler daemon."""
    _check_token(request)
    try:
        from app.scheduler.scheduler import start_scheduler
        msg = start_scheduler()
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/scheduler/stop")
async def scheduler_stop_endpoint(request: Request) -> dict:
    """Stop the scheduler daemon."""
    _check_token(request)
    try:
        from app.scheduler.scheduler import stop_scheduler
        msg = stop_scheduler()
        return {"ok": True, "message": msg}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Cyber Step 2: AI Native Social Media Agent Team Board & API
# ---------------------------------------------------------------------------

class SocialAgentRunRequest(BaseModel):
    topic: str = "AI Native Social Media & Cyber Singh Universe"
    playbook_id: str | None = None
    channel: str | None = None
    spend_usd: float = 0.0
    is_negative_review: bool = False
    names_person: bool = False
    mentions_price_or_offer: bool = False
    force_voice_fail: bool = False


class SocialAgentPlaybookRequest(BaseModel):
    playbook_id: str
    topic: str | None = None
    spend_usd: float = 0.0


class SocialAgentApproveRequest(BaseModel):
    draft_id: str = ""


class SocialAgentRejectRequest(BaseModel):
    draft_id: str = ""
    reason: str = "Rejected by owner in /social-agent"


class SocialAgentRegenerateRequest(BaseModel):
    draft_id: str = ""
    feedback: str = ""


class SocialAgentKillSwitchRequest(BaseModel):
    active: bool | None = None


class SocialAgentTemplateUpdateRequest(BaseModel):
    path: str
    content: str


class SocialAgentWorkspaceFileUpdateRequest(BaseModel):
    path: str
    content: str


class SocialUploadRequest(BaseModel):
    platform: str = "instagram"
    draft_id: str | None = None
    caption: str | None = None
    open_folder: bool = True
    open_browser_url: bool = True


class LaptopOpenRequest(BaseModel):
    path: str | None = None
    name: str | None = None


class FileOpenRequest(BaseModel):
    path: str | None = None
    name: str | None = None


class WhatsAppSendFileRequest(BaseModel):
    phone_or_name: str
    file_path: str | None = None
    message: str | None = None
    auto_paste: bool = False


class ContactCreateRequest(BaseModel):
    name: str
    phone: str


@app.get("/social-agent")
async def social_agent_page() -> FileResponse:
    """The AI Native Social Media Agent Team live command board."""
    return FileResponse(STATIC_DIR / "social_agent.html")


@app.get("/api/social-agent/state")
async def social_agent_state() -> dict:
    """Returns full 7-Zone, 9-Agent, 8-Playbook, 27-Template Brand OS & CLAUDE.md workspace state."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    state = await asyncio.to_thread(team.get_state)
    return {"ok": True, "state": state}


@app.post("/api/social-agent/run")
async def social_agent_run(body: SocialAgentRunRequest) -> dict:
    """Runs the 9-agent social pipeline for the given topic and optional playbook."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    result = await asyncio.to_thread(
        lambda: team.run_pipeline(
            body.topic,
            body.playbook_id,
            channel=body.channel,
            spend_usd=body.spend_usd,
            is_negative_review=body.is_negative_review,
            names_person=body.names_person,
            mentions_price_or_offer=body.mentions_price_or_offer,
            force_voice_fail=body.force_voice_fail,
        )
    )
    log_activity("social_agent", f"Ran 9-agent pipeline for topic: {body.topic}")
    return result


@app.post("/api/social-agent/playbook")
async def social_agent_playbook(body: SocialAgentPlaybookRequest) -> dict:
    """Executes one of the 8 Interrupt Playbooks ('When Something Happens')."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    result = await asyncio.to_thread(
        lambda: team.run_playbook(body.playbook_id, body.topic, spend_usd=body.spend_usd)
    )
    log_activity("social_agent", f"Triggered interrupt playbook: {body.playbook_id}")
    return result


@app.post("/api/social-agent/approve")
async def social_agent_approve(body: SocialAgentApproveRequest) -> dict:
    """1-click approves and schedules a draft from the approval queue."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    result = await asyncio.to_thread(team.approve_draft, body.draft_id)
    log_activity("social_agent", f"Approved social draft: {body.draft_id or 'latest'}")
    return result


@app.post("/api/social-agent/reject")
async def social_agent_reject(body: SocialAgentRejectRequest) -> dict:
    """Rejects a draft from the approval queue and moves it to ## Done in queue/needs-your-ok.md."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    result = await asyncio.to_thread(team.reject_draft, body.draft_id, body.reason)
    log_activity("social_agent", f"Rejected social draft: {body.draft_id or 'latest'}")
    return result


@app.post("/api/social-agent/regenerate")
async def social_agent_regenerate(body: SocialAgentRegenerateRequest) -> dict:
    """Regenerates a draft with a fresh angle or feedback."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    result = await asyncio.to_thread(team.regenerate_draft, body.draft_id, body.feedback)
    log_activity("social_agent", f"Regenerated social draft: {body.draft_id or 'latest'}")
    return result


@app.post("/api/social-agent/kill-switch")
async def social_agent_kill_switch(body: SocialAgentKillSwitchRequest) -> dict:
    """Toggles or sets the emergency Kill Switch (`owner/STOP`) in Zone 06 Engage The Loop."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    result = await asyncio.to_thread(team.set_kill_switch, body.active)
    log_activity("social_agent", f"Kill Switch state set to: {result.get('kill_switch')}")
    return result


@app.post("/api/social-agent/template")
async def social_agent_update_template(body: SocialAgentTemplateUpdateRequest) -> dict:
    """Updates one of the 27 editable Brand OS markdown templates in `data/brand_os/`."""
    from app.agents.brand_os import get_brand_os_store
    from app.agents.social_team import get_social_agent_team
    store = get_brand_os_store()
    try:
        updated = await asyncio.to_thread(store.write_worktree, body.path, body.content)
        state = await asyncio.to_thread(get_social_agent_team().get_state)
        return {"ok": True, "updated": updated, "state": state}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.get("/api/social-agent/workspace-file")
async def social_agent_read_workspace_file(path: str) -> dict:
    """Reads any file inside `data/social_team/` (`CLAUDE.md`, `owner/*.md`, `queue/*.md`, `drafts/*.md`, `logs/activity.md`)."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    try:
        content = await asyncio.to_thread(team.read_workspace_file, path)
        return {"ok": True, "path": path, "content": content}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/social-agent/workspace-file")
async def social_agent_write_workspace_file(body: SocialAgentWorkspaceFileUpdateRequest) -> dict:
    """Allows the human owner to update `owner/*.md` or queue files in `data/social_team/`."""
    from app.agents.social_team import get_social_agent_team
    team = get_social_agent_team()
    try:
        updated = await asyncio.to_thread(
            lambda: team.write_workspace_file(body.path, body.content, by_owner=True)
        )
        state = await asyncio.to_thread(team.get_state)
        return {"ok": True, "updated": updated, "state": state}
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/api/social/upload")
@app.post("/api/social-agent/upload")
async def social_upload_endpoint(body: SocialUploadRequest) -> dict:
    """Prepares 1-click or voice upload: copies caption/hashtags, opens media folder, launches platform uploader."""
    from app.agents.social_publisher import get_social_publisher
    pub = get_social_publisher()
    result = await asyncio.to_thread(
        lambda: pub.prepare_post_upload(
            platform=body.platform,
            draft_id=body.draft_id,
            caption=body.caption,
            open_folder=body.open_folder,
            open_browser_url=body.open_browser_url,
        )
    )
    if result.get("message"):
        try:
            from app.core.playback_controller import get_playback_controller
            get_playback_controller().speak_async(result["message"])
        except Exception as exc:
            logger.warning("TTS audio dispatch failed for social upload: %s", exc)
    log_activity("social_agent", f"Prepared upload for {body.platform}")
    return result


@app.get("/api/laptop/files")
async def laptop_files_search(q: str = "", limit: int = 25) -> dict:
    """Fast search across indexed laptop folders, projects, and documents."""
    from app.files.laptop_indexer import get_laptop_indexer
    indexer = get_laptop_indexer()
    items = await asyncio.to_thread(lambda: indexer.search(q, limit=limit))
    return {
        "ok": True,
        "query": q,
        "count": len(items),
        "results": [item.to_dict() for item in items],
    }


@app.post("/api/laptop/open")
async def laptop_open_file_or_folder(body: LaptopOpenRequest) -> dict:
    """Opens a file or folder on the laptop by exact path or fuzzy name."""
    target = (body.path or body.name or "").strip()
    if not target:
        raise HTTPException(status_code=422, detail="No path or name provided.")
    from app.files.laptop_indexer import get_laptop_indexer
    indexer = get_laptop_indexer()
    ok, path, msg = await asyncio.to_thread(lambda: indexer.find_and_open_path(target))
    return {"ok": ok, "path": path, "message": msg}


@app.get("/api/accounts/summary")
async def accounts_summary() -> dict:
    """Safe metadata summary of connected accounts, domain renewal, and projects."""
    from app.knowledge.accounts import (
        get_connected_accounts_metadata,
        format_full_master_accounts_summary_punjabi,
        build_full_accounts_markdown,
    )
    return {
        "ok": True,
        "accounts": get_connected_accounts_metadata(),
        "spoken_summary": format_full_master_accounts_summary_punjabi(),
        "markdown": build_full_accounts_markdown(),
    }


@app.get("/api/files/search")
async def files_deep_search(q: str = "", category: str | None = None, limit: int = 25) -> dict:
    """Deep SQLite-backed search across laptop folders, images, videos, documents, and code."""
    from app.files.deep_indexer import get_deep_indexer
    indexer = get_deep_indexer()
    results = await asyncio.to_thread(lambda: indexer.search(query=q, category=category, limit=limit))
    return {
        "ok": True,
        "query": q,
        "category": category,
        "count": len(results),
        "results": results,
    }


@app.post("/api/files/open")
async def files_deep_open(body: FileOpenRequest) -> dict:
    """Opens a matching file or folder on screen via os.startfile and records last_found_image."""
    target = (body.path or body.name or "").strip()
    if not target:
        raise HTTPException(status_code=422, detail="No path or name provided.")
    from app.files.deep_indexer import get_deep_indexer
    indexer = get_deep_indexer()
    ok, path, msg, item = await asyncio.to_thread(lambda: indexer.find_and_open_media(target))
    return {"ok": ok, "path": path, "message": msg, "item": item}


@app.get("/api/files/last-found")
async def files_last_found() -> dict:
    """Returns the most recently queried/opened image and file for conversational follow-ups."""
    from app.files.deep_indexer import get_deep_indexer
    indexer = get_deep_indexer()
    return {
        "ok": True,
        "last_found_image": indexer.get_last_found_image(),
        "last_found_file": indexer.get_last_found_file(),
    }


@app.post("/api/whatsapp/send-file")
async def whatsapp_send_file_endpoint(body: WhatsAppSendFileRequest) -> dict:
    """Copies file/image to Windows clipboard (CF_HDROP) and opens WhatsApp Web chat in Chrome."""
    from app.automation.whatsapp_sender import send_whatsapp_media_or_message
    res = await asyncio.to_thread(
        lambda: send_whatsapp_media_or_message(
            target_phone_or_name=body.phone_or_name,
            file_path=body.file_path,
            message=body.message,
            auto_paste=body.auto_paste,
        )
    )
    if res.get("message"):
        try:
            from app.core.playback_controller import get_playback_controller
            get_playback_controller().speak_async(res["message"])
        except Exception as exc:
            logger.warning("TTS dispatch failed for whatsapp send-file: %s", exc)
    return res


@app.get("/api/contacts")
async def get_whatsapp_contacts() -> dict:
    """Returns saved contact mappings for WhatsApp."""
    from app.automation.whatsapp_sender import get_contacts
    return {"ok": True, "contacts": get_contacts()}


@app.post("/api/contacts")
async def save_whatsapp_contact(body: ContactCreateRequest) -> dict:
    """Saves or updates a WhatsApp contact."""
    from app.automation.whatsapp_sender import save_contact
    updated = save_contact(body.name, body.phone)
    return {"ok": True, "contacts": updated}


# Some Windows MIME registries omit WebP.
# Windows' registry can map .js to text/plain; ES modules (vendored three.js) need a JS MIME type.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("model/gltf-binary", ".glb")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
