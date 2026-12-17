"""
Microphone capture for CYBER AI.

Uses `sounddevice` (PortAudio bindings) rather than PyAudio because it
ships prebuilt wheels for Windows — no compiler / Visual C++ build tools
needed to `pip install` it.

faster-whisper wants mono float32 audio at 16kHz, but not every Windows
input device actually supports opening a stream at 16kHz/mono — many
Realtek/USB devices only expose their native rate (commonly 44100Hz or
48000Hz) to PortAudio, and asking for anything else fails to *open* the
stream at all (PaErrorCode -9996 "Invalid device"), which is a
capability mismatch, not a broken or wrong device index. So instead of
hard-coding 16kHz mono, this module:

  1. Queries the selected device's capabilities (`query_devices`).
  2. Probes a short list of candidate (samplerate, channels)
     combinations with `check_input_settings` and records using the
     first one that's actually supported.
  3. Resamples to 16kHz mono afterwards if the device recorded at a
     different rate, so every caller downstream (STT) still always
     gets consistent 16kHz mono audio.

`sounddevice` is imported lazily inside functions, not at module load
time, so the rest of the app (dashboard, tests) can still import this
module even before voice dependencies are installed.
"""
from __future__ import annotations

import time
from collections import deque
from math import gcd
from threading import Condition

import numpy as np

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.voice.errors import MicrophoneUnavailableError, NoSpeechDetectedError

logger = get_logger("voice.microphone")

SAMPLE_RATE = 16_000
CHANNELS = 1

# RMS amplitude threshold below which a recording is treated as silence.
# Set to 0.012 so laptop fan/room noise (typically 0.005–0.010 RMS) triggers
# dynamic silence cutoff instead of running to the hard duration ceiling.
SILENCE_RMS_THRESHOLD = 0.012
# How long a pause (after speech started) ends the recording. 700ms cuts off
# cleanly after the user finishes speaking without chopping sentences in half.
DEFAULT_SILENCE_TIMEOUT_MS = 700
SPEECH_RMS_THRESHOLD = 0.015
MIN_SPEECH_DURATION_S = 0.20


def list_input_devices() -> list[dict]:
    """Return available input devices. Never raises — an empty list plus
    a logged warning is returned if PortAudio itself can't be queried."""
    try:
        import sounddevice as sd
    except Exception as exc:  # pragma: no cover - exercised on real hardware
        logger.warning("sounddevice not available: %s", exc)
        return []

    try:
        devices = sd.query_devices()
    except Exception as exc:  # pragma: no cover
        logger.warning("Could not query audio devices: %s", exc)
        return []

    return [
        {
            "index": i,
            "name": d.get("name", f"device {i}"),
            "max_input_channels": d.get("max_input_channels", 0),
        }
        for i, d in enumerate(devices)
        if d.get("max_input_channels", 0) > 0
    ]


def resolve_device_index(interactive: bool) -> int | None:
    """
    Decide which input device to record from, in this order:

    1. VOICE_INPUT_DEVICE (or the legacy MIC_DEVICE_INDEX) from .env, if
       it names a currently-detected device index.
    2. If `interactive` is True (CLI use) and nothing valid is configured,
       ask the user to pick one via `_prompt_for_device`.
    3. Otherwise (e.g. a dashboard HTTP request, where we cannot block on
       stdin), fall back to `None`, which tells sounddevice to use the
       system's default input device.

    Never raises — an unusable configured value is logged and treated as
    "not configured" rather than crashing the pipeline.
    """
    configured = (settings.voice_input_device or "").strip()
    if configured:
        if not configured.isdigit() and not (configured.startswith("-") and configured[1:].isdigit()):
            logger.warning(
                "VOICE_INPUT_DEVICE=%r is not a valid device number; ignoring it.", configured
            )
        else:
            idx = int(configured)
            devices = list_input_devices()
            valid_indices = {d["index"] for d in devices}
            if not devices or idx in valid_indices:
                # If we couldn't query devices at all, trust the config
                # rather than blocking usage entirely.
                return idx
            logger.warning(
                "VOICE_INPUT_DEVICE=%s is not a currently detected input "
                "device; ignoring it. Available: %s",
                idx, sorted(valid_indices),
            )

    if interactive:
        return _prompt_for_device()
    return None


