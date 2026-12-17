"""
Voice lock (app/voice/speaker_verify.py): Cyber obeys only Manjot's voice.

User's design (2026-09-27): with SPEAKER_VERIFY_ENABLED=true Cyber starts
locked and does NOTHING until "Cyber wake up and verify my voice" matches
the saved voice print; then she stays unlocked until Cyber is turned off /
the laptop restarts (in-memory flag only), or "Cyber lock ho jaa".

The real WavLM model cannot be downloaded in CI, so a fake model turns a
test tone into a "voice print" (its frequency band): same tone = same
speaker, different tone = someone else. The real model is checked on the
laptop by enroll_my_voice.bat.
"""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from app.ai.conversation import ConversationSession
from app.voice import speaker_verify as sv
from app.voice import wake_service as ws

SR = 16_000
OWNER_HZ = 220.0
OTHER_HZ = 1250.0


def tone(hz, seconds=2.0, amp=0.3, pad=0.0):
    t = np.arange(int(SR * seconds)) / SR
    x = (amp * np.sin(2 * np.pi * hz * t)).astype(np.float32)
    if pad:
        z = np.zeros(int(SR * pad), dtype=np.float32)
        x = np.concatenate([z, x, z])
    return x


class FakeTensor:
    def __init__(self, a):
        self.a = a

    def __getitem__(self, i):
        return FakeTensor(self.a[i])

    def cpu(self):
        return self

    def numpy(self):
        return self.a


class FakeTorch:
    def no_grad(self):
        return contextlib.nullcontext()


class FakeExtractor:
    def __call__(self, batch, sampling_rate=None, padding=None, return_tensors=None):
        assert sampling_rate == SR
        return {"input_values": batch}


class FakeModel:
    def __init__(self):
        self.calls = 0

    def __call__(self, input_values=None):
        self.calls += 1
        embs = []
        for a in input_values:
            spec = np.abs(np.fft.rfft(np.asarray(a), n=SR))[:4000]
            embs.append(spec.reshape(40, 100).sum(axis=1))
        out = type("Out", (), {})()
        out.embeddings = FakeTensor(np.stack(embs))
        return out


@pytest.fixture
def bundle():
    return (FakeTorch(), FakeExtractor(), FakeModel())


@pytest.fixture
def profile_path(tmp_path, set_setting):
    path = tmp_path / "voice_profile.json"
    set_setting("speaker_profile_path", str(path))
    return path


@pytest.fixture
def enrolled(bundle, profile_path):
    v = sv.SpeakerVerifier(loader=lambda: bundle)
    embs = [v.embed(sv.voiced_audio(tone(OWNER_HZ, amp=a))) for a in (0.2, 0.3, 0.4, 0.5)]
    sv.save_profile(sv.build_profile(embs))
    return profile_path


@pytest.fixture
def gate(bundle, set_setting):
    set_setting("speaker_verify_enabled", True)
    clock = {"t": 1000.0}
    g = sv.SpeakerGate(verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: bundle),
                       clock=lambda: clock["t"])
    g.clock = clock
    return g


# ------------------------------------------------------------ phrases

@pytest.mark.parametrize("text", [
    "Cyber wake up and verify my voice",
    "and verify my voice",
    "Verify my voice.",
    "meri awaaz verify karo",
    "meri awaaz check karo",
    "awaz pehchan",
    "ਮੇਰੀ ਆਵਾਜ਼ ਵੈਰੀਫਾਈ ਕਰੋ",
    "मेरी आवाज़ वेरीफाई करो",
])
def test_verify_phrases(text):
    assert sv.is_verify_phrase(text)


@pytest.mark.parametrize("text", [
    "check my invoice", "verify this email", "awaaz vadha de", "voice note bhej",
    "chrome kholo", "", "lock on this tab",
])
def test_not_verify_phrases(text):
    assert not sv.is_verify_phrase(text)


@pytest.mark.parametrize("text,expected", [
    ("Cyber lock ho jaa", True), ("lock ho jao", True), ("lock my voice", True),
    ("voice lock", True), ("lock cyber", True), ("ਲੌਕ ਹੋ ਜਾ", True),
    ("lock on this tab", False), ("lock this screen", False), ("unlock chrome", False),
])
def test_lock_phrases(text, expected):
    assert sv.is_lock_phrase(text) is expected


