"""

Phase 3 background wake-word service.



This is the piece that keeps CYBER AI from "continuously processing

commands": while enabled, it repeatedly checks for the wake word only

when CYBER AI is in STANDBY, and hands off to the existing Phase 2

pipeline (run_voice_test, unmodified) the instant it hears one.

When the wake-word transcript contains trailing text after the wake word

(e.g. "Cyber, you have a big problem this time"), that trailing text is

extracted and routed directly to the command pipeline, skipping the

recording of a new audio chunk. If the wake-word transcript contains

ONLY the wake word (e.g. just "Cyber." or "Cyber."), the existing behavior

of opening a new recording stream is preserved.



`run_wake_loop_iteration` is factored out from the thread loop

specifically so it's directly unit-testable (call it once, inspect the

result) without spinning up real threads or timing.

"""

from __future__ import annotations



import json

import re

import threading
from contextlib import contextmanager

import time

from datetime import datetime, timezone

from pathlib import Path



from app.core.config import settings

from app.core.database import log_activity

from app.core.logging_setup import get_logger

from app.voice.conversation_state import conversation_state

from app.voice.errors import NoSpeechDetectedError, VoiceError

from app.voice.microphone import record_audio, record_audio_stream, resolve_device_index

from app.voice.pipeline import _build_response, run_voice_test

from app.voice.speaker_verify import speaker_gate

from app.voice.state import VoiceState, voice_state

from app.voice.stt import get_stt_provider

from app.voice.tts import get_tts_provider

from app.voice.wake_state import wake_word_state

from app.voice.wakeword import VARIANT_PHRASES

from app.voice.wakeword import _normalize as _wake_normalize

from app.voice.wakeword import (
    enter_quiet_mode,
    get_wake_word_provider,
    is_continuous_mode,
    is_addressed_stop,
    is_silence_command,
    is_standby_command,
    is_bare_wake_up,
    is_wake_up_phrase,
    set_quiet_mode,
)

from app.voice.wakeword import _parse_phrases



logger = get_logger("voice.wake_service")



# How long to pause between wake-word checks that didn't hear anything,

# so an idle STANDBY loop doesn't spin the CPU. Deliberately short next

# to WAKE_WORD_CHUNK_SECONDS -- each iteration is already dominated by

# that chunk's recording+transcription time.

IDLE_POLL_SECONDS = 0.05

ERROR_BACKOFF_SECONDS = 1.0

# A LISTENING/THINKING state left behind by a turn that died (stream error,
# dropped dashboard request) would block the wake loop until a UI click reset
# it. The loop only checks this between its own turns, so after this long with
# nothing speaking the state is stale and is reset to STANDBY/CONVERSATION.
STALE_BUSY_STATE_SECONDS = 30.0


def recover_stale_voice_state(session=None) -> bool:
    """Reset a stuck LISTENING/THINKING state so wake detection resumes."""
    state = voice_state.snapshot().get("state")
    if state not in (VoiceState.LISTENING.value, VoiceState.THINKING.value):
        return False
    if voice_state.state_age() < STALE_BUSY_STATE_SECONDS:
        return False
    awake = session is not None and (
        getattr(session, "stay_awake", False) or getattr(session, "continuous", False)
    )
    logger.warning("Voice state stuck at %s -- resuming wake loop without a UI click.", state)
    voice_state.set_state(VoiceState.CONVERSATION if awake else VoiceState.STANDBY)
    return True



# Spoken once, immediately after the FIRST successful wake-word

# detection in this Cyber session (process lifetime) -- never again

# after that, on any later wake, from any of the supported wake

# phrases/aliases (the greeting fires on the wake EVENT itself, after

# app.voice.wakeword has already decided the wake word was heard, so it

# is identical regardless of which phrase triggered it).

FIRST_WAKE_GREETING = "Hey Manjot Singh, kive ho?"





class FirstWakeGreeter:

    """

    Tracks whether the first-wake greeting has been spoken yet in this

    Cyber process/session. Persists for the lifetime of the Cyber process across

    all wake cycles, all aliases, all conversation sessions, and all

    references, and persists across process restarts within the same

    day/session via a local state file -- never repeats the greeting.

    Only an explicit reset (via reset_process_state for tests or session reset)

    creates a fresh state.



    Reuses the EXISTING TTS pipeline (app.voice.tts.get_tts_provider(),

    the very same provider app.voice.pipeline.run_voice_test() itself

    calls for every normal spoken response -- the existing female

    neural voice) -- never a new voice system, never a second TTS

    provider/config path.

    """



    _instance: "FirstWakeGreeter | None" = None

    _lock: threading.Lock = threading.Lock()

    _process_spoken: bool = False



    def __new__(cls, *args, **kwargs) -> "FirstWakeGreeter":

        with cls._lock:

            if cls._instance is None:

                cls._instance = super().__new__(cls)

                cls._instance._spoken = cls._is_persisted_spoken()

            return cls._instance



    def __init__(self) -> None:

        with self._lock:

            if not hasattr(self, "_spoken"):

                self._spoken = self._is_persisted_spoken()



    @classmethod

    def _get_state_file(cls) -> Path:

        return settings.data_dir / "cyber_first_wake.json"



    @classmethod

    def _is_persisted_spoken(cls) -> bool:

        state_file = cls._get_state_file()

        if not state_file.exists():

            return False

        try:

            with open(state_file, "r", encoding="utf-8") as f:

                data = json.load(f)

            if data.get("spoken"):

                today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

                if data.get("date") == today or data.get("session_spoken"):

                    return True

            return False

        except Exception:

            return False



    @classmethod

    def _save_persisted_state(cls) -> None:

        state_file = cls._get_state_file()

        try:

            state_file.parent.mkdir(parents=True, exist_ok=True)

            payload = {

                "spoken": True,

                "session_spoken": True,

                "spoken_at": datetime.now(timezone.utc).isoformat(),

                "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),

                "greeting": FIRST_WAKE_GREETING,

            }

            tmp = state_file.with_suffix(".tmp")

            with open(tmp, "w", encoding="utf-8") as f:

                json.dump(payload, f)

            tmp.replace(state_file)

        except Exception as exc:

            logger.warning("Could not persist first-wake greeting state: %s", exc)



    @classmethod

    def _clear_persisted_state(cls) -> None:

        state_file = cls._get_state_file()

        try:

            if state_file.exists():

                state_file.unlink(missing_ok=True)

        except Exception as exc:

            logger.warning("Could not clear first-wake greeting state: %s", exc)



    def maybe_greet(self, tts_provider_factory=None) -> bool:

        """

        Speaks FIRST_WAKE_GREETING and returns True on the first call

        only; every later call on this instance (or any reference in this

        process/session) is a guaranteed no-op returning False. Never raises: a

        TTS failure is logged, not propagated (matching this pipeline's

        existing "a TTS hiccup never breaks the surrounding flow"

        discipline -- see run_voice_test()'s own try/except), and the

        greeting is still marked "used" the moment it's attempted, so a

        failure can never cause it to repeat on a later wake.

        """

        with self._lock:

            if not getattr(settings, "first_wake_greeting_enabled", True) and tts_provider_factory is None:

                return False

            if self._spoken or FirstWakeGreeter._process_spoken or self._is_persisted_spoken():

                return False

            self._spoken = True

            FirstWakeGreeter._process_spoken = True

            self._save_persisted_state()



        try:

            from app.voice.tts import get_tts_provider



            voice_state.set_state(VoiceState.SPEAKING)

            tts = (tts_provider_factory or get_tts_provider)()

            tts.speak(FIRST_WAKE_GREETING)

            conversation_state.add_cyber_turn(FIRST_WAKE_GREETING)

            logger.info("First-wake greeting spoken.")

        except Exception as exc:

            logger.warning("First-wake greeting failed to speak: %s", exc)

        finally:

            voice_state.set_speaking_end()

            voice_state.set_state(VoiceState.STANDBY)

        return True



    @classmethod

    def reset_process_state(cls) -> None:

        """Explicitly resets the greeting state -- used only to simulate a

        fresh process start in unit tests without spawning child processes."""

        with cls._lock:

            cls._process_spoken = False

            if cls._instance is not None:

                cls._instance._spoken = False

            cls._clear_persisted_state()





