"""
Phase 2 tests: voice state machine, pipeline orchestration (with fake
mic/STT/TTS — no real hardware or models required), and the dashboard's
voice endpoints. Run with:

    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from types import SimpleNamespace  # noqa: E402

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import types  # noqa: E402

from app.core.config import Settings, settings  # noqa: E402
import app.voice.microphone as micmod  # noqa: E402
from app.voice.microphone import (  # noqa: E402
    _prompt_for_device,
    _run_progress_loop,
    find_compatible_config,
    record_audio,
    resample_audio,
    resolve_device_index,
)
from app.voice.errors import (  # noqa: E402
    MicrophoneUnavailableError,
    NoSpeechDetectedError,
    SpeechToTextError,
    TextToSpeechError,
)
import app.voice.pipeline as pipeline_mod  # noqa: E402
from app.voice.pipeline import run_voice_test  # noqa: E402
from app.voice.state import VoiceState, VoiceStateHolder, voice_state  # noqa: E402
from app.dashboard.server import app  # noqa: E402


# ---------- fakes (no real audio hardware / models involved) ----------

class FakeSTT:
    def __init__(self, text="cyber open chrome"):
        self.text = text

    def transcribe(self, audio):
        return self.text


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FakeCommandContext:
    """Phase 4: a fake app.ai.commands.CommandContext so pipeline-level
    tests can exercise real command dispatch without actually launching
    applications, opening URLs, or touching the filesystem."""

    def __init__(self, status=None, now_value=None):
        import datetime as _dt

        self.opened_apps = []
        self.opened_urls = []
        self.opened_folders = []
        self._status = status or {"cpu_percent": 12.0, "ram_percent": 34.0, "disk_percent": 56.0}
        self._now = now_value or _dt.datetime(2026, 1, 1, 9, 5)

    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)

    def open_folder(self, path):
        self.opened_folders.append(path)

    def downloads_path(self):
        return "/fake/home/Downloads"

    def get_system_status(self):
        return self._status

    def now(self):
        return self._now


def fake_record_ok(duration, device_index=None, on_progress=None):
    return np.zeros(int(duration * 16_000), dtype=np.float32)


def fake_record_no_mic(duration, device_index=None, on_progress=None):
    raise MicrophoneUnavailableError("no input device found")


def fake_record_silence(duration, device_index=None, on_progress=None):
    raise NoSpeechDetectedError("silence")


FAKE_DEVICES = [
    {"index": 4, "name": "USB Headset Mic", "max_input_channels": 1},
    {"index": 21, "name": "Microphone (Realtek HD Audio Mic input)", "max_input_channels": 2},
]


def make_fake_query_devices(devices_by_index: dict):
    """A stand-in for sounddevice.query_devices with the real dual
    signature: query_devices() -> list of all devices,
    query_devices(i) -> single device dict."""

    def _query(device=None, kind=None):
        if device is None:
            return list(devices_by_index.values())
        if device not in devices_by_index:
            raise Exception(f"Invalid device index {device}")
        return devices_by_index[device]

    return _query


def install_fake_sounddevice(
    monkeypatch,
    *,
    query_devices=None,
    check_input_settings=None,
    default_device=(-1, -1),
    rec=None,
    wait=None,
):
    """
    Inject a fake `sounddevice` module directly into sys.modules. This
    works regardless of whether the real `sounddevice`/PortAudio can be
    imported at all in the test environment (it can't in this cloud
    sandbox — no audio hardware) because Python's import machinery
    checks sys.modules before touching disk, and every call site in
    app.voice.microphone does a lazy `import sounddevice as sd`.
    """
    fake = types.SimpleNamespace()
    fake.query_devices = query_devices or (lambda device=None, kind=None: [])
    fake.check_input_settings = check_input_settings or (lambda **kw: None)
    fake.default = types.SimpleNamespace(device=default_device)
    fake.rec = rec or (lambda frames, **kw: np.zeros((frames, kw.get("channels", 1)), dtype=np.float32))
    fake.wait = wait or (lambda: None)
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return fake


# ---------------------------- state tests ----------------------------

def test_voice_state_defaults_to_standby():
    holder = VoiceStateHolder()
    snap = holder.snapshot()
    assert snap["state"] == VoiceState.STANDBY.value
    assert snap["last_transcript"] == ""


def test_voice_state_transitions_and_error():
    holder = VoiceStateHolder()
    holder.set_state(VoiceState.LISTENING)
    assert holder.snapshot()["state"] == VoiceState.LISTENING.value
    holder.set_error("boom")
    snap = holder.snapshot()
    assert snap["state"] == VoiceState.ERROR.value
    assert snap["last_error"] == "boom"


def test_voice_state_error_settles_back_to_standby(monkeypatch):
    import app.voice.state as state_mod

    holder = VoiceStateHolder()
    holder.set_error("boom")
    monkeypatch.setattr(state_mod, "ERROR_HOLD_SECONDS", -1.0)
    snap = holder.snapshot()
    assert snap["state"] == VoiceState.STANDBY.value
    assert snap["last_error"] == "boom"


# --------------------------- pipeline tests ---------------------------

def test_pipeline_happy_path():
    """
    As of Phase 4, the pipeline's 'respond' step is real (allowlisted)
    command execution, not a fixed echo — see app/ai/commands.py. This
    also proves the pipeline -> orchestrator -> command wiring end to
    end with a fake CommandContext so nothing real gets launched.
    """
    tts = FakeTTS()
    ctx = FakeCommandContext()
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT("cyber open chrome"),
        tts_provider=tts,
        command_context=ctx,
    )
    assert result.ok is True
    assert result.response == "Opening Chrome."
    assert ctx.opened_apps == ["chrome"]
    assert tts.spoken == [result.response]


def test_pipeline_handles_missing_microphone():
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_no_mic,
        stt_provider=FakeSTT(),
        tts_provider=FakeTTS(),
    )
    assert result.ok is False
    assert "no input device" in result.error


def test_pipeline_handles_silence():
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_silence,
        stt_provider=FakeSTT(),
        tts_provider=FakeTTS(),
    )
    assert result.ok is False
    assert "silence" in result.error


def test_pipeline_handles_empty_transcript_gracefully():
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT(""),
        tts_provider=FakeTTS(),
    )
    assert result.ok is True
    assert "didn't catch" in result.response


def test_pipeline_passes_selected_device_index_to_record_fn():
    captured = {}

    def spying_record_fn(duration, device_index=None, on_progress=None):
        captured["device_index"] = device_index
        return np.zeros(int(duration * 16_000), dtype=np.float32)

    run_voice_test(
        duration_seconds=1,
        device_index=21,
        record_fn=spying_record_fn,
        stt_provider=FakeSTT("hello"),
        tts_provider=FakeTTS(),
    )
    assert captured["device_index"] == 21


def test_pipeline_does_not_speak_when_speak_false():
    tts = FakeTTS()
    run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT("test"),
        tts_provider=tts,
        speak=False,
    )
    assert tts.spoken == []


class RaisingSTT:
    def transcribe(self, audio):
        raise SpeechToTextError("model failed to load")


def test_pipeline_handles_stt_failure():
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=RaisingSTT(),
        tts_provider=FakeTTS(),
    )
    assert result.ok is False
    assert "model failed to load" in result.error


class RaisingTTS:
    def speak(self, text):
        raise TextToSpeechError("no audio output device")


def test_pipeline_handles_tts_failure():
    result = run_voice_test(
        duration_seconds=1,
        record_fn=fake_record_ok,
        stt_provider=FakeSTT("hello"),
        tts_provider=RaisingTTS(),
    )
    assert result.ok is False
    assert "no audio output device" in result.error


# ------------------------ device selection tests ------------------------
# Regression coverage for: CLI listed devices but recorded immediately
# without prompting, so typing a device NAME got interpreted as a shell
# command. These tests exercise the actual bug scenario.

def test_resolve_device_index_uses_valid_configured_value(monkeypatch):
    monkeypatch.setattr(micmod, "settings", SimpleNamespace(voice_input_device="21"))
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    assert resolve_device_index(interactive=False) == 21


def test_resolve_device_index_ignores_invalid_configured_value_noninteractive(monkeypatch):
    monkeypatch.setattr(micmod, "settings", SimpleNamespace(voice_input_device="999"))
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    # Not interactive (e.g. the dashboard) -> falls back to system default
    # rather than crashing or hanging on input().
    assert resolve_device_index(interactive=False) is None


def test_resolve_device_index_blank_config_noninteractive_returns_default(monkeypatch):
    monkeypatch.setattr(micmod, "settings", SimpleNamespace(voice_input_device=""))
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    assert resolve_device_index(interactive=False) is None


def test_resolve_device_index_interactive_delegates_to_prompt_when_unconfigured(monkeypatch):
    monkeypatch.setattr(micmod, "settings", SimpleNamespace(voice_input_device=""))
    monkeypatch.setattr(micmod, "_prompt_for_device", lambda **kw: 21)
    assert resolve_device_index(interactive=True) == 21


def test_resolve_device_index_interactive_skips_prompt_when_configured(monkeypatch):
    prompted = {"called": False}

    def fake_prompt(**kw):
        prompted["called"] = True
        return 4

    monkeypatch.setattr(micmod, "settings", SimpleNamespace(voice_input_device="21"))
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    monkeypatch.setattr(micmod, "_prompt_for_device", fake_prompt)

    assert resolve_device_index(interactive=True) == 21
    assert prompted["called"] is False


def test_prompt_for_device_accepts_valid_numeric_choice(monkeypatch):
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    monkeypatch.setattr("builtins.input", lambda prompt="": "21")
    assert _prompt_for_device() == 21


def test_prompt_for_device_reprompts_on_device_name_instead_of_number(monkeypatch):
    """The exact bug reported: typing the mic's NAME instead of its number."""
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    responses = iter(["Microphone (Realtek HD Audio Mic input)", "21"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(responses))
    assert _prompt_for_device() == 21


def test_prompt_for_device_reprompts_on_out_of_range_number(monkeypatch):
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    responses = iter(["999", "4"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(responses))
    assert _prompt_for_device() == 4


def test_prompt_for_device_gives_up_after_max_attempts_without_crashing(monkeypatch):
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    monkeypatch.setattr("builtins.input", lambda prompt="": "not a number")
    assert _prompt_for_device(max_attempts=2) is None


def test_prompt_for_device_empty_input_uses_default(monkeypatch):
    monkeypatch.setattr(micmod, "list_input_devices", lambda: FAKE_DEVICES)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert _prompt_for_device() is None


def test_prompt_for_device_no_devices_returns_default_without_prompting(monkeypatch):
    monkeypatch.setattr(micmod, "list_input_devices", lambda: [])

    def fail_if_called(prompt=""):
        raise AssertionError("should not prompt when no devices are available")

    monkeypatch.setattr("builtins.input", fail_if_called)
    assert _prompt_for_device() is None


# -------------------- device capability / samplerate tests --------------------
# Regression coverage for: recording failed with
# "Error opening InputStream: Invalid device [PaErrorCode -9996]" because
# 16kHz/mono was assumed to always work instead of being probed first.

def test_find_compatible_config_prefers_16k_mono_when_supported(monkeypatch):
    devices = {22: {"name": "Realtek Mic", "max_input_channels": 2, "default_samplerate": 44100.0}}
    install_fake_sounddevice(
        monkeypatch,
        query_devices=make_fake_query_devices(devices),
        check_input_settings=lambda **kw: None,  # everything accepted
    )
    samplerate, channels, name = find_compatible_config(22)
    assert (samplerate, channels, name) == (16000, 1, "Realtek Mic")


def test_find_compatible_config_falls_back_when_16k_unsupported(monkeypatch):
    """The exact failure mode reported: the device rejects 16kHz but
    works fine at its own native/default samplerate."""
    devices = {22: {"name": "Realtek Mic", "max_input_channels": 2, "default_samplerate": 44100.0}}

    def fake_check(device=None, channels=None, samplerate=None, dtype=None):
        if samplerate != 44100:
            raise Exception("Error opening InputStream: Invalid device [PaErrorCode -9996]")

    install_fake_sounddevice(
        monkeypatch, query_devices=make_fake_query_devices(devices), check_input_settings=fake_check
    )
    samplerate, channels, name = find_compatible_config(22)
    assert samplerate == 44100
    assert channels == 1


def test_find_compatible_config_falls_back_to_stereo_when_mono_unsupported(monkeypatch):
    devices = {22: {"name": "Weird Mic", "max_input_channels": 2, "default_samplerate": 16000.0}}

    def fake_check(device=None, channels=None, samplerate=None, dtype=None):
        if channels != 2:
            raise Exception("mono not supported on this device")

    install_fake_sounddevice(
        monkeypatch, query_devices=make_fake_query_devices(devices), check_input_settings=fake_check
    )
    samplerate, channels, _ = find_compatible_config(22)
    assert channels == 2
    assert samplerate == 16000


def test_find_compatible_config_rejects_output_only_device(monkeypatch):
    devices = {5: {"name": "Speakers", "max_input_channels": 0, "default_samplerate": 48000.0}}
    install_fake_sounddevice(monkeypatch, query_devices=make_fake_query_devices(devices))
    with pytest.raises(MicrophoneUnavailableError, match="no input channels"):
        find_compatible_config(5)


def test_find_compatible_config_raises_with_device_suggestions_when_nothing_works(monkeypatch):
    devices = {
        22: {"name": "Broken Mic", "max_input_channels": 1, "default_samplerate": 44100.0},
        4: {"name": "USB Mic", "max_input_channels": 1, "default_samplerate": 48000.0},
    }

    def always_fails(**kw):
        raise Exception("Invalid device [PaErrorCode -9996]")

    install_fake_sounddevice(
        monkeypatch, query_devices=make_fake_query_devices(devices), check_input_settings=always_fails
    )
    with pytest.raises(MicrophoneUnavailableError) as exc_info:
        find_compatible_config(22)
    message = str(exc_info.value)
    assert "Broken Mic" in message
    assert "USB Mic" in message  # suggests the other detected device


def test_resample_audio_is_noop_at_same_rate():
    audio = np.linspace(-1, 1, 1000, dtype=np.float32)
    result = resample_audio(audio, 16000, 16000)
    assert len(result) == 1000
    assert np.allclose(result, audio)


def test_resample_audio_converts_length_correctly():
    audio = np.zeros(44100, dtype=np.float32)  # 1 second @ 44.1kHz
    result = resample_audio(audio, 44100, 16000)
    assert abs(len(result) - 16000) <= 2  # ~1 second @ 16kHz
    assert result.dtype == np.float32


def test_record_audio_resamples_when_device_only_supports_native_rate(monkeypatch):
    devices = {22: {"name": "Realtek Mic", "max_input_channels": 1, "default_samplerate": 44100.0}}

    def fake_check(device=None, channels=None, samplerate=None, dtype=None):
        if samplerate != 44100:
            raise Exception("Invalid device [PaErrorCode -9996]")

    t = np.linspace(0, 1, 44100, endpoint=False)
    loud_tone = (0.8 * np.sin(2 * np.pi * 440 * t)).astype(np.float32).reshape(-1, 1)

    def fake_rec(frames, samplerate=None, channels=None, dtype=None, device=None):
        return loud_tone[:frames]

    install_fake_sounddevice(
        monkeypatch,
        query_devices=make_fake_query_devices(devices),
        check_input_settings=fake_check,
        rec=fake_rec,
    )

    audio = record_audio(1.0, device_index=22)
    assert audio.dtype == np.float32
    assert abs(len(audio) - 16000) <= 2  # resampled down to 16kHz


def test_record_audio_raises_helpful_error_for_invalid_device(monkeypatch):
    """Reproduces the reported PaErrorCode -9996 end to end through
    record_audio (not just find_compatible_config), and checks the
    error message is actionable rather than a bare traceback."""
    devices = {
        22: {"name": "Realtek Mic", "max_input_channels": 2, "default_samplerate": 44100.0},
        4: {"name": "USB Mic", "max_input_channels": 1, "default_samplerate": 48000.0},
    }

    def always_fails(**kw):
        raise Exception("Invalid device [PaErrorCode -9996]")

    install_fake_sounddevice(
        monkeypatch, query_devices=make_fake_query_devices(devices), check_input_settings=always_fails
    )
    with pytest.raises(MicrophoneUnavailableError) as exc_info:
        record_audio(1.0, device_index=22)
    message = str(exc_info.value)
    assert "USB Mic" in message


# --------------------------- config tests ------------------------------

def test_voice_settings_have_sane_defaults():
    assert settings.stt_model_size
    assert settings.voice_listen_seconds >= 10
    assert hasattr(settings, "voice_input_device")  # blank by default = ask/auto


# ---------------- listening duration tests (VOICE_LISTEN_SECONDS) ----------------
# Regression coverage for: default was 5 seconds, way too short for a real
# spoken command, then 30s (still too long for this user's real-hardware use
# case). Must default to (and never go below) 10s, while still allowing
# larger configured values like 30, 60, or 120.

def test_voice_listen_seconds_defaults_to_10(monkeypatch):
    monkeypatch.delenv("VOICE_LISTEN_SECONDS", raising=False)
    monkeypatch.delenv("VOICE_RECORD_SECONDS", raising=False)
    assert Settings().voice_listen_seconds == 10.0


def test_voice_listen_seconds_never_defaults_to_5(monkeypatch):
    monkeypatch.delenv("VOICE_LISTEN_SECONDS", raising=False)
    monkeypatch.delenv("VOICE_RECORD_SECONDS", raising=False)
    assert Settings().voice_listen_seconds != 5.0


def test_voice_listen_seconds_accepts_configured_30(monkeypatch):
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "30")
    assert Settings().voice_listen_seconds == 30.0


def test_voice_listen_seconds_accepts_configured_60(monkeypatch):
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "60")
    assert Settings().voice_listen_seconds == 60.0