def _prompt_for_device(max_attempts: int = 3) -> int | None:
    """
    Interactive, CLI-only device picker. Lists devices, asks for a
    numeric index, and re-prompts (rather than crashing or mis-parsing)
    on anything that isn't one of the listed numbers — including someone
    typing a device *name* instead of its number.
    """
    devices = list_input_devices()
    if not devices:
        print("[WARN] No input devices detected — using system default microphone.")
        return None

    print("\nAvailable input devices:")
    for d in devices:
        print(f"   [{d['index']}] {d['name']}")

    valid_indices = {d["index"] for d in devices}

    for attempt in range(max_attempts):
        raw = input("\nEnter microphone device number: ").strip()

        if not raw:
            print("[WARN] No input given — using system default microphone.")
            return None

        if not raw.isdigit():
            print(
                f"[INVALID] '{raw}' is not a device number. "
                f"Enter one of: {sorted(valid_indices)}"
            )
            continue

        idx = int(raw)
        if idx not in valid_indices:
            print(f"[INVALID] Device {idx} was not in the list. Enter one of: {sorted(valid_indices)}")
            continue

        return idx

    print("[WARN] Too many invalid attempts — using system default microphone.")
    return None


def _suggest_devices() -> str:
    devices = list_input_devices()
    if not devices:
        return "No other input devices were detected either."
    listing = ", ".join(f"[{d['index']}] {d['name']}" for d in devices)
    return f"Try one of the detected input devices instead: {listing}"


def _query_device_info(device_index: int | None) -> dict | None:
    """
    Return sounddevice's info dict for `device_index`, or for the
    resolved system-default input device if `device_index` is None.
    Returns None (rather than raising) if it can't be determined — the
    caller falls back to conservative candidate configs in that case
    instead of failing outright.
    """
    import sounddevice as sd

    try:
        if device_index is None:
            default_in = None
            try:
                default_in = sd.default.device[0]
            except Exception:
                pass
            if default_in is None or default_in < 0:
                return None
            return dict(sd.query_devices(default_in))
        return dict(sd.query_devices(device_index))
    except Exception as exc:
        logger.warning("Could not query device info for index %s: %s", device_index, exc)
        return None


def _candidate_configs(info: dict | None) -> list[tuple[int, int]]:
    """
    Ordered list of (samplerate, channels) combinations to try, cheapest
    (no resampling needed) first. Mono is always preferred; a second
    channel count is only tried as a fallback for devices that refuse to
    open in mono.
    """
    if info:
        default_sr = info.get("default_samplerate") or SAMPLE_RATE
        max_channels = max(1, int(info.get("max_input_channels") or 1))
    else:
        default_sr = SAMPLE_RATE
        max_channels = 2

    samplerates: list[int] = []
    for sr in (SAMPLE_RATE, int(round(default_sr)), 44_100, 48_000, 32_000, 8_000):
        if sr > 0 and sr not in samplerates:
            samplerates.append(sr)

    channel_options = [1]
    if max_channels > 1:
        channel_options.append(min(max_channels, 2))

    return [(sr, ch) for ch in channel_options for sr in samplerates]