# ------------------------------------------------------------ audio / profile

def test_silence_is_trimmed_and_too_little_speech_is_rejected():
    assert sv.voiced_audio(np.zeros(SR * 3, dtype=np.float32)) is None
    assert sv.voiced_audio(tone(OWNER_HZ, seconds=0.5, pad=1.0)) is None
    kept = sv.voiced_audio(tone(OWNER_HZ, seconds=2.0, pad=1.5))
    assert kept is not None and 1.8 * SR <= kept.size <= 2.1 * SR
    assert sv.voiced_audio(b"") is None and sv.voiced_audio(None) is None
    pcm16 = (tone(OWNER_HZ) * 32767).astype(np.int16)
    assert sv.voiced_audio(pcm16) is not None


def test_profile_is_numbers_only_and_round_trips(enrolled):
    data = json.loads(Path(enrolled).read_text(encoding="utf-8"))
    assert data["model"] == sv.SPEAKER_MODEL and data["samples"] == 4
    assert len(data["embedding"]) == 40 and min(data["self_scores"]) > 0.95
    assert set(data) == {"version", "model", "samples", "self_scores", "created", "embedding"}
    assert sv.load_profile() is not None


def test_profile_for_another_model_or_too_few_samples(tmp_path):
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"model": "other", "embedding": [1.0]}), encoding="utf-8")
    assert sv.load_profile(p) is None
    assert sv.load_profile(tmp_path / "missing.json") is None
    with pytest.raises(ValueError):
        sv.build_profile([np.ones(4), np.ones(4)])


def test_verifier_owner_other_short_missing_and_broken(bundle, enrolled, tmp_path):
    v = sv.SpeakerVerifier(loader=lambda: bundle)
    own = v.verify(tone(OWNER_HZ, amp=0.35, pad=0.5))
    assert own.ok and own.score > 0.95
    other = v.verify(tone(OTHER_HZ))
    assert other.status == "mismatch" and other.score < 0.5
    assert v.verify(tone(OWNER_HZ, seconds=0.4)).status == "too_short"
    assert sv.SpeakerVerifier(loader=lambda: bundle, profile_path=tmp_path / "none.json").verify(
        tone(OWNER_HZ)).status == "no_profile"

    def boom():
        raise sv.SpeakerVerifyError("no torch")

    broken = sv.SpeakerVerifier(loader=boom).verify(tone(OWNER_HZ))
    assert broken.status == "error" and "no torch" in broken.detail


def test_incompatible_voice_profile_fails_closed(bundle, profile_path):
    sv.save_profile({"model": sv.SPEAKER_MODEL, "embedding": [1.0, 0.0]}, profile_path)
    verifier = sv.SpeakerVerifier(loader=lambda: bundle, profile_path=profile_path)
    assert verifier.verify(tone(OWNER_HZ)).status == "error"


def test_threshold_comes_from_settings(set_setting):
    set_setting("speaker_verify_threshold", 0.7)
    assert sv.SpeakerVerifier(loader=lambda: None).threshold == 0.7


def test_suggest_threshold():
    assert sv.suggest_threshold([0.95, 0.93], [0.41]) == 0.67
    assert sv.suggest_threshold([0.95, 0.80]) == 0.75  # capped at the default
    assert sv.suggest_threshold([0.99]) == sv.DEFAULT_THRESHOLD
    assert sv.suggest_threshold([0.9], [0.95]) == 0.75  # other >= own: keep default
    assert sv.suggest_threshold([], []) == sv.DEFAULT_THRESHOLD
    assert sv.suggest_threshold([None, 0.9], [None]) == 0.75