def reset_first_wake_greeter() -> None:

    """Convenience helper to reset the first-wake greeter process state in tests."""

    FirstWakeGreeter.reset_process_state()





def _start_session(session, *, stay_awake: bool = False) -> None:
    """Start a conversation session, flagged hands-free when continuous mode is ON."""
    if session is None:
        return
    try:
        session.start(stay_awake=stay_awake, continuous=is_continuous_mode())
    except TypeError:  # simple test doubles
        if stay_awake:
            session.start(stay_awake=True)
        else:
            session.start()


def begin_continuous_session(session=None) -> bool:
    """
    After a reply that did NOT come through the wake loop (e.g. the UI
    Talk/orb button), hand the microphone back to the background wake
    loop in an active hands-free session so the next command needs no
    click. Returns True if a continuous session is now active.
    """
    if not is_continuous_mode():
        return False
    if session is None:
        from app.ai.conversation import get_conversation_session

        session = get_conversation_session()
    if not session.is_active():
        _start_session(session)
    else:
        session.continuous = True
        session.mark_heard()
    set_quiet_mode(False)
    if voice_state.snapshot()["state"] in (VoiceState.STANDBY.value, VoiceState.LISTENING.value):
        voice_state.set_state(VoiceState.CONVERSATION)
    return True


def _continuous_active(session) -> bool:
    return bool(session is not None and getattr(session, "continuous", False) and is_continuous_mode())


# Clip energy above this is clearly speech (live log: speech 0.09-0.11,
# room noise 0.002-0.011), so an empty transcript means STT failed, not silence.
CLEAR_SPEECH_RMS = 0.02


def _clip_rms(audio) -> float:
    try:
        import numpy as np

        arr = np.asarray(audio, dtype="float64").reshape(-1)
        return float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
    except Exception:
        return 0.0


def _safe_transcribe(stt, audio) -> tuple[str, bool]:
    """(transcript, failed). A crashing STT (cloud timeout whose local fallback
    also failed) must not end the turn silently -- the caller says NOT_HEARD_REPLY."""
    try:
        try:
            return stt.transcribe(audio, initial_prompt="") or "", False
        except TypeError:
            return stt.transcribe(audio) or "", False
    except Exception as exc:
        logger.warning("STT failed for this turn (%s: %s); asking the user to repeat.", type(exc).__name__, exc)
        return "", True


def _continuous_timed_out(session) -> bool:
    # 0/negative = no idle timeout: only "Cyber sleep/stop" (or shutdown) ends it.
    timeout = float(getattr(settings, "continuous_listen_timeout_seconds", 900.0))
    if timeout <= 0:
        return False
    return session.silence_seconds() >= timeout


def end_session_with_memory(session) -> None:

    """Persists recent conversation turns to personal memory before ending session."""

    if session is not None and getattr(session, "is_active", lambda: True)():

        turns = session.get_turns_for_summary() if hasattr(session, "get_turns_for_summary") else []

        if turns:

            try:

                from app.memory.manager import get_personal_memory_store, MemoryCategory



                summary_text = "Recent conversation discussion: " + "; ".join(turns[-4:])

                store = get_personal_memory_store()

                store.save_memory(

                    content=summary_text,

                    category=MemoryCategory.SHORT_TERM,

                    user_confirmed=True,

                    importance=3,

                    source="conversation_session",

                )

            except Exception as exc:

                logger.debug("Could not persist session memory: %s", exc)

    if session is not None and hasattr(session, "end"):

        session.end()





# Process-wide singleton, same pattern as wake_word_service below.

first_wake_greeter = FirstWakeGreeter()





# --------------------------------------------------------------------

# First-wake conversational turn.

#

# The FIRST wake's command-capture cycle only -- every later wake still

# goes through app.voice.pipeline.run_voice_test() completely

# unmodified (see run_wake_loop_iteration() below). This reuses the

# EXACT same building blocks run_voice_test() itself uses

# (record_audio, get_stt_provider(), get_tts_provider(),

# app.voice.pipeline._build_response() -> app.ai.orchestrator.

# execute_command()) -- never a new pipeline, never a second command

# matcher, never a weakened permission/confirmation gate. The only

# difference: the transcript is classified first, so that empty/

# garbled/no-signal speech gets a natural "please repeat" reply INSTEAD

# of being executed as a command, and a short conversational reply

# ("I'm good"/"I'm fine"/...) gets a short natural reply instead of

# "I didn't understand". Anything else -- a real command -- is handed

# to the EXISTING orchestrator exactly as before.

# --------------------------------------------------------------------



CONVERSATIONAL_PHRASES = [

    "i m good", "i am good", "good",

    "i m fine", "i am fine", "fine",

    "i m doing great", "i am doing great", "great",

    "i m okay", "i am okay", "i m ok", "i am ok", "okay", "ok",

]

