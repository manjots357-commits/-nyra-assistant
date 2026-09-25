"""
Phase 3 tests: wake-word phrase matching, the "whisper" wake-word
provider, the wake-loop-iteration state machine, the background service
lifecycle, and the dashboard's wake-word endpoints. All exercised with
injected fakes (no real microphone/models required to run).

Run with:
    pytest -q
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.voice.errors import (  # noqa: E402
    MicrophoneUnavailableError,
    NoSpeechDetectedError,
    VoiceError,
    WakeWordError,
)
from app.voice.state import VoiceState, voice_state  # noqa: E402
from app.voice.wake_state import wake_word_state  # noqa: E402
from app.voice.wakeword import (  # noqa: E402
    PorcupineWakeWordProvider,
    WhisperWakeWordProvider,
    get_wake_word_provider,
    phrase_detected,
)
import app.voice.wakeword as wakeword_mod  # noqa: E402
import app.voice.wake_service as wake_service_mod  # noqa: E402
from app.voice.wake_service import (  # noqa: E402
    WakeWordService,
    run_wake_loop_iteration,
)
from app.dashboard.server import app  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_voice_and_wake_state():
    """Every test starts from a clean STANDBY / not-listening baseline,
    and the real dashboard-owned wake_word_service is always stopped
    again afterward so no background thread leaks between tests."""
    voice_state.set_state(VoiceState.STANDBY)
    wake_word_state.set_enabled(False)
    wake_word_state.set_detected("")
    wake_word_state.set_error("")
    yield
    wake_service_mod.wake_word_service.stop()
    voice_state.set_state(VoiceState.STANDBY)


def _auth_headers():
    from app.core.config import settings

    return {"Authorization": f"Bearer {settings.dashboard_token}"}


# ------------------------ phrase matching ------------------------

@pytest.mark.parametrize(
    "transcript",
    [
        "hey cyber",
        "Hey Cyber",
        "HEY CYBER",
        "hey, cyber!",
        "um hey cyber can you help",
        "hello cyber",
        "Hello, Cyber.",
    ],
)
def test_phrase_detected_matches_wake_phrases(transcript):
    assert phrase_detected(transcript, ["hey cyber", "hello cyber"]) is True


@pytest.mark.parametrize(
    "transcript",
    ["", "hey siri", "open chrome for me", "cyber", "hey there"],
)
def test_phrase_detected_rejects_non_matches(transcript):
    assert phrase_detected(transcript, ["hey cyber", "hello cyber"]) is False


# Regression coverage for the real configured phrase ("cyber wake up") and
# the specific Whisper variations reported: merged words ("cyber wakeup"),
# punctuation ("cyber, wake up!"), and irregular casing/whitespace.
@pytest.mark.parametrize(
    "transcript",
    [
        "cyber wake up",
        "Cyber Wake Up",
        "CYBER WAKE UP",
        "cyber, wake up!",
        "cyber wakeup",
        "Cyber wakeup.",
        "cyber   wake   up",
        "hmm cyber wake up please",
    ],
)
def test_phrase_detected_matches_cyber_wake_up_variants(transcript):
    assert phrase_detected(transcript, ["cyber wake up"]) is True


@pytest.mark.parametrize(
    "transcript",
    ["cyber", "wake up", "cyber wake", "good morning", "cyber woke up yesterday"],
)
def test_phrase_detected_rejects_cyber_wake_up_non_matches(transcript):
    assert phrase_detected(transcript, ["cyber wake up"]) is False


# ------------------------ WhisperWakeWordProvider ------------------------

# Tests must be hermetic: WhisperWakeWordProvider(phrases=None) falls back
# to the real, process-wide app.core.config.settings.wake_phrase, which is
# read from whatever .env actually exists on THIS machine. .env is
# git-ignored and never touched by this project's patches (only
# .env.example ships new defaults), so a .env created before Phase 3 can
# still carry the old placeholder "cyber wake up" -- if a test doesn't
# pass `phrases` explicitly, it silently starts asserting against
# whatever wake phrase happens to be configured locally instead of the
# phrase list it actually means to test. Every test below that exercises
# detection passes `phrases` explicitly for exactly this reason.
DEFAULT_WAKE_PHRASES = ["hey cyber", "hello cyber"]


class FakeSTT:
    def __init__(self, text):
        self.text = text
        self.calls = 0

    def transcribe(self, audio):
        self.calls += 1
        return self.text


def fake_record_returns(audio=b"chunk"):
    def _record(duration, device_index=None, on_progress=None):
        return audio
    return _record


def fake_record_raises(exc):
    def _record(duration, device_index=None, on_progress=None):
        raise exc
    return _record


def fake_record_sequence(chunks):
    """Returns each item of `chunks` in order on successive calls -- used
    to simulate the microphone handing back a new 3s chunk each time
    listen_once() is called."""
    it = iter(chunks)

    def _record(duration, device_index=None, on_progress=None):
        return next(it)
    return _record


class WindowAwareSTT:
    """A fake STT that only 'hears' the wake phrase when given audio
    longer than a single chunk -- i.e. only when the provider actually
    stitched the previous chunk onto the new one. This proves the
    overlapping-window logic is doing real work: without it, this fake
    would never report the phrase for any individual (short) chunk."""

    def __init__(self, chunk_len, phrase_text="cyber wake up turn on the lights", noise_text="just some noise"):
        self.chunk_len = chunk_len
        self.phrase_text = phrase_text
        self.noise_text = noise_text
        self.calls = 0

    def transcribe(self, audio):
        self.calls += 1
        if len(audio) > self.chunk_len:
            return self.phrase_text
        return self.noise_text


def test_whisper_provider_detects_wake_word_in_transcript():
    provider = WhisperWakeWordProvider(
        record_fn=fake_record_returns(),
        stt_provider=FakeSTT("hey cyber turn on the lights"),
        phrases=DEFAULT_WAKE_PHRASES,
    )
    assert provider.listen_once() is True


def test_whisper_provider_returns_false_when_phrase_absent():
    provider = WhisperWakeWordProvider(
        record_fn=fake_record_returns(),
        stt_provider=FakeSTT("just some background noise"),
        phrases=DEFAULT_WAKE_PHRASES,
    )
    assert provider.listen_once() is False


def test_whisper_provider_treats_silence_as_not_detected_not_a_crash():
    """A silent wake-word chunk is completely normal while idly waiting
    -- it must not raise, just report 'not detected'."""
    provider = WhisperWakeWordProvider(
        record_fn=fake_record_raises(NoSpeechDetectedError("silence")),
        stt_provider=FakeSTT("hey cyber"),
        phrases=DEFAULT_WAKE_PHRASES,
    )
    assert provider.listen_once() is False


def test_whisper_provider_propagates_microphone_unavailable():
    """A genuinely missing/broken microphone is a real failure the
    caller (the wake service) needs to know about, not silently
    swallowed like silence is."""
    provider = WhisperWakeWordProvider(
        record_fn=fake_record_raises(MicrophoneUnavailableError("no device")),
        stt_provider=FakeSTT("hey cyber"),
        phrases=DEFAULT_WAKE_PHRASES,
    )
    with pytest.raises(MicrophoneUnavailableError):
        provider.listen_once()


def test_whisper_provider_uses_configured_chunk_seconds_not_command_duration(monkeypatch):
    seen = {}

    def _record(duration, device_index=None, on_progress=None):
        seen["duration"] = duration
        return b"chunk"

    provider = WhisperWakeWordProvider(
        record_fn=_record,
        stt_provider=FakeSTT("nothing"),
        chunk_seconds=3.0,
        phrases=DEFAULT_WAKE_PHRASES,
    )
    provider.listen_once()
    assert seen["duration"] == 3.0  # NOT the 30s command-capture minimum


def test_whisper_provider_detection_is_independent_of_ambient_env_config(monkeypatch):
    """
    Regression test for the exact failure reported: a provider built
    with explicit `phrases=` must match against THOSE phrases, never
    silently fall back to whatever app.core.config.settings.wake_phrase
    happens to be on this machine (e.g. a pre-Phase-3 .env still saying
    WAKE_PHRASE=cyber wake up). Explicitly mutate the real settings
    singleton to a wake phrase that would NOT match, and confirm
    detection still succeeds because it's using the injected phrases.
    """
    from app.core.config import settings as real_settings

    original_wake_phrase = real_settings.wake_phrase
    object.__setattr__(real_settings, "wake_phrase", "cyber wake up")
    try:
        provider = WhisperWakeWordProvider(
            record_fn=fake_record_returns(),
            stt_provider=FakeSTT("hey cyber turn on the lights"),
            phrases=DEFAULT_WAKE_PHRASES,
        )
        assert provider.listen_once() is True
    finally:
        object.__setattr__(real_settings, "wake_phrase", original_wake_phrase)


def test_whisper_provider_default_phrases_come_from_settings_wake_phrase(monkeypatch):
    """
    The *other* half of the contract: when `phrases` is NOT passed in
    (the real dashboard/CLI code path), the provider must read
    settings.wake_phrase at construction time -- this is what makes
    WAKE_PHRASE in .env actually configurable. Proven directly here so
    a future change can't silently break .env-driven configuration
    while still passing the explicit-phrases tests above.
    """
    from app.core.config import settings as real_settings

    original_wake_phrase = real_settings.wake_phrase
    object.__setattr__(real_settings, "wake_phrase", "ok computer")
    try:
        provider = WhisperWakeWordProvider(
            record_fn=fake_record_returns(), stt_provider=FakeSTT("ok computer, open chrome")
        )
        assert provider.phrases == ["ok computer"]
        assert provider.listen_once() is True
    finally:
        object.__setattr__(real_settings, "wake_phrase", original_wake_phrase)


# ---------------- overlapping-window reliability (real-hardware fix) ----------------

def test_whisper_provider_detects_phrase_split_across_chunk_boundary():
    """
    The exact bug reported: "cyber wake up" spoken across a chunk
    boundary is inaudible to either chunk transcribed in isolation, but
    must be caught once the provider stitches the previous chunk onto
    the new one. WindowAwareSTT only returns the phrase text when handed
    audio longer than one chunk, so this test would fail under the old
    single-chunk-only implementation and only passes with the overlap fix.
    """
    chunk1 = np.zeros(3, dtype="float32")
    chunk2 = np.ones(3, dtype="float32")
    stt = WindowAwareSTT(chunk_len=3)
    provider = WhisperWakeWordProvider(
        record_fn=fake_record_sequence([chunk1, chunk2]),
        stt_provider=stt,
        phrases=["cyber wake up"],
    )
    assert provider.listen_once() is False  # chunk1 alone: too short to contain the phrase
    assert provider.listen_once() is True   # chunk1+chunk2 overlap window: phrase now detected
    assert stt.calls == 2


def test_whisper_provider_hands_off_exactly_once_after_detection():
    """
    After a detection, the consumed audio must not linger in the buffer
    and re-trigger on the very next call once the system is back in
    STANDBY -- otherwise one spoken wake phrase could cause two command
    hand-offs.
    """
    chunk1 = np.zeros(3, dtype="float32")
    chunk2 = np.ones(3, dtype="float32")
    chunk3 = np.full(3, 2.0, dtype="float32")
    stt = WindowAwareSTT(chunk_len=3)
    provider = WhisperWakeWordProvider(
        record_fn=fake_record_sequence([chunk1, chunk2, chunk3]),
        stt_provider=stt,
        phrases=["cyber wake up"],
    )
    assert provider.listen_once() is False  # chunk1 alone
    assert provider.listen_once() is True   # chunk1+chunk2: detected, buffer now cleared
    assert provider.listen_once() is False  # chunk3 alone (NOT chunk2+chunk3): no re-trigger
    assert stt.calls == 3


def test_whisper_provider_does_not_trigger_on_unrelated_speech_across_chunks():
    stt = FakeSTT("just chatting about the weather today")
    provider = WhisperWakeWordProvider(
        record_fn=fake_record_sequence(
            [np.zeros(3, dtype="float32"), np.ones(3, dtype="float32")]
        ),
        stt_provider=stt,
        phrases=["cyber wake up"],
    )
    assert provider.listen_once() is False
    assert provider.listen_once() is False


def test_whisper_provider_drops_buffer_on_silence_between_chunks():
    """A silent chunk breaks phrase continuity -- the previous chunk must
    not be stitched onto whatever comes after the silence gap."""
    chunk1 = np.zeros(3, dtype="float32")
    chunk2 = np.ones(3, dtype="float32")
    stt = WindowAwareSTT(chunk_len=3)
    calls = iter([chunk1, NoSpeechDetectedError("silence"), chunk2])

    def _record(duration, device_index=None, on_progress=None):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    provider = WhisperWakeWordProvider(
        record_fn=_record, stt_provider=stt, phrases=["cyber wake up"]
    )
    assert provider.listen_once() is False  # chunk1 alone -- buffered
    assert provider.listen_once() is False  # silence -- buffer dropped
    assert provider.listen_once() is False  # chunk2 alone (not chunk1+chunk2): no false trigger
    assert stt.calls == 2  # silence never reaches the STT


def test_whisper_provider_caches_stt_provider_instance_across_chunks(monkeypatch):
    """Requirement: don't reload/reconstruct the STT provider for every
    tiny chunk. get_stt_provider() should be called at most once per
    WhisperWakeWordProvider instance, however many chunks it listens to."""
    calls = {"n": 0}

    class CountingSTT:
        def transcribe(self, audio):
            return "background noise"

    def fake_get_stt_provider():
        calls["n"] += 1
        return CountingSTT()

    monkeypatch.setattr("app.voice.stt.get_stt_provider", fake_get_stt_provider)

    provider = WhisperWakeWordProvider(
        record_fn=fake_record_returns(audio=np.zeros(3, dtype="float32")),
        phrases=DEFAULT_WAKE_PHRASES,
    )
    provider.listen_once()
    provider.listen_once()
    provider.listen_once()
    assert calls["n"] == 1


# ------------------------ provider factory / config ------------------------

def test_get_wake_word_provider_defaults_to_whisper():
    from types import SimpleNamespace

    original = wakeword_mod.settings
    wakeword_mod.settings = SimpleNamespace(
        wake_word_engine="whisper", wake_phrase="hey cyber,hello cyber",
        wake_word_chunk_seconds=3.0, wake_word_access_key="", wake_word_keyword_path="",
    )
    try:
        provider = get_wake_word_provider()
        assert isinstance(provider, WhisperWakeWordProvider)
    finally:
        wakeword_mod.settings = original


def test_get_wake_word_provider_unknown_engine_raises():
    from types import SimpleNamespace

    original = wakeword_mod.settings
    wakeword_mod.settings = SimpleNamespace(wake_word_engine="not-a-real-engine")
    try:
        with pytest.raises(WakeWordError):
            get_wake_word_provider()
    finally:
        wakeword_mod.settings = original


def test_porcupine_provider_reports_missing_access_key_clearly():
    provider = PorcupineWakeWordProvider(access_key="", keyword_path="")
    with pytest.raises(WakeWordError) as excinfo:
        provider.listen_once()
    assert "WAKE_WORD_ACCESS_KEY" in str(excinfo.value)


def test_porcupine_provider_reports_missing_keyword_path_clearly():
    provider = PorcupineWakeWordProvider(access_key="fake-key", keyword_path="")
    with pytest.raises(WakeWordError) as excinfo:
        provider.listen_once()
    assert "WAKE_WORD_KEYWORD_PATH" in str(excinfo.value)


def test_settings_default_wake_word_engine_is_whisper(monkeypatch):
    monkeypatch.delenv("WAKE_WORD_ENGINE", raising=False)
    assert Settings().wake_word_engine == "whisper"


def test_settings_default_wake_phrase_is_cyber_wake_up(monkeypatch):
    """Pre-Phase-15 audit finding: this test originally asserted a
    multi-phrase default ("hey cyber"/"hello cyber") that config.py's
    actual hardcoded fallback, .env.example, .env, and CURRENT_STATE.md
    all disagree with -- every one of those independently documents the
    single phrase "cyber wake up" as the real, intentional default.
    Corrected to match that consistent, documented behavior rather than
    a stale expectation (see CURRENT_STATE.md's WAKE_PHRASE entry)."""
    monkeypatch.delenv("WAKE_PHRASE", raising=False)
    phrase = Settings().wake_phrase
    assert phrase == "cyber wake up"


def test_settings_wake_word_chunk_seconds_has_a_floor(monkeypatch):
    monkeypatch.setenv("WAKE_WORD_CHUNK_SECONDS", "0")
    assert Settings().wake_word_chunk_seconds >= 1.0
    monkeypatch.delenv("WAKE_WORD_CHUNK_SECONDS", raising=False)


# ------------------------ run_wake_loop_iteration ------------------------

class FakeProvider:
    def __init__(self, detected=True, raise_exc=None):
        self.detected = detected
        self.raise_exc = raise_exc
        self.calls = 0

    def listen_once(self):
        self.calls += 1
        if self.raise_exc:
            raise self.raise_exc
        return self.detected


def test_iteration_does_nothing_when_not_in_standby():
    voice_state.set_state(VoiceState.SPEAKING)
    provider = FakeProvider(detected=True)
    result = run_wake_loop_iteration(provider)
    assert result is False
    assert provider.calls == 0  # never even checked -- already busy


def test_iteration_runs_command_cycle_when_wake_word_detected():
    provider = FakeProvider(detected=True)
    calls = []

    def fake_run_test(device_index=None):
        calls.append(device_index)

    result = run_wake_loop_iteration(provider, run_test_fn=fake_run_test, device_index=7)
    assert result is True
    assert calls == [7]
    assert wake_word_state.snapshot()["last_detected_at"] != ""


def test_iteration_does_not_run_command_cycle_when_not_detected():
    provider = FakeProvider(detected=False)
    calls = []
    result = run_wake_loop_iteration(provider, run_test_fn=lambda device_index=None: calls.append(1))
    assert result is False
    assert calls == []


def test_iteration_handles_voice_error_without_crashing():
    provider = FakeProvider(raise_exc=MicrophoneUnavailableError("mic gone"))
    result = run_wake_loop_iteration(provider)
    assert result is False
    assert "mic gone" in wake_word_state.snapshot()["last_error"]


# ------------------------ WakeWordService lifecycle ------------------------

class SlowFakeProvider:
    """listen_once() blocks briefly and never detects -- lets tests
    observe the thread actually running without a real command cycle
    firing off in the background."""

    def __init__(self, delay=0.02):
        self.delay = delay
        self.calls = 0

    def listen_once(self):
        self.calls += 1
        time.sleep(self.delay)
        return False


def test_service_start_and_stop_lifecycle():
    provider = SlowFakeProvider()
    service = WakeWordService(provider_factory=lambda: provider)

    assert service.is_running() is False
    service.start()
    try:
        assert service.is_running() is True
        # give the thread a moment to actually call listen_once at least once
        deadline = time.monotonic() + 2.0
        while provider.calls == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert provider.calls > 0
        assert wake_word_state.snapshot()["enabled"] is True
    finally:
        service.stop()

    assert service.is_running() is False
    assert wake_word_state.snapshot()["enabled"] is False


def test_service_start_is_idempotent():
    provider = SlowFakeProvider()
    service = WakeWordService(provider_factory=lambda: provider)
    service.start()
    first_thread = service._thread
    service.start()  # should not spawn a second thread
    try:
        assert service._thread is first_thread
    finally:
        service.stop()


def test_service_start_failure_reports_error_and_stays_disabled():
    def _bad_factory():
        raise WakeWordError("no access key configured")

    service = WakeWordService(provider_factory=_bad_factory)
    with pytest.raises(WakeWordError):
        service.start()
    assert service.is_running() is False
    assert wake_word_state.snapshot()["enabled"] is False
    assert "no access key" in wake_word_state.snapshot()["last_error"]


def test_service_never_records_while_a_command_cycle_is_running():
    """Regression coverage for requirement #1: CYBER AI must not
    continuously process commands. While voice_state isn't STANDBY (a
    command capture already in progress), the loop must skip listening
    entirely."""
    provider = FakeProvider(detected=True)
    voice_state.set_state(VoiceState.LISTENING)
    service = WakeWordService(provider_factory=lambda: provider)
    service.start()
    try:
        time.sleep(0.1)
        assert provider.calls == 0
    finally:
        service.stop()


# ------------------------ dashboard endpoints ------------------------

def test_wakeword_start_endpoint_requires_token():
    client = TestClient(app)
    res = client.post("/api/wakeword/start")
    assert res.status_code == 401


def test_wakeword_stop_endpoint_requires_token():
    client = TestClient(app)
    res = client.post("/api/wakeword/stop")
    assert res.status_code == 401


def test_wakeword_start_and_stop_endpoints_toggle_status(monkeypatch):
    # Swap in a fake provider factory on the real singleton so this
    # exercises the actual HTTP endpoints without touching real hardware.
    provider = SlowFakeProvider(delay=0.01)
    monkeypatch.setattr(wake_service_mod.wake_word_service, "_provider_factory", lambda: provider)

    client = TestClient(app)
    res = client.get("/api/status", headers=_auth_headers())
    assert res.json()["wake_word"] == "OFF"

    res = client.post("/api/wakeword/start", headers=_auth_headers())
    assert res.status_code == 200
    assert res.json()["wake"]["enabled"] is True

    res = client.get("/api/status", headers=_auth_headers())
    assert res.json()["wake_word"] == "ON"

    res = client.post("/api/wakeword/stop", headers=_auth_headers())
    assert res.status_code == 200
    assert res.json()["wake"]["enabled"] is False

    res = client.get("/api/status", headers=_auth_headers())
    assert res.json()["wake_word"] == "OFF"


def test_wakeword_start_endpoint_returns_422_on_provider_failure(monkeypatch):
    def _bad_factory():
        raise WakeWordError("bad config")

    monkeypatch.setattr(wake_service_mod.wake_word_service, "_provider_factory", _bad_factory)
    client = TestClient(app)
    res = client.post("/api/wakeword/start", headers=_auth_headers())
    assert res.status_code == 422
    assert "bad config" in res.json()["detail"]


def test_status_endpoint_reports_wake_dict_shape():
    client = TestClient(app)
    res = client.get("/api/status", headers=_auth_headers())
    assert res.status_code == 200
    body = res.json()
    assert "wake" in body
    for key in ("enabled", "engine", "last_detected_at", "last_error"):
        assert key in body["wake"]