def test_missing_torch_is_a_clean_error(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_torch(name, *a, **k):
        if name in ("torch", "transformers"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    sv.reset_speaker_bundle()
    monkeypatch.setattr(builtins, "__import__", no_torch)
    with pytest.raises(sv.SpeakerVerifyError, match="install_punjabi_voice.bat"):
        sv.SpeakerVerifier().warm_up()
    sv.reset_speaker_bundle()


# ------------------------------------------------------------ gate

def test_disabled_by_default_changes_nothing(enrolled):
    g = sv.SpeakerGate()
    assert not g.is_enabled()
    assert g.blocked_reply("chrome kholo") is None
    assert g.special_reply("Cyber wake up and verify my voice", tone(OTHER_HZ)) is None
    assert g.special_reply("Cyber lock ho jaa") is None


def test_locked_until_owner_verifies_then_stays_unlocked(gate, enrolled):
    assert gate.blocked_reply("chrome kholo") == sv.LOCKED_REPLY
    assert gate.special_reply("chrome kholo", tone(OWNER_HZ)) is None  # a command is not a verify
    assert gate.special_reply("Cyber wake up and verify my voice", tone(OWNER_HZ)) == sv.VERIFIED_REPLY
    for _ in range(20):
        assert gate.blocked_reply("chrome kholo") is None
    gate.clock["t"] += 10 * 3600  # hours later: still unlocked (only restart/off/lock ends it)
    assert gate.blocked_reply("time ki hoya") is None


def test_lock_phrase_locks_again(gate, enrolled):
    gate.special_reply("verify my voice", tone(OWNER_HZ))
    assert gate.special_reply("Cyber lock ho jaa") == sv.LOCKED_NOW_REPLY
    assert gate.blocked_reply("chrome kholo") == sv.LOCKED_REPLY


def test_restart_starts_locked_and_nothing_is_saved(gate, enrolled, tmp_path, bundle, monkeypatch):
    gate.special_reply("verify my voice", tone(OWNER_HZ))
    assert gate.is_verified()
    # Once-Per-Laptop-Boot: Same boot session -> remains unlocked across process restarts
    after_restart = sv.SpeakerGate(verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: bundle))
    assert after_restart.is_verified()
    assert after_restart.blocked_reply("chrome kholo") is None

    # Different boot session (simulated reboot) -> starts locked
    real_boot = sv.get_current_boot_time()
    monkeypatch.setattr(sv, "get_current_boot_time", lambda: real_boot + 1000.0)
    after_reboot = sv.SpeakerGate(verifier_factory=lambda: sv.SpeakerVerifier(loader=lambda: bundle))
    assert not after_reboot.is_verified()
    assert after_reboot.blocked_reply("chrome kholo") == sv.LOCKED_REPLY


def test_other_voice_is_refused_and_relocks(gate, enrolled):
    gate.special_reply("verify my voice", tone(OWNER_HZ))
    assert gate.special_reply("verify my voice", tone(OTHER_HZ)) == sv.MISMATCH_REPLY
    assert gate.blocked_reply("chrome kholo") == sv.LOCKED_REPLY


def test_three_wrong_voices_lock_out_for_ten_minutes(gate, enrolled):
    assert gate.special_reply("verify my voice", tone(OTHER_HZ)) == sv.MISMATCH_REPLY
    assert gate.special_reply("verify my voice", tone(OTHER_HZ)) == sv.MISMATCH_REPLY
    assert gate.special_reply("verify my voice", tone(OTHER_HZ)) == sv.LOCKOUT_REPLY
    # even the owner must wait
    assert gate.special_reply("verify my voice", tone(OWNER_HZ)) == sv.LOCKOUT_REPLY
    gate.clock["t"] += sv.LOCKOUT_SECONDS + 1
    assert gate.special_reply("verify my voice", tone(OWNER_HZ)) == sv.VERIFIED_REPLY


def test_short_audio_not_enrolled_and_engine_error(gate, profile_path, bundle, set_setting):
    assert gate.special_reply("verify my voice", tone(OWNER_HZ)) == sv.NOT_ENROLLED_REPLY
    v = sv.SpeakerVerifier(loader=lambda: bundle)
    sv.save_profile(sv.build_profile([v.embed(tone(OWNER_HZ))] * 3))
    assert gate.special_reply("verify my voice", tone(OWNER_HZ, seconds=0.3)) == sv.TOO_SHORT_REPLY

    def boom():
        raise sv.SpeakerVerifyError("model missing")

    broken = sv.SpeakerGate(verifier_factory=lambda: sv.SpeakerVerifier(loader=boom))
    assert broken.special_reply("verify my voice", tone(OWNER_HZ)) == sv.ENGINE_ERROR_REPLY
    assert broken.blocked_reply("chrome kholo") == sv.LOCKED_REPLY  # fails closed


def test_voice_check_uses_only_the_current_turn(gate, enrolled):
    assert gate.special_reply("verify my voice", tone(OWNER_HZ)) == sv.VERIFIED_REPLY
    gate.lock()
    assert gate.special_reply("verify my voice") == sv.MIC_REQUIRED_REPLY
    assert gate.special_reply("verify my voice", b"") == sv.TOO_SHORT_REPLY
    assert not gate.is_verified()


def test_lock_requested_during_verification_takes_precedence(tmp_path, set_setting):
    set_setting("speaker_verify_enabled", True)

    class Verifier:
        def verify(self, audio):
            gate.lock()
            return sv.VerifyResult("ok", 0.99)

    session = tmp_path / "voice_unlock_session.json"
    gate = sv.SpeakerGate(verifier_factory=Verifier, session_path=session)
    assert gate.special_reply("verify my voice", tone(OWNER_HZ)) == sv.LOCKED_REPLY
    assert not sv.is_boot_unlocked(session)


# ------------------------------------------------------------ voice turns

class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class TextSTT:
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio, initial_prompt=""):
        return self.text