CONVERSATIONAL_REPLY = "ਚੰਗਾ ਲੱਗਿਆ ਸੁਣ ਕੇ। ਦੱਸੋ, ਕੀ ਕਰਨਾ ਹੈ?"



# Real Whisper hallucinations observed in this project's own live logs

# during actual silence/background noise (never real speech) -- the

# same evidence-based discipline as app.voice.wakeword.VARIANT_PHRASES,

# whose entries ("saiber"/"siber" -- mis-heard echoes of the wake word

# itself, sometimes picked up again right as recording starts) are

# reused directly here rather than re-listed. "yes"/"no" are

# deliberately NOT included even though they can also be hallucinations:

# they are real, existing SAFE commands (confirm_yes/confirm_no) and

# must still reach the orchestrator normally rather than being

# intercepted here.

LOW_SIGNAL_HALLUCINATIONS = {

    "thank you", "thank you very much", "thanks", "yeah", "um", "uh", "pardon", "hmm",

    "saiber", "siber", "syber", "saber", "cypher", "cyber", "hey cyber",

} | set(VARIANT_PHRASES)

LOW_SIGNAL_REPLY = "ਮਾਫ਼ ਕਰਨਾ, ਸਮਝ ਨਹੀਂ ਆਈ। ਫਿਰ ਤੋਂ ਕਹਿਣਾ?"
# STT failed or a handled turn produced no text: never stay silent.
NOT_HEARD_REPLY = "ਮਾਫ਼ ਕਰਨਾ, ਮੈਨੂੰ ਸਾਫ਼ ਸੁਣਿਆ ਨਹੀਂ। ਦੁਬਾਰਾ ਦੱਸੋ।"





def classify_post_greeting_transcript(transcript: str) -> str:

    """

    Returns "low_signal", "conversational", or "command". Deterministic,

    closed-vocabulary matching only -- no fuzzy/edit-distance matching,

    matching this project's established wake-word-matching discipline.

    """

    norm = _wake_normalize(transcript)

    if not norm or norm in LOW_SIGNAL_HALLUCINATIONS:

        return "low_signal"

    words = norm.split(" ")

    for phrase in CONVERSATIONAL_PHRASES:

        phrase_words = phrase.split(" ")

        if len(words) <= len(phrase_words) + 2 and phrase in norm:

            return "conversational"

    return "command"





def run_first_wake_turn(

    *,

    device_index=None,

    record_fn=record_audio_stream,

    stt_provider=None,

    tts_provider=None,

    command_context=None,

    session=None,

    smart_response: bool | None = None,

) -> None:

    """

    Mirrors app.voice.pipeline.run_voice_test()'s exact shape (same

    state transitions, same error handling, same activity logging) --

    only the response-selection step differs. Never raises.

    """

    from app.ai.conversation import (

        AMBIGUOUS_REPLY,

        EXIT_REPLY,

        ConversationIntent,

        ResponseBehavior,

        build_conversational_reply,

        classify_intent,

        classify_response_behavior,

    )



    duration = settings.voice_listen_seconds



    def _progress(elapsed: float, total: float) -> None:

        voice_state.set_listen_progress(elapsed, total)



    try:

        voice_state.set_state(VoiceState.LISTENING)

        voice_state.set_listen_progress(0.0, duration)

        log_activity("voice", "Recording started", f"duration={duration}s, device={device_index}")

        no_speech = False

        try:

            audio = record_fn(duration, device_index, on_progress=_progress)

        except NoSpeechDetectedError:

            logger.info("No speech detected during first-wake turn; treating as low signal.")

            audio = None

            no_speech = True



        voice_state.set_state(VoiceState.THINKING)

        if audio is not None and (isinstance(audio, bytes) or getattr(audio, "size", 0) > 0):

            stt = stt_provider or get_stt_provider()

            transcript, stt_failed = _safe_transcribe(stt, audio)

        else:

            transcript = ""
            stt_failed = False

        from app.voice.echo_guard import is_self_echo
        if is_self_echo(transcript):
            logger.info("run_conversation_turn: suppressed self-echo transcript %r", transcript)
            voice_state.set_state(VoiceState.STANDBY)
            return False

        voice_state.set_result(transcript=transcript)

        conversation_state.add_user_turn(transcript)

        if session is not None and session.is_active():

            session.add_turn("user", transcript)

        log_activity("voice", "Transcription complete", transcript or "(empty)")



        kind = classify_post_greeting_transcript(transcript)

        keep_session = not no_speech or _continuous_active(session)

        intent = None

        gate_reply = speaker_gate.special_reply(transcript, audio) or speaker_gate.blocked_reply(transcript)
        if gate_reply is not None:

            response = gate_reply

        elif stt_failed:

            response = NOT_HEARD_REPLY

        elif kind == "low_signal":

            response = LOW_SIGNAL_REPLY

        elif kind == "conversational":

            response = CONVERSATIONAL_REPLY

        else:

            intent = classify_intent(transcript)

            if intent is ConversationIntent.EXIT:

                response = EXIT_REPLY

                keep_session = False

            elif intent is ConversationIntent.AMBIGUOUS:

                response = LOW_SIGNAL_REPLY

            elif intent is ConversationIntent.COMMAND:

                response = _build_response(transcript, command_context=command_context)

            else:

                response = build_conversational_reply(transcript, session)

        if not (response or "").strip() and intent is ConversationIntent.CONVERSATION:
            response = NOT_HEARD_REPLY  # never a silent turn

        voice_state.set_result(response=response)



        is_smart = (

            smart_response

            if smart_response is not None

            else (getattr(session, "smart_response", False) or getattr(settings, "cyber_smart_response", False))

        )

        spoken_text = response

        if is_smart and kind not in ("low_signal", "conversational") and intent is ConversationIntent.COMMAND:

            behavior = classify_response_behavior(transcript, intent=intent, session=session, response_text=response)

            if behavior == ResponseBehavior.SILENT:

                spoken_text = ""

            elif behavior in (ResponseBehavior.SHORT_ACK, ResponseBehavior.ACTION_ONLY):

                spoken_text = "Hanji Sir."

            else:

                spoken_text = response



        if spoken_text:

            conversation_state.add_cyber_turn(spoken_text)  # text first, voice after

            voice_state.set_state(VoiceState.SPEAKING)

            tts = tts_provider or get_tts_provider()

            if hasattr(tts, "synthesize_to_file") and getattr(settings, "cyber_stream_chunks", True):

                from app.core.playback_controller import get_playback_controller

                get_playback_controller().speak_text(spoken_text, tts_provider=tts)

            else:

                tts.speak(spoken_text)

            voice_state.set_speaking_end()

            if session is not None and session.is_active():

                session.add_turn("cyber", spoken_text)

        else:

            conversation_state.add_cyber_turn(response)

            if session is not None and session.is_active():

                session.add_turn("cyber", response)



        if session is not None and not keep_session:

            end_session_with_memory(session)



        if voice_state.snapshot().get("interrupted"):

            voice_state.set_state(VoiceState.LISTENING)

        elif session is not None and session.is_active():

            voice_state.set_state(VoiceState.CONVERSATION)

        else:

            voice_state.set_state(VoiceState.STANDBY)

        log_activity("voice", "Voice test completed", response)



    except VoiceError as exc:

        message = str(exc)

        logger.error("First-wake turn error: %s", message)

        voice_state.set_error(message)

        log_activity("voice", "Voice test failed", message, level="error")

        if session is not None and session.is_active():

            end_session_with_memory(session)

        voice_state.set_state(VoiceState.STANDBY)



    except Exception as exc:  # pragma: no cover - safety net for the unexpected

        message = f"Unexpected first-wake turn error: {exc}"

        logger.exception(message)

        voice_state.set_error(message)

        log_activity("voice", "Voice test failed (unexpected)", message, level="error")

        if session is not None and session.is_active():

            end_session_with_memory(session)

        voice_state.set_state(VoiceState.STANDBY)