def find_compatible_config(device_index: int | None) -> tuple[int, int, str]:
    """
    Determine a (samplerate, channels) combination this device can
    actually open, by probing candidates with `check_input_settings`
    rather than assuming 16kHz/mono always works.

    Returns (samplerate, channels, device_name).

    Raises MicrophoneUnavailableError, with the list of other detected
    devices, if the device has no input channels or nothing we tried
    can be opened.
    """
    try:
        import sounddevice as sd
    except Exception as exc:
        raise MicrophoneUnavailableError(
            "The 'sounddevice' package is not installed or PortAudio is "
            "missing. Run: pip install sounddevice"
        ) from exc

    info = _query_device_info(device_index)
    device_label = device_index if device_index is not None else "default"
    device_name = (info or {}).get("name", "system default")

    if info is not None and int(info.get("max_input_channels") or 0) <= 0:
        raise MicrophoneUnavailableError(
            f"Device {device_label} ('{device_name}') has no input channels "
            f"— it looks like an output-only device. {_suggest_devices()}"
        )

    tried: list[str] = []
    for samplerate, channels in _candidate_configs(info):
        try:
            sd.check_input_settings(
                device=device_index, channels=channels, samplerate=samplerate, dtype="float32"
            )
            logger.info(
                "Device %s ('%s') supports samplerate=%dHz channels=%d — using this configuration.",
                device_label, device_name, samplerate, channels,
            )
            return samplerate, channels, device_name
        except Exception as exc:
            tried.append(f"{samplerate}Hz/{channels}ch ({exc})")
            logger.debug(
                "Device %s config samplerate=%d channels=%d not supported: %s",
                device_label, samplerate, channels, exc,
            )
            continue

    raise MicrophoneUnavailableError(
        f"Could not find a recording configuration device {device_label} "
        f"('{device_name}') will accept. Tried: {'; '.join(tried)}. "
        f"{_suggest_devices()}"
    )


