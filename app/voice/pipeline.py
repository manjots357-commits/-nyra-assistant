"""
The CYBER AI voice pipeline:

    microphone -> speech-to-text -> command execution -> text-to-speech

Phase 2 built the mic/STT/TTS plumbing with a fixed acknowledgement
standing in for real command understanding. Phase 4 replaces that fixed
acknowledgement with real (but strictly allowlisted) command parsing and
execution — see app/ai/commands.py for the registry and
app/ai/orchestrator.py for the transcript -> command dispatch. This file
itself is otherwise unchanged: same record -> transcribe -> respond ->
speak shape, same state transitions, same error handling.

Providers are passed in (dependency injection) so this module is fully
unit-testable without a microphone, an STT model, a TTS engine, or any
real command execution (`command_context`, e.g. app/ai/commands.py's
CommandContext, can be faked exactly like `stt_provider`/`tts_provider`).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.ai.orchestrator import execute_command
from app.core.config import settings
from app.core.database import log_activity
from app.core.logging_setup import get_logger
from app.voice.conversation_state import conversation_state
from app.voice.errors import VoiceError
from app.voice.microphone import record_audio
from app.voice.speaker_verify import speaker_gate
from app.voice.state import VoiceState, voice_state
from app.voice.stt import get_stt_provider
from app.voice.tts import get_tts_provider

logger = get_logger("voice.pipeline")


@dataclass
class VoiceTestResult:
    ok: bool
    transcript: str = ""
    response: str = ""
    error: str = ""


def _build_response(transcript: str, *, command_context=None) -> str:
    """
    Phase 4: transcript -> spoken response, via the allowlisted command
    registry (app.ai.commands / app.ai.orchestrator). Never raises — an
    empty transcript, an unrecognized command, or a command that fails
    to execute all come back as a plain, speakable string; the pipeline
    always has something safe to say.

    Also records what actually happened onto app.voice.conversation_state
    (purely for the display) -- which command really ran, whether it
    really succeeded, and whether it was refused/needs confirmation.
    That recording never changes what is returned or executed.
    """
    if not transcript:
        return "I didn't catch any words in that recording."
    result = execute_command(transcript, context=command_context)

    command_name = getattr(result, "command_name", "") or ""
    if result.ok:
        response = result.response
        # A CONFIRM_REQUIRED/HIGH_RISK command does NOT run here -- the
        # orchestrator returns a "say yes/no" prompt instead (see
        # app/security/confirmation.py). Show that honestly rather than
        # implying the action executed.
        if "say \"yes\"" in (response or "").lower() or "requires confirmation" in (response or "").lower():
            conversation_state.set_blocked(response, task=command_name)
        elif command_name:
            conversation_state.set_task_done(command_name, response or "")
        else:
            conversation_state.clear_task()
        if not (response or "").strip() and command_name != "echo_suppressed":
            response = COMMAND_DONE_REPLY  # a handled command is never a silent turn
        return response

    conversation_state.set_task_failed(command_name, result.error or "")
    return result.error if (result.error or "").strip() else COMMAND_FAILED_REPLY


COMMAND_DONE_REPLY = "ਠੀਕ ਹੈ, ਹੋ ਗਿਆ।"
COMMAND_FAILED_REPLY = "ਮਾਫ਼ ਕਰਨਾ, ਇਹ ਕੰਮ ਨਹੀਂ ਹੋ ਸਕਿਆ। ਦੁਬਾਰਾ ਦੱਸੋ।"


def run_voice_test(
    duration_seconds: float | None = None,
    device_index: int | None = None,
    *,
    record_fn=record_audio,
    stt_provider=None,
    tts_provider=None,
    command_context=None,
    speak: bool = True,
    on_progress=None,
) -> VoiceTestResult:
    """
    Run one full record -> transcribe -> (respond) -> speak cycle.

    `device_index` selects which microphone to record from (None = the
    system default / whatever the caller already resolved via
    app.voice.microphone.resolve_device_index). `duration_seconds`
    defaults to the configured VOICE_LISTEN_SECONDS (minimum 10s) if not
    given explicitly. `on_progress(elapsed, total)`, if given, is called
    periodically during the single continuous recording (e.g. for a CLI
    countdown) — the shared voice_state is always updated with the same
    progress regardless, so the dashboard's countdown works without the
    caller having to pass anything. Kwargs let tests inject fakes for
    `record_fn`, `stt_provider`, `tts_provider`, and `command_context`
    (see app.ai.commands.CommandContext) without touching real hardware,
    models, or actually opening applications/URLs/folders.
    """
    duration = duration_seconds or settings.voice_listen_seconds

    def _progress(elapsed: float, total: float) -> None:
        voice_state.set_listen_progress(elapsed, total)
        if on_progress is not None:
            on_progress(elapsed, total)

    try:
        voice_state.set_state(VoiceState.LISTENING)
        voice_state.set_listen_progress(0.0, duration)
        log_activity("voice", "Recording started", f"duration={duration}s, device={device_index}")
        if record_fn is record_audio:
            # Stop ~0.7s after the user stops talking instead of always
            # recording the full 10s (the dashboard mic button's main delay).
            audio = record_fn(duration, device_index, on_progress=_progress, dynamic=True)
        else:
            audio = record_fn(duration, device_index, on_progress=_progress)

        voice_state.set_state(VoiceState.THINKING)
        stt = stt_provider or get_stt_provider()
        # Wake-word detection is deliberately biased toward "Cyber"/"Cyber"
        # (LocalWhisperSTT's default initial_prompt) so those short
        # phrases transcribe reliably; a real command/question capture
        # must NOT carry that same bias (app/voice/wake_service.py's
        # run_first_wake_turn()/run_conversation_turn() already clear it
        # the same way -- this keeps run_voice_test(), the dashboard's
        # manual "Test Voice" path, consistent with them). Falls back to
        # the plain call for any STT fake that doesn't accept the kwarg.
        try:
            transcript = stt.transcribe(audio, initial_prompt="")
        except TypeError:
            transcript = stt.transcribe(audio)
        voice_state.set_result(transcript=transcript)
        conversation_state.add_user_turn(transcript)
        log_activity("voice", "Transcription complete", transcript or "(empty)")

        # Voice lock: "verify my voice"/"lock" phrases, and nothing at all
        # runs while Cyber is locked (app/voice/speaker_verify.py).
        gate_reply = speaker_gate.special_reply(transcript, audio) or speaker_gate.blocked_reply(transcript)
        if gate_reply is not None:
            response = gate_reply
        else:
            response = _build_response(transcript, command_context=command_context)
        voice_state.set_result(response=response)

        if speak:
            voice_state.set_state(VoiceState.SPEAKING)
            tts = tts_provider or get_tts_provider()
            if hasattr(tts, "synthesize_to_file") and getattr(settings, "cyber_stream_chunks", True):
                from app.core.playback_controller import get_playback_controller
                get_playback_controller().speak_text(response, tts_provider=tts)
            else:
                tts.speak(response)
        conversation_state.add_cyber_turn(response)

        if voice_state.snapshot().get("interrupted"):
            voice_state.set_state(VoiceState.LISTENING)
        else:
            voice_state.set_state(VoiceState.STANDBY)
        log_activity("voice", "Voice test completed", response)
        return VoiceTestResult(ok=True, transcript=transcript, response=response)

    except VoiceError as exc:
        message = str(exc)
        logger.error("Voice pipeline error: %s", message)
        voice_state.set_error(message)
        log_activity("voice", "Voice test failed", message, level="error")
        return VoiceTestResult(ok=False, error=message)

    except Exception as exc:  # pragma: no cover - safety net for the unexpected
        message = f"Unexpected voice pipeline error: {exc}"
        logger.exception(message)
        voice_state.set_error(message)
        log_activity("voice", "Voice test failed (unexpected)", message, level="error")
        return VoiceTestResult(ok=False, error=message)