def run_conversation_turn(

    *,

    device_index=None,

    record_fn=record_audio_stream,

    stt_provider=None,

    tts_provider=None,

    command_context=None,

    session=None,

    smart_response: bool | None = None,

) -> bool:

    """

    One turn of an ACTIVE conversation -- no wake word needed, because

    the session is already open. Same record -> transcribe -> respond ->

    speak shape (and the same voice_state transitions/error handling) as

    app.voice.pipeline.run_voice_test(); the difference is that the

    transcript is routed by app.ai.conversation.classify_intent() first:



      COMMAND      -> the EXISTING, untouched orchestrator pipeline

                      (permissions/confirmation/allowlists all still apply)

      CONVERSATION -> app.ai.conversation.build_conversational_reply()

      AMBIGUOUS    -> ask to repeat; nothing is executed

      EXIT         -> say goodbye and close the session



    Returns True if the session should stay active for another turn,

    False if it ended (explicit exit, or a recording/transcription

    failure -- failing closed back to wake-word listening rather than

    holding the microphone open in a broken loop). Never raises.

    """

    from app.ai.conversation import (

        AMBIGUOUS_REPLY,

        EXIT_REPLY,

        SILENCE_AUTO_EXIT_REPLY,

        ConversationIntent,

        ResponseBehavior,

        build_conversational_reply,

        classify_intent,

        classify_response_behavior,

        get_conversation_session,

    )



    session = session if session is not None else get_conversation_session()

    stay_awake = getattr(session, "stay_awake", False)
    # Hands-free: a stay-awake (wake phrase) or continuous session keeps
    # listening after every reply; silence never speaks "didn't catch that".
    continuous = _continuous_active(session)
    hands_free = stay_awake or continuous
    duration = settings.voice_listen_seconds



    def _progress(elapsed: float, total: float) -> None:

        voice_state.set_listen_progress(elapsed, total)



    try:

        voice_state.set_state(VoiceState.LISTENING)

        voice_state.set_listen_progress(0.0, duration)

        log_activity("voice", "Recording started", f"duration={duration}s, device={device_index}")

        no_speech = False

        try:

            audio = record_fn(duration, device_index, on_progress=_progress)

        except NoSpeechDetectedError:

            logger.info("No speech detected during conversation turn; treating as ambiguous/silence.")

            audio = None

            no_speech = True



        voice_state.set_state(VoiceState.THINKING)

        if audio is not None and (isinstance(audio, bytes) or getattr(audio, "size", 0) > 0):

            stt = stt_provider or get_stt_provider()

            transcript, stt_failed = _safe_transcribe(stt, audio)
            logger.info("Conversation turn transcript=%r (stt_failed=%s)", transcript, stt_failed)
            if not stt_failed and not (transcript or "").strip() and _clip_rms(audio) >= CLEAR_SPEECH_RMS:
                # Clear speech but STT returned nothing (weak Punjabi decode):
                # never drop the turn silently -- ask the user to repeat.
                logger.info(
                    "Voice turn dropped: empty transcript from clear speech (rms=%.4f) -- asking to repeat.",
                    _clip_rms(audio),
                )
                stt_failed = True

        else:

            transcript = ""
            stt_failed = False

        voice_state.set_result(transcript=transcript)

        conversation_state.add_user_turn(transcript)

        log_activity("voice", "Transcription complete", transcript or "(empty)")

        try:
            from app.voice.speaker_verify import is_boot_unlocked
            if is_boot_unlocked():
                logger.info("Unlocked mic transcript=%r normalized=%r", transcript, _wake_normalize(transcript))
        except Exception:
            pass

        if (
            is_standby_command(transcript)
            or (hands_free and is_addressed_stop(transcript))
            or (not hands_free and is_silence_command(transcript))
        ):
            logger.info("Standby requested in conversation: %r", transcript)
            enter_quiet_mode()
            if session is not None:
                end_session_with_memory(session)
            log_activity("voice", "Quiet mode", transcript)
            return False

        if hands_free and is_silence_command(transcript):
            if continuous:
                session.mark_heard()
            voice_state.set_state(VoiceState.CONVERSATION)
            return True

        # Inside a session a name-less "wake up" (STT dropped "Cyber") is still the wake ack.
        wake_up = is_wake_up_phrase(transcript) or is_bare_wake_up(transcript)
        intent = None if wake_up else classify_intent(transcript)

        timed = continuous or (stay_awake and is_continuous_mode())
        if timed and hasattr(session, "silence_seconds"):
            if wake_up or stt_failed or (transcript.strip() and intent is not ConversationIntent.AMBIGUOUS):
                session.mark_heard()
            elif _continuous_timed_out(session):
                logger.info("Continuous session: silence timeout -- back to standby.")
                enter_quiet_mode()
                end_session_with_memory(session)
                log_activity("voice", "Continuous session timed out", "silence")
                return False
            else:
                # Silence / noise inside the window: listen again quietly.
                voice_state.set_state(VoiceState.CONVERSATION)
                return True
        gate_reply = None
        if intent is not None:
            logger.info("Conversation turn intent=%s transcript=%r", intent.value, transcript)
            gate_reply = speaker_gate.special_reply(transcript, audio)
            if gate_reply is None and intent not in (ConversationIntent.EXIT, ConversationIntent.AMBIGUOUS):
                gate_reply = speaker_gate.blocked_reply(transcript)

        keep_active = True

        if wake_up:
            response = speaker_gate.check_wake_audio(audio) or ""
            keep_active = speaker_gate.blocked_reply(transcript) is None
            set_quiet_mode(not keep_active)
            if keep_active:
                _start_session(session, stay_awake=True)
                stay_awake = True
                hands_free = True
                if not response:
                    response = "ਹਾਂਜੀ, ਮੈਂ ਸੁਣ ਰਹੀ ਹਾਂ। ਦੱਸੋ ਕੀ ਕਰਨਾ ਹੈ?"
        elif stt_failed:

            response = NOT_HEARD_REPLY

        elif gate_reply is not None:

            if hasattr(session, "reset_ambiguous"):

                session.reset_ambiguous()

            response = gate_reply

            intent = None

        elif hands_free and intent in (ConversationIntent.EXIT, ConversationIntent.AMBIGUOUS):

            response = ""

        elif intent is ConversationIntent.EXIT:

            response = EXIT_REPLY

            keep_active = False

        elif intent is ConversationIntent.AMBIGUOUS:

            ambig_count = session.record_ambiguous() if hasattr(session, "record_ambiguous") else 1

            if ambig_count >= 2:

                from app.ai.conversation import SILENCE_AUTO_EXIT_REPLY



                response = SILENCE_AUTO_EXIT_REPLY

                keep_active = False

            elif no_speech:

                logger.info("Silence on first try -- listening again without speaking.")

                response = ""

            else:

                response = AMBIGUOUS_REPLY

        elif intent is ConversationIntent.COMMAND:

            if hasattr(session, "reset_ambiguous"):

                session.reset_ambiguous()

            response = _build_response(transcript, command_context=command_context)

        else:

            if hasattr(session, "reset_ambiguous"):

                session.reset_ambiguous()

            session.add_turn("user", transcript)

            response = build_conversational_reply(transcript, session)

            session.add_turn("cyber", response)

        if not (response or "").strip() and intent is ConversationIntent.CONVERSATION:
            response = NOT_HEARD_REPLY  # never a silent turn

        voice_state.set_result(response=response)



        is_smart = (

            smart_response

            if smart_response is not None

            else (getattr(session, "smart_response", False) or getattr(settings, "cyber_smart_response", False))

        )

        spoken_text = response

        if is_smart and intent is ConversationIntent.COMMAND:

            behavior = classify_response_behavior(transcript, intent=intent, session=session, response_text=response)

            if behavior == ResponseBehavior.SILENT:

                spoken_text = ""

            elif behavior in (ResponseBehavior.SHORT_ACK, ResponseBehavior.ACTION_ONLY):

                spoken_text = "Hanji Sir."

            else:

                spoken_text = response



        if spoken_text:

            conversation_state.add_cyber_turn(spoken_text)  # text first, voice after

            voice_state.set_state(VoiceState.SPEAKING)

            tts = tts_provider or get_tts_provider()

            if hasattr(tts, "synthesize_to_file") and getattr(settings, "cyber_stream_chunks", True):

                from app.core.playback_controller import get_playback_controller

                get_playback_controller().speak_text(spoken_text, tts_provider=tts)

            else:

                tts.speak(spoken_text)

            voice_state.set_speaking_end()

        else:

            conversation_state.add_cyber_turn(response)



        if not keep_active:

            voice_state.set_state(VoiceState.STANDBY)

            if session is not None:

                end_session_with_memory(session)

        elif not hands_free and voice_state.snapshot().get("interrupted"):

            voice_state.set_state(VoiceState.LISTENING)

        else:

            voice_state.set_state(VoiceState.CONVERSATION)



        log_activity("voice", "Conversation turn completed", response)

        return keep_active



    except VoiceError as exc:

        message = str(exc)

        logger.error("Conversation turn error: %s", message)

        voice_state.set_error(message)

        log_activity("voice", "Conversation turn failed", message, level="error")

        if stay_awake or (continuous and not _continuous_timed_out(session)):
            wake_word_state.set_error(message)
            voice_state.set_state(VoiceState.CONVERSATION)
        else:
            end_session_with_memory(session)
            voice_state.set_state(VoiceState.STANDBY)

        return False



    except Exception as exc:  # pragma: no cover - safety net for the unexpected

        message = f"Unexpected conversation turn error: {exc}"

        logger.exception(message)

        voice_state.set_error(message)

        log_activity("voice", "Conversation turn failed (unexpected)", message, level="error")

        if stay_awake or (continuous and not _continuous_timed_out(session)):
            wake_word_state.set_error(message)
            voice_state.set_state(VoiceState.CONVERSATION)
        else:
            end_session_with_memory(session)
            voice_state.set_state(VoiceState.STANDBY)

        return False