def resample_audio(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """
    Resample mono float32 audio from `orig_sr` to `target_sr`.

    Prefers `scipy.signal.resample_poly` (proper anti-aliased,
    polyphase resampling); falls back to plain linear interpolation if
    scipy isn't installed, which is lower quality but keeps the voice
    pipeline working rather than failing outright.
    """
    if orig_sr == target_sr or audio.size == 0:
        return audio.astype(np.float32)

    try:
        from scipy.signal import resample_poly

        g = gcd(int(orig_sr), int(target_sr))
        up, down = int(target_sr) // g, int(orig_sr) // g
        resampled = resample_poly(audio, up, down)
        return resampled.astype(np.float32)
    except ImportError:
        logger.warning(
            "scipy is not installed; falling back to linear-interpolation "
            "resampling (pip install scipy for better quality)."
        )
    except Exception as exc:
        logger.warning("scipy resample failed (%s); falling back to linear interpolation.", exc)

    duration = audio.size / float(orig_sr)
    target_len = max(1, int(round(duration * target_sr)))
    orig_idx = np.linspace(0, audio.size - 1, num=audio.size)
    target_idx = np.linspace(0, audio.size - 1, num=target_len)
    return np.interp(target_idx, orig_idx, audio).astype(np.float32)


def _run_progress_loop(duration_seconds: float, on_progress, tick: float = 1.0) -> None:
    """
    While a single continuous `sd.rec()` call is filling its buffer in
    the background, periodically call `on_progress(elapsed, total)` so a
    caller can show a live "N seconds remaining" countdown. This does
    NOT start, stop, or split the recording — it only watches the clock
    alongside the one recording already in progress, so a 10+ second
    listen stays one continuous capture rather than several short ones.

    No-op if `on_progress` is None.
    """
    if on_progress is None:
        return

    import time

    start = time.monotonic()
    while True:
        elapsed = min(duration_seconds, time.monotonic() - start)
        try:
            on_progress(elapsed, duration_seconds)
        except Exception:
            logger.debug("on_progress callback raised; ignoring.", exc_info=True)
        if elapsed >= duration_seconds:
            break
        time.sleep(min(tick, duration_seconds - elapsed))


# Audio kept before the freshest wake window when a stale backlog is skipped.
WAKE_BACKLOG_OVERLAP_SECONDS = 1.6


class WakeAudioBuffer:
    """A bounded standby input stream that keeps recording during local STT."""

    def __init__(self, device_index: int | None) -> None:
        self.device_index = device_index
        self._received = Condition()
        # Ten 100 ms blocks per second. Keep at most eight seconds of audio.
        self._blocks = deque(maxlen=80)
        self._stream = None
        self.dropped_backlog = False

    def _receive(self, audio, frames, timing, status) -> None:
        with self._received:
            self._blocks.append(audio.copy())
            self._received.notify()

    def _open(self) -> None:
        try:
            import sounddevice as sd

            rate, channels, _ = find_compatible_config(self.device_index)
            self._rate = rate
            self._block_size = max(1, round(rate / 10))
            self._stream = sd.InputStream(
                samplerate=rate, channels=channels, dtype="float32", device=self.device_index,
                blocksize=self._block_size, callback=self._receive,
            )
            self._stream.start()
        except Exception as exc:
            self.close()
            raise MicrophoneUnavailableError(f"Could not start wake microphone recording: {exc}") from exc

    def read(self, duration: float) -> np.ndarray:
        if self._stream is None:
            self._open()
        block_count = max(1, round(duration * self._rate / self._block_size))
        overlap_blocks = round(WAKE_BACKLOG_OVERLAP_SECONDS * self._rate / self._block_size)
        with self._received:
            ready = self._received.wait_for(lambda: len(self._blocks) >= block_count, timeout=duration + 1.0)
            # Slow wake STT (e.g. a video playing in the background) leaves
            # audio queued; reading it oldest-first keeps the wake loop up to
            # 8 s behind the mic, so "Cyber wake up" seems ignored. When more
            # than one extra window is queued, skip to the freshest audio
            # (window + overlap, contiguous) and tell the caller.
            self.dropped_backlog = ready and len(self._blocks) > 2 * block_count
            if self.dropped_backlog:
                keep = block_count + overlap_blocks
                skipped = len(self._blocks) - keep
                blocks = list(self._blocks)[-keep:]
                self._blocks.clear()
            elif ready:
                blocks = [self._blocks.popleft() for _ in range(block_count)]
        if self.dropped_backlog:
            logger.info("Wake mic: skipped %.1fs of stale audio to catch up.", skipped * self._block_size / self._rate)
        if not ready:
            self.close()
            raise MicrophoneUnavailableError("Wake microphone stopped delivering audio.")
        audio = np.concatenate(blocks, axis=0).mean(axis=1)
        if self._rate != SAMPLE_RATE:
            audio = resample_audio(audio, self._rate, SAMPLE_RATE)
        # The fixed recorder's whole-clip threshold rejected quiet, short wake phrases.
        # Use a lower floor here and let the wake STT's speech detector reject noise.
        if float(np.sqrt(np.mean(np.square(audio)))) < 0.003:
            raise NoSpeechDetectedError("No speech detected in the wake window.")
        return audio

    def close(self) -> None:
        stream, self._stream = self._stream, None
        try:
            if stream is not None:
                stream.close()
        finally:
            with self._received:
                self._blocks.clear()


def record_audio_stream(
    duration_seconds: float = 10.0,
    device_index: int | None = None,
    on_progress=None,
    *,
    silence_timeout_ms: int = DEFAULT_SILENCE_TIMEOUT_MS,
    initial_timeout_s: float | None = None,
    speech_rms_threshold: float = SPEECH_RMS_THRESHOLD,
    silence_rms_threshold: float = SILENCE_RMS_THRESHOLD,
) -> np.ndarray:
    """
    Record audio with real-time streaming silence detection via sounddevice.InputStream.

    - Pre-roll ring buffer (300ms) preserves initial speech onset.
    - Speech-onset gate: if no speech is detected within initial_timeout_s
      (default 5.0s, configured via VOICE_INITIAL_TIMEOUT_SECONDS), stops recording
      early and raises NoSpeechDetectedError.
    - Rolling silence cutoff: once speech begins, recording cuts off as soon as
      consecutive silence reaches silence_timeout_ms (default 1200ms).
    - Hard ceiling: unconditionally stops at duration_seconds (default 10.0s).
    - Mutex: verifies get_playback_controller().is_speaking() before opening stream.
    - Returns resampled 16kHz mono float32 numpy array.
    """
    if initial_timeout_s is None:
        initial_timeout_s = getattr(settings, "voice_initial_timeout_seconds", 5.0)
    try:
        import sounddevice as sd
    except Exception as exc:
        raise MicrophoneUnavailableError(
            "The 'sounddevice' package is not installed or PortAudio is "
            "missing. Run: pip install sounddevice"
        ) from exc

    # Avoid capturing Cyber's own voice: if playback is currently active, wait
    # up to 5.0 seconds for speech playback to finish before opening mic stream.
    try:
        from app.core.playback_controller import get_playback_controller

        controller = get_playback_controller()
        if controller.is_speaking():
            wait_start = time.monotonic()
            while controller.is_speaking() and (time.monotonic() - wait_start < 5.0):
                time.sleep(0.05)
    except Exception as exc:
        logger.debug("Playback controller check in record_audio_stream skipped: %s", exc)

    samplerate, channels, device_name = find_compatible_config(device_index)

    logger.info(
        "Dynamic recording stream from '%s' (device=%s): samplerate=%dHz, channels=%d, "
        "max_duration=%.1fs, silence_cutoff=%dms, initial_timeout=%.1fs.",
        device_name, device_index if device_index is not None else "default",
        samplerate, channels, duration_seconds, silence_timeout_ms, initial_timeout_s,
    )

    import collections

    block_duration = 0.05  # 50ms blocks
    block_frames = max(1, int(round(block_duration * samplerate)))
    max_pre_roll_blocks = max(1, int(round(0.5 / block_duration)))  # 500ms
    pre_roll: collections.deque = collections.deque(maxlen=max_pre_roll_blocks)

    recorded_blocks: list[np.ndarray] = []
    speech_started = False
    speech_duration_s = 0.0
    consecutive_silence_s = 0.0
    silence_limit_s = silence_timeout_ms / 1000.0

    total_frames_read = 0
    max_total_frames = int(round(duration_seconds * samplerate))
    initial_timeout_frames = int(round(initial_timeout_s * samplerate))

    start_time = time.monotonic()
    last_progress_tick = 0.0

    try:
        with sd.InputStream(
            samplerate=samplerate,
            channels=channels,
            dtype="float32",
            device=device_index,
            blocksize=block_frames,
        ) as stream:
            start_time = time.monotonic()
            while True:
                now = time.monotonic()
                wall_elapsed = now - start_time
                audio_elapsed = total_frames_read / float(samplerate)
                elapsed = max(wall_elapsed, audio_elapsed)

                if total_frames_read >= max_total_frames or wall_elapsed >= duration_seconds:
                    logger.info("Dynamic recording reached hard ceiling %.1fs", duration_seconds)
                    break

                if on_progress is not None and (now - last_progress_tick >= 0.5):
                    last_progress_tick = now
                    try:
                        on_progress(min(elapsed, duration_seconds), duration_seconds)
                    except Exception:
                        pass

                try:
                    data, overflowed = stream.read(block_frames)
                except Exception as exc:
                    raise MicrophoneUnavailableError(
                        f"Recording stream from '{device_name}' failed before completing: {exc}. {_suggest_devices()}"
                    ) from exc

                total_frames_read += data.shape[0]
                mono = data.mean(axis=1) if channels > 1 else data.reshape(-1)
                rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
                actual_block_sec = mono.size / float(samplerate)

                if not speech_started:
                    if rms >= speech_rms_threshold:
                        speech_started = True
                        recorded_blocks.extend(pre_roll)
                        recorded_blocks.append(data)
                        speech_duration_s += actual_block_sec
                        consecutive_silence_s = 0.0
                        logger.debug("Speech onset detected at %.2fs (RMS=%.4f)", elapsed, rms)
                    else:
                        pre_roll.append(data)
                        if (now - start_time) >= initial_timeout_s or total_frames_read >= initial_timeout_frames:
                            logger.info("No speech detected within initial timeout %.1fs", initial_timeout_s)
                            raise NoSpeechDetectedError(
                                "Recording finished but no speech was detected within the initial timeout. "
                                "Check your microphone volume and Windows privacy settings."
                            )
                else:
                    recorded_blocks.append(data)
                    if rms < silence_rms_threshold:
                        consecutive_silence_s += actual_block_sec
                        if consecutive_silence_s >= silence_limit_s and speech_duration_s >= MIN_SPEECH_DURATION_S:
                            logger.info(
                                "Dynamic recording cutoff: silence detected for %.2fs after speech (total elapsed %.2fs)",
                                consecutive_silence_s, max(wall_elapsed, audio_elapsed),
                            )
                            break
                    else:
                        speech_duration_s += actual_block_sec
                        consecutive_silence_s = 0.0

    except NoSpeechDetectedError:
        raise
    except MicrophoneUnavailableError:
        raise
    except Exception as exc:
        raise MicrophoneUnavailableError(
            f"Could not open recording stream on '{device_name}' at samplerate={samplerate}Hz: {exc}. {_suggest_devices()}"
        ) from exc

    if not recorded_blocks:
        raise NoSpeechDetectedError(
            "Recording finished but no speech was detected. "
            "Check your microphone volume and Windows privacy settings."
        )

    full_audio = np.concatenate(recorded_blocks, axis=0)
    audio = full_audio.mean(axis=1) if channels > 1 else full_audio.reshape(-1)
    audio = audio.astype(np.float32)

    if samplerate != SAMPLE_RATE:
        logger.info("Resampling captured audio from %dHz to %dHz for speech-to-text.", samplerate, SAMPLE_RATE)
        audio = resample_audio(audio, samplerate, SAMPLE_RATE)

    overall_rms = float(np.sqrt(np.mean(np.square(audio)))) if audio.size else 0.0
    if overall_rms < min(silence_rms_threshold, 0.0018):
        raise NoSpeechDetectedError(
            "Recording finished but no speech was detected (audio was silent). "
            "Check your microphone volume and Windows privacy settings."
        )

    # Diagnostic summary (item 9): captured duration/sample count/energy
    # only -- never the audio content itself -- so a log review can tell
    # "a real, non-trivial amount of audio was captured" apart from "the
    # STT layer was handed something that was basically empty/silent"
    # without needing to inspect any recording.
    logger.info(
        "Dynamic recording captured: duration=%.2fs samples=%d rms=%.4f (silence_threshold=%.4f)",
        audio.size / float(SAMPLE_RATE), audio.size, overall_rms, silence_rms_threshold,
    )

    if on_progress is not None:
        try:
            total_sec = audio.size / float(SAMPLE_RATE)
            on_progress(total_sec, total_sec)
        except Exception:
            pass

    return audio


def record_audio(
    duration_seconds: float,
    device_index: int | None = None,
    on_progress=None,
    *,
    dynamic: bool = False,
    silence_timeout_ms: int = DEFAULT_SILENCE_TIMEOUT_MS,
    initial_timeout_s: float | None = None,
    speech_rms_threshold: float = SPEECH_RMS_THRESHOLD,
    silence_rms_threshold: float = SILENCE_RMS_THRESHOLD,
) -> np.ndarray:
    """
    Record `duration_seconds` of audio from `device_index` (or the
    system default if None). When `dynamic=True`, uses `record_audio_stream`
    with dynamic silence detection. When `dynamic=False` (default), records
    as ONE continuous capture and returns mono float32 audio at 16kHz.

    `on_progress`, if given, is called periodically as
    `on_progress(elapsed_seconds, total_seconds)` while that single
    recording is in progress (e.g. to drive a countdown display) - it
    never causes the recording to stop and restart.

    Raises:
        MicrophoneUnavailableError: no usable device, or no
            (samplerate, channels) combination the device accepts.
        NoSpeechDetectedError: recording succeeded but was effectively silent.
    """
    if initial_timeout_s is None:
        initial_timeout_s = getattr(settings, "voice_initial_timeout_seconds", 5.0)
    if dynamic:
        try:
            return record_audio_stream(
                duration_seconds=duration_seconds,
                device_index=device_index,
                on_progress=on_progress,
                silence_timeout_ms=silence_timeout_ms,
                initial_timeout_s=initial_timeout_s,
                speech_rms_threshold=speech_rms_threshold,
                silence_rms_threshold=silence_rms_threshold,
            )
        except TypeError:
            return record_audio_stream(
                duration_seconds=duration_seconds,
                device_index=device_index,
                on_progress=on_progress,
                silence_timeout_ms=silence_timeout_ms,
                initial_timeout_s=initial_timeout_s,
            )
    try:
        import sounddevice as sd
    except Exception as exc:
        raise MicrophoneUnavailableError(
            "The 'sounddevice' package is not installed or PortAudio is "
            "missing. Run: pip install sounddevice"
        ) from exc

    # Avoid capturing Cyber's own voice: if playback is currently active, wait
    # up to 5.0 seconds for speech playback to finish before opening mic stream.
    try:
        from app.core.playback_controller import get_playback_controller

        controller = get_playback_controller()
        if controller.is_speaking():
            wait_start = time.monotonic()
            while controller.is_speaking() and (time.monotonic() - wait_start < 5.0):
                time.sleep(0.05)
    except Exception as exc:
        logger.debug("Playback controller check in record_audio skipped: %s", exc)

    samplerate, channels, device_name = find_compatible_config(device_index)

    logger.info(
        "Recording %.1fs from '%s' (device=%s): samplerate=%dHz, channels=%d "
        "— one continuous capture.",
        duration_seconds, device_name, device_index if device_index is not None else "default",
        samplerate, channels,
    )

    try:
        # A single sd.rec() call for the FULL duration. It records into
        # one buffer in the background; the progress loop below only
        # watches the clock while that one recording runs, and sd.wait()
        # blocks until that same recording finishes.
        recording = sd.rec(
            int(round(duration_seconds * samplerate)),
            samplerate=samplerate,
            channels=channels,
            dtype="float32",
            device=device_index,
        )
    except Exception as exc:
        raise MicrophoneUnavailableError(
            f"Could not start recording from '{device_name}' at samplerate={samplerate}Hz, "
            f"channels={channels}: {exc}. {_suggest_devices()}"
        ) from exc

    _run_progress_loop(duration_seconds, on_progress)

    try:
        sd.wait()
    except Exception as exc:
        raise MicrophoneUnavailableError(
            f"Recording from '{device_name}' failed before completing: {exc}. {_suggest_devices()}"
        ) from exc

    audio = np.asarray(recording, dtype=np.float32)
    audio = audio.mean(axis=1) if channels > 1 else audio.reshape(-1)

    if samplerate != SAMPLE_RATE:
        logger.info("Resampling captured audio from %dHz to %dHz for speech-to-text.", samplerate, SAMPLE_RATE)
        audio = resample_audio(audio, samplerate, SAMPLE_RATE)

    rms = float(np.sqrt(np.mean(np.square(audio.astype(np.float64))))) if audio.size else 0.0
    if rms < SILENCE_RMS_THRESHOLD:
        raise NoSpeechDetectedError(
            "Recording finished but no speech was detected (audio was silent). "
            "Check your microphone volume and Windows privacy settings "
            "(Settings > Privacy & security > Microphone)."
        )

    return audio


def save_debug_wav(audio: np.ndarray, path: str) -> None:
    """Optional: dump a recording to disk for troubleshooting. Uses only
    the stdlib `wave` module — no extra dependency."""
    import wave

    pcm16 = np.clip(audio, -1.0, 1.0)
    pcm16 = (pcm16 * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())