class Ctx:
    def __init__(self):
        self.opened = []

    def open_application(self, name):
        self.opened.append(name)

    def open_url(self, url):
        self.opened.append(url)

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def live_gate(gate, monkeypatch):
    monkeypatch.setattr(sv, "speaker_gate", gate)
    monkeypatch.setattr(ws, "speaker_gate", gate)
    import app.voice.pipeline as pipeline

    monkeypatch.setattr(pipeline, "speaker_gate", gate)
    return gate


def _turn(text, voice_hz, session, ctx, tts):
    return ws.run_conversation_turn(
        record_fn=lambda *a, **k: tone(voice_hz), stt_provider=TextSTT(text),
        tts_provider=tts, command_context=ctx, session=session,
    )


def test_conversation_turn_refuses_commands_and_chat_while_locked(live_gate, enrolled, monkeypatch):
    import app.ai.conversation as conv

    monkeypatch.setattr(conv, "build_conversational_reply",
                        lambda *a, **k: pytest.fail("AI must not answer while locked"))
    session, ctx, tts = ConversationSession(), Ctx(), FakeTTS()
    session.start()
    assert _turn("notepad kholo", OWNER_HZ, session, ctx, tts) is True
    assert _turn("mainu ek joke sunao", OWNER_HZ, session, ctx, tts) is True
    assert ctx.opened == []
    assert tts.spoken == [sv.LOCKED_REPLY, sv.LOCKED_REPLY]
    assert session.is_active()  # he can verify without the wake word again


def test_conversation_turn_verify_then_command_runs(live_gate, enrolled):
    session, ctx, tts = ConversationSession(), Ctx(), FakeTTS()
    session.start()
    _turn("verify my voice", OWNER_HZ, session, ctx, tts)
    assert tts.spoken == [sv.VERIFIED_REPLY]
    _turn("notepad kholo", OWNER_HZ, session, ctx, tts)
    assert ctx.opened == ["notepad"]


def test_conversation_turn_other_voice_cannot_verify(live_gate, enrolled):
    session, ctx, tts = ConversationSession(), Ctx(), FakeTTS()
    session.start()
    _turn("verify my voice", OTHER_HZ, session, ctx, tts)
    _turn("notepad kholo", OTHER_HZ, session, ctx, tts)
    assert tts.spoken == [sv.MISMATCH_REPLY, sv.LOCKED_REPLY] and ctx.opened == []


def test_exit_still_works_while_locked(live_gate, enrolled):
    session, ctx, tts = ConversationSession(), Ctx(), FakeTTS()
    session.start()
    assert _turn("bye cyber", OWNER_HZ, session, ctx, tts) is False


class WakeProvider:
    def __init__(self, transcript, audio):
        self.transcript = transcript
        self.last_audio = audio

    def listen_once(self):
        return True, self.transcript