def test_voice_listen_seconds_accepts_configured_120(monkeypatch):
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "120")
    assert Settings().voice_listen_seconds == 120.0


def test_voice_listen_seconds_below_minimum_is_clamped_to_10(monkeypatch):
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "5")
    assert Settings().voice_listen_seconds == 10.0


def test_voice_listen_seconds_at_exactly_the_floor_is_not_clamped_further(monkeypatch):
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "10")
    assert Settings().voice_listen_seconds == 10.0


def test_voice_listen_seconds_rejects_zero_and_negative_by_clamping(monkeypatch):
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "0")
    assert Settings().voice_listen_seconds == 10.0
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "-5")
    assert Settings().voice_listen_seconds == 10.0


def test_voice_listen_seconds_garbage_value_falls_back_to_10(monkeypatch):
    monkeypatch.setenv("VOICE_LISTEN_SECONDS", "not-a-number")
    assert Settings().voice_listen_seconds == 10.0


def test_voice_listen_seconds_legacy_env_var_still_works(monkeypatch):
    """VOICE_RECORD_SECONDS was the old name; a .env written against the
    first Phase 2 build should still work, still subject to the 10s floor."""
    monkeypatch.delenv("VOICE_LISTEN_SECONDS", raising=False)
    monkeypatch.setenv("VOICE_RECORD_SECONDS", "3")
    assert Settings().voice_listen_seconds == 10.0