class _TrailingTextSTT:

    """Mock STT provider that returns static text, used when trailing command

    text was already captured in the wake-word chunk."""



    def __init__(self, text: str) -> None:

        self._text = text



    def transcribe(self, audio, initial_prompt="") -> str:

        return self._text





# Words that, on their own, are never a command: the wake words, their

# known Whisper mis-hearings, "hey"/"wake up", and bare numbers. Seen in

# the real log (2026-09-23): the wake model echoed its own prompt as

# "Cyber 2. Cyber 2. Cyber 2. Cyber 3." / "Cyber. Cyber, Cyber, Cyber." and the

# part after the first wake word was sent to the AI as if it were a

# command. Such leftovers are now ignored, so Cyber listens for the real

# command instead.

from app.voice.wakeword import NAME_VARIANTS
_WAKE_NOISE_WORDS = {"hey", "hi", "wake", "up", "cyber", *NAME_VARIANTS, *VARIANT_PHRASES}





def _is_wake_noise_only(text: str) -> bool:

    words = _wake_normalize(text).split()

    return all(w in _WAKE_NOISE_WORDS or w.isdigit() for w in words)





def extract_trailing_text(transcript: str, wake_phrases: list[str] | None = None) -> str | None:

    """

    Extracts trailing command text that immediately follows a detected wake word

    in continuous speech (e.g. 'Hey Cyber open Chrome' -> 'open Chrome').

    Returns None if no trailing speech or only punctuation remains.

    """

    if not transcript or not transcript.strip():

        return None



    from app.voice.wakeword import _normalize as _wake_normalize, _parse_phrases



    if wake_phrases is None:

        raw_phrases = _parse_phrases(settings.wake_phrase)

        for p in ("hey cyber", "cyber wake up", "saiber wake up", "cyber"):

            if p not in raw_phrases:

                raw_phrases.append(p)

        wake_phrases = [_wake_normalize(p) for p in raw_phrases if p]



    wake_phrases = sorted(wake_phrases, key=len, reverse=True)



    norm = _wake_normalize(transcript)

    if not norm:

        return None



    # Immediate match for voice verification commands (including Whisper mishearings)
    try:
        from app.voice.speaker_verify import strip_wake_and_verify_prefix
        has_v, rem = strip_wake_and_verify_prefix(transcript)
        if has_v:
            return f"verify my voice. {rem}" if rem else "verify my voice"
    except Exception:
        pass

    try:
        from app.voice.wakeword import is_verify_intent_text
        if is_verify_intent_text(norm) or "verify" in norm:
            return "verify my voice"
    except Exception:
        if "verify" in norm:
            return "verify my voice"



    for phrase in wake_phrases:
        if phrase.endswith("cyber"):
            pattern = re.compile(rf"\b{re.escape(phrase).replace(r'\ ', r'\s+')}(?!\s+singh\b)\b", re.IGNORECASE)
        else:
            pattern = re.compile(rf"\b{re.escape(phrase).replace(r'\ ', r'\s+')}\b", re.IGNORECASE)

        m = pattern.search(transcript)

        if m:

            before = transcript[:m.start()].strip()

            after = transcript[m.end():].lstrip(" \t,.:;!?").rstrip()

            remaining = f"{before} {after}".strip() if before else after

            if remaining and not all(c in ".,!?;: " for c in remaining):

                return None if _is_wake_noise_only(remaining) else remaining

        else:

            idx = norm.find(phrase)

            if idx != -1:

                before_norm = norm[:idx].strip()

                after_norm = norm[idx + len(phrase):].strip()
                if phrase.endswith("cyber") and after_norm.startswith("singh"):
                    continue

                rem_norm = f"{before_norm} {after_norm}".strip(" \t,.:;!?")

                if rem_norm and not all(c in ".,!?;: " for c in rem_norm):

                    return None if _is_wake_noise_only(rem_norm) else rem_norm



    return None





