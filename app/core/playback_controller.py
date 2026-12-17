"""
Playback Controller for Cyber Phase 3 Human Voice System.

Coordinates sequential chunk playback with concurrent background synthesis,
minimized inter-chunk gaps, instant mid-speech interruption, and voice-state telemetry.
"""
from __future__ import annotations

import os
import queue
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable, List, Optional

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.text_chunker import TextChunk, chunk_text_for_speech

# Replies up to this length are synthesised in a single pass (one
# consistent voice/tone); longer ones are streamed in chunks.
SINGLE_PASS_MAX_CHARS = 1200
from app.voice.errors import TextToSpeechError
from app.voice.state import VoiceState, voice_state
from app.voice.tts import TTSProvider, get_tts_provider

logger = get_logger("voice.playback_controller")


class PlaybackController:
    """
    Manages streaming playback of conversational responses.
    
    Features:
    - Pipelined synthesis: Chunk N+1 is synthesized in the background while Chunk N is playing.
    - Low Time-To-First-Audio (TTFA): Starts playing after the first compact chunk is synthesized.
    - Immediate mid-speech interruption: stops audio playback and cancels pending chunks instantly.
    - Thread-safe coordination and deterministic temp file cleanup.
    """

    _process_speech_lock = threading.Lock()

    def __init__(self, tts_provider: Optional[TTSProvider] = None) -> None:
        self._tts_provider = tts_provider
        self._lock = threading.Lock()
        self._interrupted = threading.Event()
        self._is_speaking = False
        self._current_audio_file: Optional[str] = None
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cyber_tts_synth")
        self._last_spoken_text = ""
        self._last_spoken_time = 0.0
        self._last_playback_end_time = 0.0

    @property
    def tts_provider(self) -> TTSProvider:
        if self._tts_provider is None:
            self._tts_provider = get_tts_provider()
        return self._tts_provider

    def is_speaking(self, include_cooldown: bool = True) -> bool:
        with self._lock:
            if self._is_speaking:
                return True
            if include_cooldown and (time.monotonic() - self._last_playback_end_time < 1.5):
                return True
            return False

    def is_playing(self) -> bool:
        """Alias for is_speaking() with 1.5s cooldown used by microphone/wake-loop guards."""
        return self.is_speaking(include_cooldown=True)

    def is_interrupted(self) -> bool:
        return self._interrupted.is_set()

    def interrupt(self) -> None:
        """
        Triggers immediate speech interruption.
        Halt current audio hardware playback and discard all queued chunks.
        """
        logger.info("PlaybackController: Interruption requested.")
        with self._lock:
            self._interrupted.set()
            self._last_spoken_text = ""
            self._last_spoken_time = 0.0

        # Stop hardware audio immediately if sounddevice is active
        try:
            import sounddevice
            sounddevice.stop()
        except Exception:
            pass

        voice_state.set_interrupted()
        voice_state.set_state(VoiceState.LISTENING)

    def _play_single_file(self, path: str) -> bool:
        """
        Plays a single audio file, checking for interruption.
        Returns True if played completely, False if interrupted.
        """
        if self._interrupted.is_set():
            return False

        self._current_audio_file = path

        # Try sounddevice+soundfile first for interruption capability
        try:
            import sounddevice
            import soundfile

            data, samplerate = soundfile.read(path, dtype="float32", always_2d=True)
            with voice_state.track_playback(data, samplerate):
                sounddevice.play(data, samplerate)

                # Poll for interruption while the output stream is active.
                while sounddevice.get_stream() and sounddevice.get_stream().active:
                    if self._interrupted.is_set():
                        sounddevice.stop()
                        return False
                    time.sleep(0.01)

            return not self._interrupted.is_set()

        except Exception:
            # Fallback to standard app.voice.tts._play_audio_file
            if self._interrupted.is_set():
                return False
            from app.voice.tts import _play_audio_file
            try:
                _play_audio_file(path)
                return not self._interrupted.is_set()
            except Exception as exc:
                logger.warning("Audio playback failed: %s", exc)
                return False
        finally:
            self._current_audio_file = None

    def _synthesize_chunk_to_temp(self, chunk: TextChunk, provider: TTSProvider) -> tuple[Optional[str], float]:
        """
        Synthesizes chunk text into a unique temporary MP3 file.
        Returns (temp_path, latency_seconds).
        """
        if self._interrupted.is_set():
            return None, 0.0

        handle, tmp_path = tempfile.mkstemp(prefix=f"cyber_chunk_{chunk.index}_", suffix=".mp3")
        os.close(handle)

        start = time.perf_counter()
        try:
            chunk_text = chunk.text
            try:
                from app.voice.tts import normalize_for_speech_output, gurmukhi_to_deva, _is_indian_voice, _GURMUKHI_RE
                chunk_text = normalize_for_speech_output(chunk_text)
                if _is_indian_voice(getattr(provider, "voice", "")) or _GURMUKHI_RE.search(chunk_text):
                    chunk_text = gurmukhi_to_deva(chunk_text)
            except Exception:
                pass

            if hasattr(provider, "synthesize_to_file"):
                latency = provider.synthesize_to_file(chunk_text, tmp_path)
            else:
                provider.speak(chunk_text)
                latency = time.perf_counter() - start

            return tmp_path, latency
        except Exception as exc:
            logger.warning("Chunk %d synthesis error: %s", chunk.index, exc)
            try:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass
            return None, time.perf_counter() - start

    def _synthesize_with_retry(self, chunk: TextChunk, provider: TTSProvider) -> tuple[Optional[str], float]:
        """Synthesize a chunk, retrying once so a transient network blip
        does not cut Cyber off mid-reply."""
        path, latency = self._synthesize_chunk_to_temp(chunk, provider)
        if path or self._interrupted.is_set():
            return path, latency
        logger.warning("TTS: retrying chunk %d once.", chunk.index)
        return self._synthesize_chunk_to_temp(chunk, provider)

    def speak_async(
        self,
        text: str,
        *,
        tts_provider: Optional[TTSProvider] = None,
        first_chunk_max_chars: Optional[int] = None,
        on_first_audio: Optional[Callable[[float], None]] = None,
    ) -> threading.Thread:
        """
        Dispatches speak_text in a background daemon thread so UI endpoints or HTTP
        callers never block waiting for TTS audio to finish playing.
        """
        thread = threading.Thread(
            target=self.speak_text,
            args=(text,),
            kwargs={
                "tts_provider": tts_provider,
                "first_chunk_max_chars": first_chunk_max_chars,
                "on_first_audio": on_first_audio,
            },
            name="cyber_tts_async_thread",
            daemon=True,
        )
        thread.start()
        return thread

    def speak_text(
        self,
        text: str,
        *,
        tts_provider: Optional[TTSProvider] = None,
        first_chunk_max_chars: Optional[int] = None,
        on_first_audio: Optional[Callable[[float], None]] = None,
    ) -> bool:
        """
        Main entry point: chunks text and plays it out loud with pipelined synthesis.
        Returns True if played to completion, False if interrupted or failed.
        """
        if not text or not text.strip():
            return True

        # Every spoken reply becomes the HUD's latest reply (the speech
        # bubble used to stay on an older line for paths that never added a
        # conversation turn).
        try:
            from app.voice.state import voice_state
            voice_state.set_result(response=text.strip())
        except Exception:
            pass

        if os.environ.get("PYTEST_CURRENT_TEST") and tts_provider is None and self._tts_provider is None:
            return True

        provider = tts_provider or self.tts_provider
        first_chunk_chars = (
            first_chunk_max_chars
            if first_chunk_max_chars is not None
            else getattr(settings, "cyber_first_chunk_max_chars", 60)
        )

        from app.core.text_chunker import clean_text_for_speech
        clean = clean_text_for_speech(text) or text.strip()
        try:
            from app.voice.echo_guard import record_assistant_reply
            record_assistant_reply(clean)
        except Exception:
            pass
        now = time.monotonic()
        with self._lock:
            if clean and clean == self._last_spoken_text and (now - self._last_spoken_time < 2.0):
                logger.info("PlaybackController: duplicate speech suppressed for: %r", clean[:50])
                return True
            self._last_spoken_text = clean
            self._last_spoken_time = now

        if first_chunk_max_chars is None and len(clean) <= SINGLE_PASS_MAX_CHARS:
            # A normal Cyber reply (1-3 sentences) is spoken as ONE piece.
            # Synthesising it in several separate pieces made every piece
            # come out with its own tone/pace ("har line da bolan da tareeka
            # vakhra"), plus a small gap between pieces. Long replies still
            # stream in chunks so the first words start quickly.
            chunks = [TextChunk(text=clean, is_first=True, is_final=True, index=0)]
        else:
            chunks = chunk_text_for_speech(clean, first_chunk_max_chars=first_chunk_chars)
        if not chunks:
            return True

        with PlaybackController._process_speech_lock:
            with self._lock:
                self._interrupted.clear()
                self._is_speaking = True

            voice_state.set_state(VoiceState.SPEAKING)
            voice_state.set_chunk_progress(0, len(chunks))
            temp_files_to_clean: list[str] = []
            overall_start = time.perf_counter()

            try:
                # 1. Synthesize the first chunk
                first_chunk = chunks[0]
                tmp_path_0, _ = self._synthesize_with_retry(first_chunk, provider)
                if self._interrupted.is_set():
                    return False
                if not tmp_path_0 and len(chunks) == 1:
                    return False
                skipped = 0

                if tmp_path_0:
                    temp_files_to_clean.append(tmp_path_0)
                first_audio_latency = time.perf_counter() - overall_start
                logger.info(
                    "TTS first audio ready in %.2fs (%d chunk(s), %d chars).",
                    first_audio_latency, len(chunks), len(text),
                )

                # Telemetry: first audio ready
                voice_state.set_speaking_start(first_audio_latency)
                if on_first_audio:
                    on_first_audio(first_audio_latency)

                # 2. Pipelined playback loop
                next_future: Optional[Future] = None

                for i, chunk in enumerate(chunks):
                    if self._interrupted.is_set():
                        return False

                    voice_state.set_chunk_progress(i + 1, len(chunks))

                    # Determine audio path for current chunk
                    if i == 0:
                        current_path = tmp_path_0
                    else:
                        if next_future is None:
                            current_path, _ = self._synthesize_with_retry(chunk, provider)
                        else:
                            current_path, _ = next_future.result()
                            next_future = None
                            if not current_path and not self._interrupted.is_set():
                                current_path, _ = self._synthesize_with_retry(chunk, provider)
                        if current_path:
                            temp_files_to_clean.append(current_path)

                    if self._interrupted.is_set():
                        return False
                    if not current_path:
                        # One bad chunk must not silence the rest of the
                        # reply: log it loudly and carry on with the next.
                        skipped += 1
                        logger.error(
                            "TTS: chunk %d/%d could not be spoken, skipping it: %r",
                            i + 1, len(chunks), chunk.text[:80],
                        )
                        continue

                    # Launch pre-synthesis of next chunk concurrently in background
                    if i + 1 < len(chunks) and not self._interrupted.is_set():
                        next_chunk = chunks[i + 1]
                        next_future = self._executor.submit(
                            self._synthesize_chunk_to_temp, next_chunk, provider
                        )
                    else:
                        next_future = None

                    # Play current chunk
                    played = self._play_single_file(current_path)
                    if not played or self._interrupted.is_set():
                        return False

                    # Apply prosodic natural pause between chunks (unless final chunk or interrupted)
                    if not chunk.is_final and not self._interrupted.is_set():
                        interrupted_during_pause = self._interrupted.wait(timeout=chunk.pause_duration)
                        if interrupted_during_pause:
                            return False

                return skipped == 0

            finally:
                self._last_playback_end_time = time.monotonic()
                voice_state.set_speaking_end()
                # interrupt() already moved the state to LISTENING (barge-in);
                # don't overwrite that with STANDBY.
                if not self._interrupted.is_set():
                    voice_state.set_state(VoiceState.STANDBY)
                with self._lock:
                    self._is_speaking = False

                # Cleanup temp audio files
                for p in temp_files_to_clean:
                    try:
                        if os.path.exists(p):
                            os.unlink(p)
                    except OSError:
                        pass


_DEFAULT_CONTROLLER: Optional[PlaybackController] = None
_CONTROLLER_LOCK = threading.Lock()


def get_playback_controller() -> PlaybackController:
    global _DEFAULT_CONTROLLER
    with _CONTROLLER_LOCK:
        if _DEFAULT_CONTROLLER is None:
            _DEFAULT_CONTROLLER = PlaybackController()
        return _DEFAULT_CONTROLLER


def reset_playback_controller() -> None:
    global _DEFAULT_CONTROLLER
    with _CONTROLLER_LOCK:
        if _DEFAULT_CONTROLLER is not None:
            _DEFAULT_CONTROLLER.interrupt()
            _DEFAULT_CONTROLLER = None
    voice_state.set_state(VoiceState.STANDBY)