def test_voice_listen_seconds_legacy_env_var_at_exactly_the_floor(monkeypatch):
    """The legacy VOICE_RECORD_SECONDS name must be subject to the exact
    same 10s floor as VOICE_LISTEN_SECONDS -- not a separate/looser check."""
    monkeypatch.delenv("VOICE_LISTEN_SECONDS", raising=False)
    monkeypatch.setenv("VOICE_RECORD_SECONDS", "10")
    assert Settings().voice_listen_seconds == 10.0
    monkeypatch.setenv("VOICE_RECORD_SECONDS", "20")
    assert Settings().voice_listen_seconds == 20.0


def test_pipeline_uses_configured_listen_seconds_by_default(monkeypatch):
    captured = {}

    def spy_record(duration, device_index=None, on_progress=None):
        captured["duration"] = duration
        return np.zeros(int(duration * 16_000), dtype=np.float32)

    monkeypatch.setattr(pipeline_mod, "settings", SimpleNamespace(voice_listen_seconds=45.0))
    run_voice_test(record_fn=spy_record, stt_provider=FakeSTT("hi"), tts_provider=FakeTTS())
    assert captured["duration"] == 45.0


# ------------------- continuous single-recording + countdown tests -------------------
# Regression coverage for: "this must be one continuous 30+ second window,
# not five separate 6-second recordings."