def _refine_trailing_text_with_command_stt(provider, trailing_text: str | None) -> str | None:

    """One-breath commands ("Cyber, chrome khol de"): the always-on wake

    loop uses a small, English-pinned local model, which mangles the

    Punjabi part after the wake word. When the command STT is Gemini, the

    SAME wake-window audio is re-heard by Gemini and the text after the

    wake word is taken from that instead. Anything unexpected keeps the

    old behaviour (the wake model's own trailing text)."""

    if not trailing_text:

        return trailing_text

    try:

        from app.voice.wakeword import is_verify_intent_text

        if is_verify_intent_text(trailing_text) or "verify" in trailing_text.lower():

            logger.info("Voice verification command detected in wake chunk (%r) -- skipping secondary STT", trailing_text)

            return "verify my voice"

    except Exception:

        if "verify" in trailing_text.lower():

            return "verify my voice"

# Boot-unlocked audio passed to command STT for high-fidelity Punjabi/Hinglish transcription

    audio = getattr(provider, "last_audio", None)

    if audio is None:

        return trailing_text

    try:

        from app.voice.stt import GeminiSTT



        stt = get_stt_provider()

        if not isinstance(stt, GeminiSTT):

            return trailing_text

        full = stt.transcribe(audio, initial_prompt="")

    except Exception as exc:

        logger.warning("Could not re-hear wake window with command STT: %s", exc)

        return trailing_text

    refined = extract_trailing_text(full) if full else None
    if refined is None and full:
        try:
            from app.voice.speaker_verify import is_boot_unlocked
            from app.voice.wakeword import is_direct_command, is_unlocked_utterance, strip_direct_address
            if is_boot_unlocked() and (is_direct_command(full) or is_unlocked_utterance(full)):
                refined = strip_direct_address(full)
        except Exception:
            pass
    if refined is None and trailing_text:
        try:
            from app.voice.speaker_verify import is_boot_unlocked
            from app.voice.wakeword import is_direct_command, is_unlocked_utterance
            if is_boot_unlocked() and (is_direct_command(trailing_text) or is_unlocked_utterance(trailing_text)):
                return trailing_text
        except Exception:
            pass

    logger.info("Wake window re-heard by command STT: %r -> command %r", full, refined)

    # None here means Gemini heard only the wake word (or nothing usable):

    # the wake model's trailing text was noise, so listen for the command.

    return refined





