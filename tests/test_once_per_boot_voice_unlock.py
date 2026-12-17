"""
Unit tests for the 'Once-Per-Laptop-Boot' Voice Unlock flow:
1. One-time verification on laptop boot via "Cyber wake up verify my voice" (or "verify my voice").
2. Persistence of verified state + OS boot timestamp (psutil.boot_time()) in voice_unlock_session.json.
3. Stays permanently unlocked across Cyber process restarts during the same boot session.
4. Direct wake-free command execution in the listening loop (e.g. 'Facebook open karo',
   'meri website kholo', 'Instagram kholo', 'brightness kini aa', 'Cyber, Facebook open karo').
5. Noise and hallucinations ignored.
6. Explicit lock ('Cyber lock', 'Cyber go to sleep') and laptop reboot (psutil.boot_time() change) reset the lock.
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

from app.core.config import settings
from app.voice import speaker_verify as sv
from app.voice import wake_service as ws
from app.voice import wakeword as ww

SR = 16_000
OWNER_HZ = 220.0
OTHER_HZ = 1250.0


def _tone(hz: float, seconds: float = 2.0, amp: float = 0.3) -> np.ndarray:
    t = np.arange(int(SR * seconds)) / SR
    return (amp * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class _FakeTensor:
    def __init__(self, a):
        self.a = a

    def __getitem__(self, i):
        return _FakeTensor(self.a[i])

    def cpu(self):
        return self

    def numpy(self):
        return self.a


class _FakeTorch:
    import contextlib

    def no_grad(self):
        import contextlib
        return contextlib.nullcontext()


class _FakeExtractor:
    def __call__(self, batch, sampling_rate=None, padding=None, return_tensors=None):
        return {"input_values": batch}


class _FakeModel:
    def __call__(self, input_values=None):
        embs = []
        for a in input_values:
            spec = np.abs(np.fft.rfft(np.asarray(a), n=SR))[:4000]
            embs.append(spec.reshape(40, 100).sum(axis=1))
        out = type("Out", (), {})()
        out.embeddings = _FakeTensor(np.stack(embs))
        return out


@pytest.fixture
def mock_bundle():
    return (_FakeTorch(), _FakeExtractor(), _FakeModel())


@pytest.fixture
def session_and_profile_paths(tmp_path, set_setting, mock_bundle):
    prof_path = tmp_path / "voice_profile.json"
    sess_path = tmp_path / "voice_unlock_session.json"
    set_setting("speaker_profile_path", str(prof_path))
    set_setting("voice_unlock_session_path", str(sess_path))
    set_setting("speaker_verify_enabled", True)

    # Enroll owner profile
    v = sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path)
    embs = [v.embed(sv.voiced_audio(_tone(OWNER_HZ, amp=a))) for a in (0.2, 0.3, 0.4, 0.5)]
    sv.save_profile(sv.build_profile(embs), path=prof_path)

    return prof_path, sess_path


# -----------------------------------------------------------------------------
# 1. Boot-unlocked state persistence & process restart tests
# -----------------------------------------------------------------------------

def test_initial_state_locked_before_verification(session_and_profile_paths, mock_bundle):
    prof_path, sess_path = session_and_profile_paths
    gate = sv.SpeakerGate(
        verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path),
        session_path=sess_path,
    )
    assert not sv.is_boot_unlocked(sess_path)
    assert not gate.is_verified()
    assert gate.blocked_reply("Facebook open karo") == sv.LOCKED_REPLY


def test_unlock_with_voice_verification_persists_boot_timestamp(session_and_profile_paths, mock_bundle):
    prof_path, sess_path = session_and_profile_paths
    gate = sv.SpeakerGate(
        verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path),
        session_path=sess_path,
    )

    reply = gate.special_reply("Cyber wake up and verify my voice", _tone(OWNER_HZ))
    assert reply == sv.VERIFIED_REPLY
    assert gate.is_verified()
    assert sv.is_boot_unlocked(sess_path)

    # Verify session file contents
    assert sess_path.exists()
    data = json.loads(sess_path.read_text(encoding="utf-8"))
    assert data["version"] == sv.UNLOCK_SESSION_VERSION
    assert data["verified"] is True
    assert data["status"] == "unlocked"
    assert abs(data["boot_time"] - sv.get_current_boot_time()) < 1.0


def test_previous_unlock_sessions_require_a_new_voice_check(session_and_profile_paths):
    _, session = session_and_profile_paths
    session.write_text(json.dumps({"verified": True, "boot_time": sv.get_current_boot_time()}), encoding="utf-8")
    assert not sv.SpeakerGate(session_path=session).is_verified()


def test_process_restart_remains_unlocked_on_same_boot(session_and_profile_paths, mock_bundle):
    prof_path, sess_path = session_and_profile_paths
    gate = sv.SpeakerGate(
        verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path),
        session_path=sess_path,
    )
    gate.special_reply("verify my voice", _tone(OWNER_HZ))
    assert gate.is_verified()

    # Simulate Cyber process exit and fresh restart (same OS boot)
    restarted_gate = sv.SpeakerGate(
        verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path),
        session_path=sess_path,
    )
    assert sv.is_boot_unlocked(sess_path)
    assert restarted_gate.is_verified()
    assert restarted_gate.blocked_reply("Facebook open karo") is None


def test_laptop_reboot_resets_unlock(session_and_profile_paths, mock_bundle, monkeypatch):
    prof_path, sess_path = session_and_profile_paths
    gate = sv.SpeakerGate(
        verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path),
        session_path=sess_path,
    )
    gate.special_reply("verify my voice", _tone(OWNER_HZ))
    assert gate.is_verified()

    # Simulate laptop reboot (boot_time changed)
    original_boot = sv.get_current_boot_time()
    monkeypatch.setattr(sv, "get_current_boot_time", lambda: original_boot + 7200.0)

    assert not sv.is_boot_unlocked(sess_path)
    rebooted_gate = sv.SpeakerGate(
        verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path),
        session_path=sess_path,
    )
    assert not rebooted_gate.is_verified()
    assert rebooted_gate.blocked_reply("Facebook open karo") == sv.LOCKED_REPLY


def test_explicit_lock_or_sleep_re_locks_session(session_and_profile_paths, mock_bundle):
    prof_path, sess_path = session_and_profile_paths
    gate = sv.SpeakerGate(
        verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: mock_bundle, profile_path=prof_path),
        session_path=sess_path,
    )
    gate.special_reply("verify my voice", _tone(OWNER_HZ))
    assert gate.is_verified()
    assert sv.is_boot_unlocked(sess_path)

    # User explicitly locks Cyber
    lock_reply = gate.special_reply("Cyber lock")
    assert lock_reply == sv.LOCKED_NOW_REPLY
    assert not gate.is_verified()
    assert not sv.is_boot_unlocked(sess_path)

    # Check "Cyber go to sleep" lock phrase as well
    gate.special_reply("verify my voice", _tone(OWNER_HZ))
    assert gate.is_verified()
    sleep_reply = gate.special_reply("Cyber go to sleep")
    assert sleep_reply == sv.LOCKED_NOW_REPLY
    assert not gate.is_verified()
    assert not sv.is_boot_unlocked(sess_path)


# -----------------------------------------------------------------------------
# 2. Direct wake-free command execution tests
# -----------------------------------------------------------------------------

class _FakeWakeProvider:
    def __init__(self, transcript: str):
        self.last_transcript = transcript
        self.last_audio = np.zeros(16000, dtype=np.float32)

    def listen_once(self) -> bool:
        # Default wake matcher would return False since there's no "cyber wake up"
        return False


def test_direct_command_detection_helper(session_and_profile_paths):
    # Registered commands match
    assert ww.is_direct_command("Facebook open karo")
    assert ww.is_direct_command("Facebook kholo")
    assert ww.is_direct_command("meri website kholo")
    assert ww.is_direct_command("mera portfolio kholo")
    assert ww.is_direct_command("Instagram kholo")
    assert ww.is_direct_command("brightness kini aa")
    assert ww.is_direct_command("open chrome")
    assert ww.is_direct_command("Cyber, Facebook open karo")
    assert ww.is_direct_command("Hey Cyber meri website kholo")
    assert ww.is_direct_command("Cyber lock")
    assert ww.is_direct_command("Cyber go to sleep")

    # Noise and hallucinations are rejected
    assert not ww.is_direct_command("")
    assert not ww.is_direct_command("   ")
    assert not ww.is_direct_command("thank you")
    assert not ww.is_direct_command("subtitles by")
    assert not ww.is_direct_command("thanks for watching")
    assert not ww.is_direct_command("you")
    assert not ww.is_direct_command("the")


def test_direct_command_executed_in_wake_loop_when_boot_unlocked(session_and_profile_paths, mock_bundle):
    prof_path, sess_path = session_and_profile_paths
    # Mark boot unlocked
    sv.save_boot_unlock_session(verified=True, session_path=sess_path)
    assert sv.is_boot_unlocked(sess_path)

    executed_transcripts = []

    def fake_run_test(device_index=None, **kwargs):
        stt = kwargs.get("stt_provider")
        assert stt is not None, "Direct command must provide trailing-text STT stub"
        t = stt.transcribe(None)
        executed_transcripts.append(t)

    # 1. Directly speaking "Facebook open karo" without wake-word
    provider = _FakeWakeProvider("Facebook open karo")
    detected = ws.run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
    assert detected is True
    assert executed_transcripts == ["Facebook open karo"]

    # 2. Directly speaking "meri website kholo"
    executed_transcripts.clear()
    provider = _FakeWakeProvider("meri website kholo")
    detected = ws.run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
    assert detected is True
    assert executed_transcripts == ["meri website kholo"]

    # 3. Directly speaking "Instagram kholo"
    executed_transcripts.clear()
    provider = _FakeWakeProvider("Instagram kholo")
    detected = ws.run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
    assert detected is True
    assert executed_transcripts == ["Instagram kholo"]

    # 4. Directly speaking "brightness kini aa"
    executed_transcripts.clear()
    provider = _FakeWakeProvider("brightness kini aa")
    detected = ws.run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
    assert detected is True
    assert executed_transcripts == ["brightness kini aa"]

    # 5. Direct address to Cyber with command: "Cyber, Facebook open karo"
    executed_transcripts.clear()
    provider = _FakeWakeProvider("Cyber, Facebook open karo")
    detected = ws.run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
    assert detected is True
    assert executed_transcripts == ["Facebook open karo"]


def test_background_noise_ignored_even_when_boot_unlocked(session_and_profile_paths):
    prof_path, sess_path = session_and_profile_paths
    sv.save_boot_unlock_session(verified=True, session_path=sess_path)
    assert sv.is_boot_unlocked(sess_path)

    executed_transcripts = []

    def fake_run_test(**kwargs):
        executed_transcripts.append(True)

    for noise in ["thank you", "subtitles by", "thanks for watching", "the", "a", ""]:
        provider = _FakeWakeProvider(noise)
        detected = ws.run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
        assert detected is False
        assert executed_transcripts == []


def test_direct_command_not_executed_when_locked(session_and_profile_paths):
    prof_path, sess_path = session_and_profile_paths
    sv.clear_boot_unlock_session(sess_path)
    assert not sv.is_boot_unlocked(sess_path)

    executed_transcripts = []

    def fake_run_test(**kwargs):
        executed_transcripts.append(True)

    provider = _FakeWakeProvider("Facebook open karo")
    detected = ws.run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
    assert detected is False
    assert executed_transcripts == []