def test_record_audio_makes_exactly_one_continuous_rec_call(monkeypatch):
    devices = {21: {"name": "Mic", "max_input_channels": 1, "default_samplerate": 16000.0}}
    calls = []

    def fake_rec(frames, samplerate=None, channels=None, dtype=None, device=None):
        calls.append(frames)
        return np.full((frames, channels), 0.5, dtype=np.float32)

    install_fake_sounddevice(
        monkeypatch,
        query_devices=make_fake_query_devices(devices),
        check_input_settings=lambda **kw: None,
        rec=fake_rec,
    )
    record_audio(30.0, device_index=21)
    assert len(calls) == 1, "expected a single continuous recording call, not multiple short ones"
    assert calls[0] == 30 * 16000


def test_progress_loop_reports_from_zero_to_full_duration():
    ticks = []
    _run_progress_loop(0.05, lambda elapsed, total: ticks.append((elapsed, total)), tick=0.02)
    assert len(ticks) >= 2
    assert ticks[0][0] == 0 or ticks[0][0] < 0.02  # first call near start
    assert ticks[-1][0] == pytest.approx(0.05, abs=1e-6)
    assert all(total == 0.05 for _, total in ticks)


def test_progress_loop_is_noop_without_callback():
    # Should return immediately and not raise when on_progress is None.
    _run_progress_loop(0.05, None)