def run_wake_loop_iteration(

    provider,

    *,

    run_test_fn=run_voice_test,

    device_index=None,

    greeter=None,

    first_wake_turn_fn=None,

    session=None,

    conversation_turn_fn=None,

    tts_provider_factory=None,

    command_context=None,

) -> bool:

    """

    One iteration of the wake-word loop:



    - If CYBER AI isn't in STANDBY or CONVERSATION (e.g. a manual dashboard voice test

      is already running, or a previous wake word is still being

      handled), do nothing and return False.

    - Otherwise, listen for the wake word once. If it wasn't heard,

      return False.

    - If it was heard AND this is the very first detection this session

      (greeter.maybe_greet() returns True), speak the one-time greeting

      and run the conversational first-wake turn (run_first_wake_turn()

      / `first_wake_turn_fn`) INSTEAD of the normal cycle -- same

      record -> transcribe -> respond -> speak shape, but the

      transcript is classified first (see run_first_wake_turn()).

    - Every OTHER detection (greeter absent, or already greeted) runs

      the normal, completely unmodified record -> transcribe -> respond

      -> speak cycle through the existing Phase 2 pipeline (`run_test_fn`,

      still app.voice.pipeline.run_voice_test() by default).



    `greeter` is None by default, meaning NO greeting is attempted at

    all -- this keeps every pre-existing call site/test (which knows

    nothing about the greeter and calls this function bare) byte-for-

    byte unaffected, never silently reaching real TTS. The real

    WakeWordService._run() loop below is the one production call site

    and explicitly passes `greeter=first_wake_greeter` to opt in.

    """
    try:
        from app.core.playback_controller import get_playback_controller
        ctrl = get_playback_controller()
        if ctrl.is_playing() or ctrl.is_speaking():
            return False
    except Exception:
        pass

    allowed_idle_states = {VoiceState.STANDBY.value, VoiceState.CONVERSATION.value}

    if voice_state.snapshot()["state"] not in allowed_idle_states:
        return False



    # An ACTIVE conversation skips wake-word detection entirely: the

    # user is already talking to Cyber and shouldn't have to say the wake

    # word between turns. A session started by a bare wake phrase keeps

    # listening until an addressed "turn off" or "switch off".

    if session is not None and session.is_active():
        use_active_turn = True
        if (
            conversation_turn_fn is None
            and not getattr(session, "stay_awake", False)
            and not _continuous_active(session)
        ):
            try:
                from app.voice.speaker_verify import is_boot_unlocked
                if is_boot_unlocked():
                    use_active_turn = False
            except Exception:
                pass
        if use_active_turn:
            still_active = (conversation_turn_fn or run_conversation_turn)(
                device_index=device_index, session=session,
            )
            if still_active:
                wake_word_state.clear_error()
            return bool(still_active)



    try:

        result = provider.listen_once()

        # Handle both old interface (returns bool) and new interface (returns tuple[bool, str])

        if isinstance(result, tuple):

            detected, transcript = result

        else:

            detected = bool(result)

            transcript = getattr(provider, "last_transcript", "") or ""

    except VoiceError as exc:

        logger.warning("Wake-word listen failed: %s", exc)

        wake_word_state.set_error(str(exc))

        return False



    wake_word_state.clear_error()

    try:
        from app.voice.speaker_verify import is_boot_unlocked
        if is_boot_unlocked() and transcript is not None:
            logger.info("Unlocked mic transcript=%r normalized=%r", transcript, _wake_normalize(transcript))
    except Exception:
        pass

    if not detected and transcript:
        try:
            from app.voice.speaker_verify import is_boot_unlocked
            from app.voice.wakeword import is_quiet_mode, unlocked_accepts
            from app.ai.orchestrator import find_command
            if is_boot_unlocked() and not is_quiet_mode():
                if unlocked_accepts(transcript) or find_command(transcript)[0] is not None:
                    detected = True
                    logger.info("Boot-unlocked: utterance matched in wake loop: %r", transcript)
        except Exception as exc:
            logger.debug("Boot-unlocked check failed: %s", exc)

    if not detected:
        return False

    # Check if we have trailing text after the wake word for continuous speech capture
    trailing_text = extract_trailing_text(transcript) if transcript else None

    if trailing_text is None and transcript:
        try:
            from app.voice.speaker_verify import is_boot_unlocked
            from app.voice.wakeword import strip_direct_address, unlocked_accepts
            from app.ai.orchestrator import find_command
            if is_boot_unlocked():
                if unlocked_accepts(transcript) or find_command(transcript)[0] is not None:
                    trailing_text = strip_direct_address(transcript) or transcript
                    logger.info("Boot-unlocked: utterance passed as trailing text: %r", trailing_text)
        except Exception as exc:
            logger.debug("Boot-unlocked direct command fallback failed: %s", exc)

    trailing_text = _refine_trailing_text_with_command_stt(provider, trailing_text)

    wake_word_state.set_detected(datetime.now(timezone.utc).isoformat())
    log_activity("wake_word", "Wake word detected", "starting command capture")
    logger.info("Wake word detected -- handing off to the Phase 2 voice pipeline.")

    # Use the wake recording for both activation and any required voice check.
    from app.voice.speaker_verify import is_verify_phrase

    wake_up = session is not None and is_wake_up_phrase(transcript)
    verify = speaker_gate.is_enabled() and (is_verify_phrase(trailing_text) or is_verify_phrase(transcript))
    if wake_up or verify:
        wake_audio = getattr(provider, "last_audio", None)
        wake_text = transcript if wake_up else "verify my voice"
        logger.info("Fast path: handling the wake phrase or voice check")

        fn = conversation_turn_fn or run_conversation_turn

        try:

            fn(

                device_index=device_index,

                session=session,

                record_fn=lambda *a, **kw: wake_audio if wake_audio is not None else b"",

                stt_provider=_TrailingTextSTT(wake_text),

                command_context=command_context,

            )

        except TypeError:

            try:

                fn(device_index=device_index, session=session)

            except TypeError:

                fn(device_index=device_index)

        return True



    if greeter is not None:

        try:

            greeted = greeter.maybe_greet(tts_provider_factory=tts_provider_factory)

        except TypeError:

            greeted = greeter.maybe_greet()

        if greeted:

            if session is not None:

                _start_session(session)

            time.sleep(0.1 if trailing_text is not None else 1.0)

            # If we have trailing text, use it directly as the command

            if trailing_text is not None:

                logger.info("Using trailing text from wake-word chunk: %s", trailing_text)

                fn = first_wake_turn_fn or run_first_wake_turn

                try:

                    fn(

                        device_index=device_index,

                        session=session,

                        record_fn=lambda *a, **kw: b"",

                        stt_provider=_TrailingTextSTT(trailing_text),

                        command_context=command_context,

                    )

                except TypeError:

                    try:

                        fn(device_index=device_index, session=session)

                    except TypeError:

                        fn(device_index=device_index)

            else:

                if first_wake_turn_fn is not None:

                    try:

                        first_wake_turn_fn(device_index=device_index, session=session)

                    except TypeError:

                        first_wake_turn_fn(device_index=device_index)

                else:

                    run_first_wake_turn(device_index=device_index, session=session, command_context=command_context)

            return True



    if session is not None and (conversation_turn_fn is not None or run_test_fn is run_voice_test):

        _start_session(session)

        # If we have trailing text, use it directly as the command

        if trailing_text is not None:

            logger.info("Using trailing text from wake-word chunk: %s", trailing_text)

            fn = conversation_turn_fn or run_conversation_turn

            try:

                fn(

                    device_index=device_index,

                    session=session,

                    record_fn=lambda *a, **kw: b"",

                    stt_provider=_TrailingTextSTT(trailing_text),

                    command_context=command_context,

                )

            except TypeError:

                try:

                    fn(device_index=device_index, session=session)

                except TypeError:

                    fn(device_index=device_index)

        else:

            if conversation_turn_fn is not None:

                try:

                    conversation_turn_fn(device_index=device_index, session=session)

                except TypeError:

                    conversation_turn_fn(device_index=device_index)

            else:

                run_conversation_turn(device_index=device_index, session=session, command_context=command_context)

        return True



    # If we have trailing text, use it directly as the command

    if trailing_text is not None:

        logger.info("Using trailing text from wake-word chunk: %s", trailing_text)

        fn = run_test_fn or run_voice_test

        try:

            fn(

                device_index=device_index,

                record_fn=lambda *a, **kw: b"",

                stt_provider=_TrailingTextSTT(trailing_text),

                command_context=command_context,

            )

        except TypeError:

            try:

                fn(device_index=device_index, command_context=command_context)

            except TypeError:

                fn(device_index=device_index)

    else:

        try:

            run_test_fn(device_index=device_index, command_context=command_context)

        except TypeError:

            run_test_fn(device_index=device_index)

    return True