def test_one_breath_wake_up_and_verify_my_voice(live_gate, enrolled, monkeypatch):
    monkeypatch.setattr(ws, "_refine_trailing_text_with_command_stt", lambda provider, text: text)
    ws.voice_state.set_state(ws.VoiceState.STANDBY)
    tts, ctx = FakeTTS(), Ctx()

    def turn(**kw):
        return ws.run_conversation_turn(tts_provider=tts, **{**kw, "command_context": ctx})

    session = ConversationSession()
    assert ws.run_wake_loop_iteration(
        WakeProvider("Cyber wake up and verify my voice", tone(OWNER_HZ)),
        session=session, conversation_turn_fn=turn,
    )
    assert tts.spoken == [sv.VERIFIED_REPLY] and live_gate.is_verified()


@pytest.mark.parametrize(("speaker_hz", "wake_allowed"), [(OWNER_HZ, True), (OTHER_HZ, False)])
def test_bare_wake_phrase_checks_the_current_speaker(live_gate, enrolled, monkeypatch, speaker_hz, wake_allowed):
    from app.voice import wakeword

    monkeypatch.setattr(wakeword, "_quiet_mode", True)
    monkeypatch.setattr(ws, "_refine_trailing_text_with_command_stt", lambda provider, text: text)
    ws.voice_state.set_state(ws.VoiceState.STANDBY)
    session, tts = ConversationSession(), FakeTTS()
    assert ws.run_wake_loop_iteration(
        WakeProvider("Cyber, wake up", tone(speaker_hz)), session=session,
        conversation_turn_fn=lambda **kwargs: ws.run_conversation_turn(tts_provider=tts, **kwargs),
    )
    assert live_gate.is_verified() is wake_allowed
    assert session.stay_awake is wake_allowed
    assert wakeword.is_quiet_mode() is not wake_allowed
    expected = sv.VERIFIED_REPLY if wake_allowed else sv.MISMATCH_REPLY
    assert tts.spoken == [expected]


def test_one_breath_verify_with_someone_elses_voice(live_gate, enrolled, monkeypatch):
    monkeypatch.setattr(ws, "_refine_trailing_text_with_command_stt", lambda provider, text: text)
    ws.voice_state.set_state(ws.VoiceState.STANDBY)
    tts = FakeTTS()
    ws.run_wake_loop_iteration(
        WakeProvider("Cyber wake up and verify my voice", tone(OTHER_HZ)),
        session=ConversationSession(),
        conversation_turn_fn=lambda **kw: ws.run_conversation_turn(tts_provider=tts, **kw),
    )
    assert tts.spoken == [sv.MISMATCH_REPLY] and not live_gate.is_verified()


def test_first_wake_turn_checks_the_microphone_recording(live_gate, enrolled):
    tts = FakeTTS()
    ws.run_first_wake_turn(
        record_fn=lambda *args, **kwargs: tone(OWNER_HZ),
        stt_provider=TextSTT("verify my voice"), tts_provider=tts,
        command_context=Ctx(), session=ConversationSession(),
    )
    assert tts.spoken == [sv.VERIFIED_REPLY]
    assert live_gate.is_verified()


def test_dashboard_voice_test_path_is_locked_too(live_gate, enrolled):
    from app.voice.pipeline import run_voice_test

    ctx, tts = Ctx(), FakeTTS()
    res = run_voice_test(record_fn=lambda *a, **k: tone(OWNER_HZ), stt_provider=TextSTT("notepad kholo"),
                         tts_provider=tts, command_context=ctx)
    assert res.response == sv.LOCKED_REPLY and ctx.opened == []


def test_settings_and_env_example_document_voice_lock():
    from app.core.config import settings

    assert settings.speaker_verify_enabled is False
    if os.getenv("SPEAKER_VERIFY_THRESHOLD") is None:
        assert settings.speaker_verify_threshold == 0.75
    snap = settings.redacted()
    assert "speaker_verify_enabled" in snap and "speaker_verify_threshold" in snap
    env = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    for key in ("SPEAKER_VERIFY_ENABLED=false", "SPEAKER_VERIFY_THRESHOLD=", "enroll_my_voice.bat"):
        assert key in env