def test_progress_loop_swallows_callback_exceptions():
    def bad_callback(elapsed, total):
        raise RuntimeError("boom")

    # Must not propagate — a broken UI callback shouldn't kill a recording.
    _run_progress_loop(0.02, bad_callback, tick=0.02)


def test_pipeline_updates_voice_state_listen_progress_during_recording():
    seen_progress = []

    def spy_record(duration, device_index=None, on_progress=None):
        # Simulate the recorder reporting progress mid-recording.
        on_progress(0.0, duration)
        seen_progress.append(voice_state.snapshot()["listen_total"])
        on_progress(duration, duration)
        seen_progress.append(voice_state.snapshot()["listen_remaining"])
        return np.zeros(int(duration * 16_000), dtype=np.float32)

    run_voice_test(
        duration_seconds=30,
        record_fn=spy_record,
        stt_provider=FakeSTT("hi"),
        tts_provider=FakeTTS(),
    )
    assert seen_progress[0] == 30.0  # listen_total reflects the full duration
    assert seen_progress[1] == 0.0  # listen_remaining hits 0 once elapsed==total


# --------------------------- dashboard tests ---------------------------

def _auth_headers():
    return {"Authorization": f"Bearer {settings.dashboard_token}"}


def test_status_includes_voice_state():
    client = TestClient(app)
    res = client.get("/api/status", headers=_auth_headers())
    assert res.status_code == 200
    body = res.json()
    assert "voice" in body
    assert body["voice"]["state"] in [s.value for s in VoiceState]