class WakeWordService:

    """Owns the background thread that repeatedly calls
    `run_wake_loop_iteration`. start()/stop() are both idempotent and
    safe to call from the FastAPI event loop (they don't block). Enforces
    strict process-wide singleton semantics so background listening
    can never be accidentally started twice."""

    _process_lock = threading.Lock()
    _process_running = False

    def __init__(self, provider_factory=get_wake_word_provider):
        self._provider_factory = provider_factory
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._started = False
        self._input_lock = threading.Lock()
        self._manual_pending = threading.Event()
        self._manual_lock = threading.Lock()
        self._provider = None

    @contextmanager
    def manual_input(self):
        """Give an explicit microphone turn exclusive use of the input device."""
        with self._manual_lock:
            self._manual_pending.set()
            try:
                with self._input_lock:
                    close_capture = getattr(self._provider, "close_capture", None)
                    if close_capture is not None:
                        close_capture()
                    yield
            finally:
                self._manual_pending.clear()

    def stand_down(self) -> None:
        from app.ai.conversation import get_conversation_session

        enter_quiet_mode()
        with self.manual_input():
            get_conversation_session().end()
            enter_quiet_mode()

    def is_running(self) -> bool:
        with self._lock:
            return bool(self._started and self._thread is not None and self._thread.is_alive())

    def start(self) -> None:
        with WakeWordService._process_lock:
            if WakeWordService._process_running:
                logger.info("WakeWordService process singleton is already running; skipping duplicate start.")
                return

            with self._lock:
                if self._started or (self._thread is not None and self._thread.is_alive()):
                    logger.info("WakeWordService instance already running; skipping duplicate start.")
                    return

                try:
                    provider = self._provider_factory()
                except VoiceError as exc:
                    logger.error("Could not start wake-word service: %s", exc)
                    wake_word_state.set_error(str(exc))
                    wake_word_state.set_enabled(False)
                    raise

                self._stop_event.clear()
                self._provider = provider
                self._started = True
                WakeWordService._process_running = True

                self._thread = threading.Thread(
                    target=self._run, args=(provider,), daemon=True, name="wake-word-service"
                )
                self._thread.start()
                wake_word_state.set_enabled(True, engine=settings.wake_word_engine)
                wake_word_state.clear_error()
                log_activity("wake_word", "Wake-word listening started", settings.wake_word_engine)
                logger.info("Wake-word service started (engine=%s).", settings.wake_word_engine)

    def stop(self) -> None:
        with WakeWordService._process_lock:
            with self._lock:
                self._stop_event.set()
                self._started = False
                thread = self._thread

        # Join outside the lock so _run's finally block can acquire the locks to exit cleanly
        if thread is not None:
            thread.join(timeout=3.0)
            if thread.is_alive():
                logger.warning("Wake-word thread still running after stop timeout.")

        with WakeWordService._process_lock:
            WakeWordService._process_running = False
            with self._lock:
                if self._thread is not None and not self._thread.is_alive():
                    self._thread = None

        wake_word_state.set_enabled(False)
        log_activity("wake_word", "Wake-word listening stopped")
        logger.info("Wake-word service stopped.")



    def _run(self, provider) -> None:
        from app.ai.conversation import get_conversation_session
        from app.core.playback_controller import get_playback_controller

        session = get_conversation_session()
        close_capture = getattr(provider, "close_capture", None)
        # Hands-free turns record on the same configured mic as the wake word
        # and the Talk button (VOICE_INPUT_DEVICE), not the Windows default.
        device_index = resolve_device_index(interactive=False)
        set_quiet_mode(True)
        try:
            while not self._stop_event.is_set():
                if self._manual_pending.is_set():
                    self._stop_event.wait(timeout=IDLE_POLL_SECONDS)
                    continue
                # If Cyber is currently speaking via PlaybackController or VoiceState,
                # pause and back off so the mic doesn't capture Cyber's own speech.
                if (
                    get_playback_controller().is_speaking()
                    or voice_state.snapshot().get("state") == VoiceState.SPEAKING.value
                ):
                    # Barge-in: still hear "Cyber stop" while she is talking.
                    with self._input_lock:
                        if self._manual_pending.is_set():
                            continue
                        if close_capture is not None:
                            close_capture()
                        try:
                            from app.voice.barge_in import barge_in_enabled, listen_for_stop_once

                            if barge_in_enabled() and get_playback_controller().is_speaking(include_cooldown=False):
                                listen_for_stop_once()
                                continue
                        except Exception as exc:
                            logger.debug("Barge-in unavailable: %s", exc)
                    self._stop_event.wait(timeout=IDLE_POLL_SECONDS)
                    continue

                # Acoustic cooldown: if Cyber just finished speaking in live mode,
                # allow room reverb and speaker buffers to clear before listening.
                speaking_ended_at = voice_state.snapshot().get("speaking_ended_at", 0.0)
                if speaking_ended_at and (time.time() - speaking_ended_at < 1.0):
                    self._stop_event.wait(timeout=IDLE_POLL_SECONDS)
                    continue

                try:

                    with self._input_lock:
                        if self._manual_pending.is_set() or self._stop_event.is_set():
                            continue
                        recover_stale_voice_state(session)
                        detected = run_wake_loop_iteration(
                            provider,
                            greeter=first_wake_greeter,
                            session=session,
                            device_index=device_index,
                        )
                except Exception as exc:  # pragma: no cover - safety net
                    logger.exception("Unexpected error in wake-word loop: %s", exc)
                    wake_word_state.set_error(f"Unexpected error: {exc}")
                    self._stop_event.wait(timeout=ERROR_BACKOFF_SECONDS)
                    continue

                if not detected:
                    # A persistent failure (e.g. no microphone at all) backs
                    # off further than a normal "didn't hear it this time"
                    # check, so a broken mic doesn't spin the loop/flood logs.
                    if wake_word_state.snapshot()["last_error"]:
                        self._stop_event.wait(timeout=ERROR_BACKOFF_SECONDS)
                    else:
                        self._stop_event.wait(timeout=IDLE_POLL_SECONDS)
        finally:
            with self._input_lock:
                if close_capture is not None:
                    close_capture()
            if session.stay_awake:
                session.end()
                voice_state.set_state(VoiceState.STANDBY)
            with WakeWordService._process_lock:
                WakeWordService._process_running = False
            with self._lock:
                self._started = False
                self._thread = None





# Process-wide singleton, mirroring app.voice.state.voice_state.

wake_word_service = WakeWordService()