def test_enroll_script_uses_the_real_app_code():
    root = Path(__file__).resolve().parents[1]
    src = (root / "enroll_my_voice.py").read_text(encoding="utf-8")
    assert "from app.voice.speaker_verify import" in src and "save_profile" in src
    bat = (root / "enroll_my_voice.bat").read_text(encoding="utf-8")
    assert "enroll_my_voice.py" in bat and ".venv" in bat


def test_enroll_script_end_to_end_with_fake_mic(monkeypatch, tmp_path, bundle, profile_path, capsys):
    """The whole enroll_my_voice.py flow: 8 lines (one silent retry),
    own test, other-voice test, profile saved, scores logged, no audio kept."""
    import importlib.util
    import builtins

    import app.voice.microphone as mic
    from app.voice.errors import NoSpeechDetectedError

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("enroll_my_voice", root / "enroll_my_voice.py")
    enroll = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(enroll)

    clips = [None] + [tone(OWNER_HZ, amp=0.2 + 0.03 * i) for i in range(8)] + [tone(OWNER_HZ), tone(OTHER_HZ)]

    def fake_record(seconds, device=None, *a, **k):
        clip = clips.pop(0)
        if clip is None:
            raise NoSpeechDetectedError("silent")
        return clip

    answers = iter(["y"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(answers) if "(y/n)" in prompt else "")
    monkeypatch.setattr(mic, "record_audio", fake_record)
    monkeypatch.setattr(mic, "resolve_device_index", lambda interactive=False: None)
    monkeypatch.setattr(sv, "_load_bundle", lambda: bundle)
    monkeypatch.chdir(tmp_path)

    existing_files = set(tmp_path.iterdir())
    assert enroll.main() == 0
    assert clips == []
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    assert profile["samples"] == 8
    log = (tmp_path / "voice_enroll_log.txt").read_text(encoding="utf-8")
    assert "[TEST own] status=ok" in log and "[TEST other] status=mismatch" in log
    assert "[SUGGEST] SPEAKER_VERIFY_THRESHOLD=" in log
    assert "SPEAKER_VERIFY_ENABLED=true" in capsys.readouterr().out
    assert {p.name for p in set(tmp_path.iterdir()) - existing_files} == {"voice_enroll_log.txt", "voice_profile.json"}


def test_test_my_voice_script_logs_scores(monkeypatch, tmp_path, bundle, enrolled):
    import builtins
    import importlib.util

    import app.voice.microphone as mic

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("test_my_voice_script", root / "test_my_voice.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    clips = [tone(OWNER_HZ), tone(OTHER_HZ)]
    answers = iter(["1", "2", "q"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(answers))
    monkeypatch.setattr(mic, "record_audio", lambda *a, **k: clips.pop(0))
    monkeypatch.setattr(mic, "resolve_device_index", lambda interactive=False: None)
    monkeypatch.setattr(sv, "_load_bundle", lambda: bundle)
    monkeypatch.chdir(tmp_path)

    assert script.main() == 0
    log = (tmp_path / "voice_enroll_log.txt").read_text(encoding="utf-8")
    assert "[TEST own] status=ok" in log and "[TEST other] status=mismatch" in log
    assert "[SUGGEST] own=" in log
    assert "test_my_voice.py" in (root / "test_my_voice.bat").read_text(encoding="utf-8")


def test_quiet_laptop_mic_speech_is_kept_but_room_noise_is_not():
    """Real laptop 2026-09-27: a normally spoken 'Cyber wake up and verify my
    voice' came back 'too_short' -- the fixed 0.004 floor dropped the quiet
    parts. Soft speech over a quiet room must now count; noise alone not."""
    rng = np.random.default_rng(0)
    noise = (0.0005 * rng.standard_normal(SR * 4)).astype(np.float32)
    speech = noise.copy()
    speech[SR:SR + int(SR * 1.2)] += tone(OWNER_HZ, seconds=1.2, amp=0.008)
    kept = sv.voiced_audio(speech)
    assert kept is not None and 1.0 * SR <= kept.size <= 1.4 * SR
    assert sv.voiced_audio(noise) is None