def test_voice_devices_endpoint_requires_token():
    client = TestClient(app)
    res = client.get("/api/voice/devices")
    assert res.status_code == 401


def test_voice_devices_endpoint_returns_list_shape():
    client = TestClient(app)
    res = client.get("/api/voice/devices", headers=_auth_headers())
    assert res.status_code == 200
    assert "devices" in res.json()


def test_voice_test_endpoint_requires_token():
    client = TestClient(app)
    res = client.post("/api/voice/test")
    assert res.status_code == 401


def test_voice_test_endpoint_reports_failure_without_real_hardware():
    """
    In this test environment there is no real microphone, so hitting the
    real endpoint should fail *gracefully* (a clean 422 with an error
    message) rather than crash the server (500) or hang.
    """
    client = TestClient(app)
    res = client.post("/api/voice/test", headers=_auth_headers())
    assert res.status_code in (422, 200)  # 200 only if real hardware+models exist
    body = res.json()
    assert "ok" in body


# ------------------------ female TTS voice selection tests ------------------------
# Regression coverage for: default TTS used whatever voice pyttsx3/SAPI
# happened to default to (often male), instead of preferring an installed
# female voice. This cloud sandbox has no real Windows SAPI, so a fake
# pyttsx3 module is injected into sys.modules the same way sounddevice is
# faked above — every call site does a lazy `import pyttsx3`, so injecting
# into sys.modules before that import runs is enough.

import app.voice.tts as ttsmod  # noqa: E402
from app.voice.tts import (  # noqa: E402
    EdgeTTS,
    LocalPyttsx3TTS,
    _select_local_voice,
    _voice_gender,
    list_local_voices,
)


class FakeVoice:
    def __init__(self, id_, name, gender=None):
        self.id = id_
        self.name = name
        self.gender = gender


class FakeSapiEngine:
    def __init__(self, voices):
        self._voices = voices
        self._props = {}
        self.said = []
        self.ran = False

    def getProperty(self, name):
        if name == "voices":
            return self._voices
        return self._props.get(name)

    def setProperty(self, name, value):
        self._props[name] = value

    def say(self, text):
        self.said.append(text)

    def runAndWait(self):
        self.ran = True


def install_fake_pyttsx3(monkeypatch, voices):
    engine = FakeSapiEngine(voices)
    fake_module = types.SimpleNamespace(init=lambda: engine)
    monkeypatch.setitem(sys.modules, "pyttsx3", fake_module)
    return engine


# A realistic mixed set: an Indian-English female voice, a US-English male
# voice, a US-English female voice, and a British-English female voice —
# close to what a real Windows install can expose via SAPI.
MIXED_VOICES = [
    FakeVoice(
        "HKLM\\...\\TTS_MS_EN-IN_HEERA_11.0", "Microsoft Heera Desktop - English (India)"
    ),
    FakeVoice(
        "HKLM\\...\\TTS_MS_EN-US_DAVID_11.0", "Microsoft David Desktop - English (United States)"
    ),
    FakeVoice(
        "HKLM\\...\\TTS_MS_EN-US_ZIRA_11.0", "Microsoft Zira Desktop - English (United States)"
    ),
    FakeVoice(
        "HKLM\\...\\TTS_MS_EN-GB_HAZEL_11.0", "Microsoft Hazel Desktop - English (Great Britain)"
    ),
]

MALE_ONLY_VOICES = [
    FakeVoice("HKLM\\...\\TTS_MS_EN-US_DAVID_11.0", "Microsoft David Desktop - English (United States)"),
    FakeVoice("HKLM\\...\\TTS_MS_EN-IN_RAVI_11.0", "Microsoft Ravi Desktop - English (India)"),
]


def test_voice_gender_detection_from_reported_gender_attribute():
    v = FakeVoice("id1", "Some Voice", gender="VoiceGenderFemale")
    assert _voice_gender(v) == "female"


def test_voice_gender_detection_falls_back_to_name_heuristics():
    # No .gender attribute value set (common on real Windows SAPI) — must
    # fall back to matching the voice name against known female voice names.
    v = FakeVoice("HKLM\\...\\TTS_MS_EN-US_ZIRA_11.0", "Microsoft Zira Desktop")
    assert _voice_gender(v) == "female"
    v2 = FakeVoice("HKLM\\...\\TTS_MS_EN-US_DAVID_11.0", "Microsoft David Desktop")
    assert _voice_gender(v2) == "male"


def test_list_local_voices_reports_gender_and_language_for_each(monkeypatch):
    # This test checks _matches_language() detection specifically for the
    # en-IN locale, independent of whatever CYBER AI's *default* locale
    # currently is (en-US since the TTS voice-output patch) -- pin it
    # explicitly rather than relying on the default.
    monkeypatch.setattr(ttsmod, "settings", dataclasses.replace(settings, voice_language="en-IN"))
    install_fake_pyttsx3(monkeypatch, MIXED_VOICES)
    voices = list_local_voices()
    assert len(voices) == 4
    by_name = {v["name"]: v for v in voices}
    assert by_name["Microsoft Heera Desktop - English (India)"]["gender"] == "female"
    assert by_name["Microsoft Heera Desktop - English (India)"]["matches_preferred_language"] is True
    assert by_name["Microsoft David Desktop - English (United States)"]["gender"] == "male"
    assert by_name["Microsoft Zira Desktop - English (United States)"]["gender"] == "female"


def test_select_local_voice_prefers_en_in_female_when_available():
    voices = list(
        {
            "id": v.id,
            "name": v.name,
            "gender": _voice_gender(v),
            "matches_preferred_language": "en-in" in v.name.lower() or "en-in" in v.id.lower(),
            "is_english": True,
        }
        for v in MIXED_VOICES
    )
    chosen = _select_local_voice(voices, "female", "en-IN")
    assert chosen["name"] == "Microsoft Heera Desktop - English (India)"


def test_select_local_voice_falls_back_to_any_english_female_without_en_in():
    # No en-IN voice present at all -- only US/GB females -- should still
    # pick a female voice rather than failing.
    voices = [
        {"id": "1", "name": "Microsoft David Desktop", "gender": "male",
         "matches_preferred_language": False, "is_english": True},
        {"id": "2", "name": "Microsoft Zira Desktop", "gender": "female",
         "matches_preferred_language": False, "is_english": True},
    ]
    chosen = _select_local_voice(voices, "female", "en-IN")
    assert chosen["name"] == "Microsoft Zira Desktop"


def test_select_local_voice_returns_none_when_no_female_voice_exists():
    voices = [
        {"id": "1", "name": "Microsoft David Desktop", "gender": "male",
         "matches_preferred_language": False, "is_english": True},
        {"id": "2", "name": "Microsoft Ravi Desktop", "gender": "male",
         "matches_preferred_language": True, "is_english": True},
    ]
    assert _select_local_voice(voices, "female", "en-IN") is None


def test_local_tts_speaks_with_auto_detected_en_in_female_voice(monkeypatch):
    # list_local_voices() reads the *global* preferred language off
    # app.voice.tts.settings (not the language passed to LocalPyttsx3TTS
    # below) to compute each voice's "matches_preferred_language" flag --
    # pin it to en-IN explicitly so this test still exercises that path
    # regardless of CYBER AI's current default locale (en-US).
    monkeypatch.setattr(ttsmod, "settings", dataclasses.replace(settings, voice_language="en-IN"))
    engine = install_fake_pyttsx3(monkeypatch, MIXED_VOICES)
    provider = LocalPyttsx3TTS(voice="", rate=180, gender="female", language="en-IN", volume=0.9)
    provider.speak("hello from cyber")

    # speak() humanizes for the ear first -- see humanize_for_speech() and
    # tests/test_tts_natural_voice.py. The voice SELECTION asserted below
    # is what this test is really about, and is unaffected.
    assert engine.said == ["hello from cyber."]
    assert engine.ran is True
    assert engine.getProperty("rate") == 180
    assert engine.getProperty("volume") == 0.9
    selected_voice_id = engine.getProperty("voice")
    assert selected_voice_id == "HKLM\\...\\TTS_MS_EN-IN_HEERA_11.0"


def test_local_tts_explicit_tts_voice_override_still_works(monkeypatch):
    """TTS_VOICE, when set, must still win over auto-detection (unchanged
    behaviour from before this patch)."""
    engine = install_fake_pyttsx3(monkeypatch, MIXED_VOICES)
    provider = LocalPyttsx3TTS(voice="David", gender="female", language="en-IN")
    provider.speak("hi")
    assert engine.getProperty("voice") == "HKLM\\...\\TTS_MS_EN-US_DAVID_11.0"


def test_local_tts_raises_clear_error_when_no_female_voice_detected(monkeypatch):
    install_fake_pyttsx3(monkeypatch, MALE_ONLY_VOICES)
    provider = LocalPyttsx3TTS(voice="", gender="female", language="en-IN")
    with pytest.raises(TextToSpeechError) as excinfo:
        provider.speak("hi")
    message = str(excinfo.value)
    assert "No female voice could be detected" in message
    # Must list what WAS detected rather than silently picking one of them.
    assert "David" in message
    assert "Ravi" in message


def test_local_tts_with_gender_any_does_not_raise(monkeypatch):
    """With no gender preference, selection never raises -- it just picks
    a voice (the first one, absent a language preference) instead of
    reporting a "no female voice" error that wasn't asked for."""
    engine = install_fake_pyttsx3(monkeypatch, MALE_ONLY_VOICES)
    provider = LocalPyttsx3TTS(voice="", gender="any", language="")
    provider.speak("hi")
    assert engine.getProperty("voice") == MALE_ONLY_VOICES[0].id
    assert engine.said == ["hi."]  # humanized; see the note above


def test_edge_tts_defaults_to_en_in_female_neural_voice():
    provider = EdgeTTS(voice=None, gender="female", language="en-IN")
    assert provider.voice == "en-IN-NeerjaNeural"


def test_edge_tts_falls_back_to_english_female_for_unknown_locale():
    provider = EdgeTTS(voice=None, gender="female", language="fr-FR")
    assert provider.voice == "en-US-JennyNeural"


def test_edge_tts_explicit_voice_override_still_works():
    provider = EdgeTTS(voice="hi-IN-MadhurNeural", gender="female", language="en-IN")
    assert provider.voice == "hi-IN-MadhurNeural"


def test_edge_tts_male_gender_keeps_legacy_default_voice():
    provider = EdgeTTS(voice=None, gender="male", language="en-IN")
    assert provider.voice == "en-US-GuyNeural"


def test_settings_default_voice_gender_is_female(monkeypatch):
    monkeypatch.delenv("VOICE_GENDER", raising=False)
    monkeypatch.delenv("VOICE_LANGUAGE", raising=False)
    s = Settings()
    assert s.voice_gender == "female"
    # en-US (United States English), never en-IN -- see the TTS/voice
    # locale patch in PHASES.md.
    assert s.voice_language == "en-US"
    assert s.voice_language != "en-IN"


def test_settings_voice_volume_parses_and_clamps(monkeypatch):
    monkeypatch.setenv("VOICE_VOLUME", "1.5")
    assert Settings().voice_volume == 1.0
    monkeypatch.setenv("VOICE_VOLUME", "-0.2")
    assert Settings().voice_volume == 0.0
    monkeypatch.setenv("VOICE_VOLUME", "0.6")
    assert Settings().voice_volume == 0.6
    monkeypatch.delenv("VOICE_VOLUME", raising=False)


def test_settings_tts_rate_accepts_voice_rate_fallback(monkeypatch):
    monkeypatch.delenv("TTS_RATE", raising=False)
    monkeypatch.setenv("VOICE_RATE", "150")
    assert Settings().tts_rate == 150
    monkeypatch.delenv("VOICE_RATE", raising=False)
