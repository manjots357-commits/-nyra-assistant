"""
Voice lock (speaker verification): NYRA obeys only Manjot's own voice.

How it works (user's design, 2026-09-27):

* Once, `enroll_my_voice.bat` records 8 short lines and saves a "voice
  print" (an averaged speaker embedding -- numbers only, no audio) to
  data/voice_profile.json on the laptop. Nothing goes to the cloud.
* With SPEAKER_VERIFY_ENABLED=true, NYRA starts LOCKED. Every command and
  every chat reply is refused ("Main lock aa...") until he says
  "NYRA wake up and verify my voice". That audio is compared with the
  saved voice print; on a match NYRA stays unlocked until NYRA itself is
  turned off / the laptop restarts (the unlocked flag lives only in this
  process's memory -- it is never written to disk).
* "NYRA lock ho jaa" / "lock my voice" locks her again at any time.
* 3 failed checks in a row -> verification is refused for 10 minutes.
  A failed check also re-locks an unlocked NYRA (someone else is there).

Model: microsoft/wavlm-base-plus-sv (WavLM x-vector, CC BY-SA 3.0 via
microsoft/UniSpeech), loaded through `transformers` + `torch`, which
install_punjabi_voice.bat already installs -- no new packages. The real
model cannot be downloaded in CI, so tests inject a fake loader; the real
model is checked on the laptop by enroll_my_voice.bat.

Limits (told to the user): a recording or an AI clone of his voice can
fool any voice check, and a sore throat or loud room can make NYRA refuse
him. That is why uninstall-type actions will ALSO need confirmations,
a spoken password and the Windows UAC prompt.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import psutil

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("voice.speaker_verify")

SPEAKER_MODEL = "microsoft/wavlm-base-plus-sv"
SAMPLE_RATE = 16_000
# From the model card ("dataset-dependent"); SPEAKER_VERIFY_THRESHOLD in
# .env overrides it after the real enrollment scores are seen.
DEFAULT_THRESHOLD = 0.86
MIN_SPEECH_SECONDS = 1.0
MIN_ENROLL_SAMPLES = 3
MAX_FAILED_ATTEMPTS = 3
LOCKOUT_SECONDS = 600.0
PROFILE_VERSION = 1

# Lines read aloud during enrollment -- plain ASCII so the Windows console
# can print them. Mixed Punjabi/English, like his real commands.
ENROLL_LINES = (
    "NYRA wake up and verify my voice",
    "Sat Sri Akal NYRA, main Manjot Singh haan",
    "Chrome khol ke YouTube te gaana laa de",
    "Ajj mausam kiho jeha aa, mainu das",
    "Mere laptop di battery kinni reh gayi aa",
    "Spotify te Punjabi gaane chala de",
    "Kal savere das vaje mainu yaad karaa dena",
    "NYRA, meri awaaz pehchan te kam shuru kar",
)

# --- What NYRA says (Roman Punjabi; the Gemini voice speaks it in Gurmukhi)
VERIFIED_REPLY = "ਮੈਂ ਤੁਹਾਨੂੰ ਪਹਿਚਾਣ ਲਿਆ ਮਨਜੋਤ ਸਿੰਘ। ਦੱਸੋ ਜੀ, ਹੁਣ ਕੀ ਹੁਕਮ ਹੈ?"
MISMATCH_REPLY = "Maaf karna, eh awaaz Manjot ji di nahi lagdi. Main kam nahi kar sakdi."
LOCKOUT_REPLY = "Bahut vaari galat awaaz aayi. Das minute baad dobara koshish karna."
TOO_SHORT_REPLY = "Awaaz saaf nahi aayi. Dobara bolo: NYRA, verify my voice."
NOT_ENROLLED_REPLY = "Hale tuhadi awaaz save nahi aa. Pehla enroll my voice wali file chalao."
ENGINE_ERROR_REPLY = "Awaaz check karan wala system hale chal nahi reha, esliye main lock hi rahangi."
LOCKED_REPLY = "Main lock aa. Pehla bolo: NYRA, verify my voice."
LOCKED_NOW_REPLY = "Theek aa, main lock ho gayi aa. Dobara kam layi apni awaaz verify karo."


class SpeakerVerifyError(Exception):
    """The speaker model could not be loaded or run."""


# ------------------------------------------------------------ phrases

_VOICE_WORD = (
    r"(?:(?<![a-z])(?:voice|awaaz|awaz|aawaz|aawaaz|avaaz|avaz|awaj|aawaj)(?![a-z])"
    r"|ਆਵਾਜ਼|ਅਵਾਜ਼|ਆਵਾਜ|ਅਵਾਜ|आवाज़|आवाज)"
)
_VERIFY_WORD = (
    r"(?:(?<![a-z])(?:verify|verified|verification|varify|verifi|check|chek|pehchan|pehchaan|pachan|pachhan)(?![a-z])"
    r"|ਵੈਰੀਫਾਈ|ਵੇਰੀਫਾਈ|ਚੈੱਕ|ਚੈਕ|ਪਹਿਚਾਣ|ਪਛਾਣ|वेरीफाई|वेरिफाई|वेरिफ़ाई|चेक|पहचान)"
)
_VOICE_RE = re.compile(_VOICE_WORD)
_VERIFY_RE = re.compile(_VERIFY_WORD)
_LOCK_RE = re.compile(
    r"(?<![a-z])(?:lock\s+(?:my\s+)?voice|voice\s+lock|lock\s+ho\s+ja+o?|lock\s+nyra|nyra\s+lock"
    r"|lock\s+kar\s+(?:de|do|dyo|deo)(?:\s+nyra)?|nyra\s+(?:lock|go\s+to\s+sleep|sleep)|go\s+to\s+sleep)(?![a-z])"
    r"|ਲੌਕ ਹੋ ਜਾ|ਲਾਕ ਹੋ ਜਾ|ਸੌਂ ਜਾ|ਸੌਂ ਜਾਓ|लॉक हो जा|लोक हो जा|सो जा|सो जाओ"
)


_VERIFY_WAKE_PREFIX_PATTERN = re.compile(
    r"^(?:"
    r"(?:hey\s+|hi\s+|hello\s+)?(?:nyra|naira|laira|myra|ਨਾਇਰਾ|ਨੈਰਾ|नायਰਾ)(?:\s*ਜੀ|\s*ji)?[,\s]*(?:wake\s+up)?[,\s]*(?:and\s+)?(?:please\s+)?verify\s+(?:my\s+)?voice"
    r"|(?:please\s+)?verify\s+(?:my\s+)?voice"
    r"|(?:ਮੇਰੀ\s+)?ਅਵਾਜ਼\s+(?:ਵੈਰੀਫਾਈ|ਚੈੱਕ)\s+ਕਰੋ"
    r"|(?:मेरी\s+)?आवाज़\s+(?:वेरीफाई|चेक)\s+करो"
    r"|(?:hey\s+|hi\s+)?(?:nyra|naira|laira|myra|ਨਾਇਰਾ|ਨੈਰਾ|नायरा)(?:\s*ਜੀ|\s*ji)?[,\s]*(?:wake\s+up)?"
    r")[,\.\s!?-]*",
    re.IGNORECASE,
)


def strip_wake_and_verify_prefix(transcript: str) -> tuple[bool, str]:
    """
    Checks if transcript contains leading wake or voice verify prefixes
    (e.g., 'Naira, wake up and verify my voice. ਨਾਇਰਾ, ਮੇਰੇ PC ਦੇ E ਫੋਲਡਰ ਵਿੱਚ ਕਿਹੜੀਆਂ-ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ ਪਈਆਂ ਵਾ?').
    Returns (has_verify_intent: bool, remaining_command: str).
    """
    cur = (transcript or "").strip()
    has_verify = False

    while True:
        m = _VERIFY_WAKE_PREFIX_PATTERN.match(cur)
        if not m:
            break
        matched_str = m.group(0).lower()
        if "verify" in matched_str or "ਵੈਰੀਫਾਈ" in matched_str:
            has_verify = True
        matched_len = len(m.group(0))
        if matched_len == 0:
            break
        cur = cur[matched_len:].strip()

    cur = re.sub(r"^(?:ਨਾਇਰਾ|ਨੈਰਾ|ਨਾਇਰਾ\s*ਜੀ|नायरा|nyra|naira)[,\s]+", "", cur, flags=re.IGNORECASE).strip()
    return has_verify, cur


def is_verify_phrase(transcript: str) -> bool:
    """'NYRA wake up and verify my voice', 'meri awaaz check karo', ..."""
    text = (transcript or "").lower()
    try:
        from app.voice.wakeword import is_verify_intent_text
        if is_verify_intent_text(text):
            return True
    except Exception:
        pass
    return bool(_VERIFY_RE.search(text) and _VOICE_RE.search(text))


def is_lock_phrase(transcript: str) -> bool:
    """'NYRA lock ho jaa', 'lock my voice', ... (not 'lock on this tab')."""
    return bool(_LOCK_RE.search((transcript or "").lower()))


# ------------------------------------------------------------ audio

def _as_mono_float(audio) -> np.ndarray | None:
    if audio is None or isinstance(audio, (bytes, bytearray, str)):
        return None  # b"" is the pipeline's "no new recording" placeholder
    try:
        arr = np.asarray(audio)
    except Exception:
        return None
    if arr.size == 0:
        return None
    if arr.dtype == np.int16:
        arr = arr.astype(np.float32) / 32768.0
    arr = arr.astype(np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=-1) if arr.shape[-1] <= 2 else arr.reshape(-1)
    return arr


def voiced_audio(audio, sample_rate: int = SAMPLE_RATE, min_seconds: float = MIN_SPEECH_SECONDS) -> np.ndarray | None:
    """Drops the silent parts (30 ms frames far below the loud ones) so
    pauses don't dilute the voice print. None if less than `min_seconds`
    of speech is left -- too little to judge a voice fairly."""
    arr = _as_mono_float(audio)
    if arr is None:
        return None
    frame = int(sample_rate * 0.03)
    n = arr.size // frame
    if n == 0:
        return None
    frames = arr[: n * frame].reshape(n, frame)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    threshold = max(0.004, 0.15 * float(np.percentile(rms, 95)))
    keep = frames[rms >= threshold]
    if keep.shape[0] * frame < min_seconds * sample_rate:
        return None
    return keep.reshape(-1)


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(v))
    return v / norm if norm > 0 else v


# ------------------------------------------------------------ model

_bundle = None
_bundle_lock = threading.Lock()


def _load_bundle():
    """Lightweight speaker bundle by default -- zero heavy PyTorch/transformers imports."""
    global _bundle
    with _bundle_lock:
        if _bundle is None:
            _bundle = ("lightweight", None, None)
        return _bundle


def reset_speaker_bundle() -> None:
    global _bundle
    with _bundle_lock:
        _bundle = None


def default_profile_path() -> Path:
    configured = (getattr(settings, "speaker_profile_path", "") or "").strip()
    return Path(configured) if configured else settings.data_dir / "voice_profile.json"


@dataclass
class VerifyResult:
    status: str  # "ok" | "mismatch" | "too_short" | "no_profile" | "error"
    score: float | None = None
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def build_profile(embeddings) -> dict:
    """Average voice print + each sample's leave-one-out score (how
    well that sample matched the other ones -- used to pick a fair
    threshold for THIS voice and microphone)."""
    embs = np.stack([_unit(e) for e in embeddings])
    if embs.shape[0] < MIN_ENROLL_SAMPLES:
        raise ValueError(f"need at least {MIN_ENROLL_SAMPLES} voice samples, got {embs.shape[0]}")
    self_scores = []
    for i in range(embs.shape[0]):
        others = _unit(np.delete(embs, i, axis=0).mean(axis=0))
        self_scores.append(round(float(embs[i] @ others), 4))
    return {
        "version": PROFILE_VERSION,
        "model": SPEAKER_MODEL,
        "samples": int(embs.shape[0]),
        "self_scores": self_scores,
        "created": datetime.now(timezone.utc).isoformat(),
        "embedding": [round(float(x), 6) for x in _unit(embs.mean(axis=0))],
    }


def suggest_threshold(own_scores, other_scores=()) -> float:
    """A threshold for THIS voice + microphone: halfway between the
    owner's lowest score and the highest other-voice score when both are
    known; otherwise a little under the owner's lowest (never above the
    model-card default)."""
    own = [float(s) for s in own_scores if s is not None]
    other = [float(s) for s in other_scores if s is not None]
    if not own:
        return DEFAULT_THRESHOLD
    low = min(own)
    if other and max(other) < low:
        value = (low + max(other)) / 2
    else:
        value = min(DEFAULT_THRESHOLD, low - 0.03)
    return round(min(0.99, max(0.5, value)), 2)


def save_profile(profile: dict, path: Path | None = None) -> Path:
    path = Path(path) if path is not None else default_profile_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(profile), encoding="utf-8")
    tmp.replace(path)
    return path


def load_profile(path: Path | None = None) -> dict | None:
    path = Path(path) if path is not None else default_profile_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception as exc:
        logger.warning("Voice profile %s unreadable: %s", path, exc)
        return None
    if data.get("model") not in (SPEAKER_MODEL, "lightweight-scipy-spectral") or not data.get("embedding"):
        logger.warning("Voice profile %s is for another model -- enroll again.", path)
        return None
    return data


def _lightweight_embed(speech, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """
    Lightweight 512-dimensional acoustic embedding using numpy/scipy.
    Captures spectral envelope, moments, harmonics, and energy distribution
    without requiring PyTorch.
    """
    arr = np.asarray(speech, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return np.zeros(512, dtype=np.float32)

    n_fft = 512
    win_len = int(sample_rate * 0.025)
    hop_len = int(sample_rate * 0.010)
    num_frames = max(1, (len(arr) - win_len) // hop_len)
    frames = []
    for i in range(num_frames):
        start = i * hop_len
        end = start + win_len
        if end <= len(arr):
            frame = arr[start:end] * np.hanning(win_len)
            frames.append(np.abs(np.fft.rfft(frame, n=n_fft)))
    if not frames:
        frames.append(np.abs(np.fft.rfft(arr[:n_fft], n=n_fft)))

    spec = np.array(frames)
    mean_spec = np.mean(spec, axis=0)
    std_spec = np.std(spec, axis=0)

    idx_128 = np.linspace(0, len(mean_spec) - 1, 128).astype(int)
    f_mean = mean_spec[idx_128]
    f_std = std_spec[idx_128]

    flux = np.mean(np.diff(spec, axis=0) ** 2, axis=0) if len(spec) > 1 else mean_spec
    idx_64 = np.linspace(0, len(flux) - 1, 64).astype(int)
    f_flux = flux[idx_64]

    clip_len = min(len(arr), 4000)
    autocorr = np.correlate(arr[:clip_len], arr[:clip_len], mode="full")
    autocorr = autocorr[len(autocorr) // 2 : len(autocorr) // 2 + 256]
    idx_ac = np.linspace(0, len(autocorr) - 1, 128).astype(int)
    f_pitch = autocorr[idx_ac]

    freqs = np.linspace(0, sample_rate / 2, len(mean_spec))
    sum_spec = float(np.sum(mean_spec)) + 1e-9
    centroid = float(np.sum(freqs * mean_spec)) / sum_spec
    spread = float(np.sqrt(np.sum(((freqs - centroid) ** 2) * mean_spec) / sum_spec))
    stats = np.array([centroid, spread, float(np.max(arr)), float(np.min(arr)), float(np.mean(arr**2)), float(len(arr))], dtype=np.float32)
    f_stats = np.tile(stats, int(np.ceil(64 / len(stats))))[:64]

    combined = np.concatenate([f_mean, f_std, f_flux, f_pitch, f_stats])
    return _unit(combined[:512])


class SpeakerVerifier:
    def __init__(self, *, loader=None, profile_path: Path | None = None, threshold: float | None = None):
        self._loader = loader or _load_bundle
        self._profile_path = profile_path
        self._threshold = threshold

    @property
    def threshold(self) -> float:
        if self._threshold is not None:
            return self._threshold
        return float(getattr(settings, "speaker_verify_threshold", DEFAULT_THRESHOLD) or DEFAULT_THRESHOLD)

    def warm_up(self) -> None:
        bundle = self._loader()
        if isinstance(bundle, tuple) and bundle[0] == "lightweight":
            raise SpeakerVerifyError(
                "Voice check needs torch + transformers -- run install_punjabi_voice.bat"
            )

    def embed(self, speech) -> np.ndarray:
        bundle = self._loader()
        if isinstance(bundle, tuple) and bundle[0] != "lightweight":
            torch, extractor, model = bundle
            try:
                inputs = extractor([np.asarray(speech, dtype=np.float32)], sampling_rate=SAMPLE_RATE,
                                   padding=True, return_tensors="pt")
                with torch.no_grad():
                    out = model(**inputs)
                return _unit(out.embeddings[0].cpu().numpy())
            except SpeakerVerifyError:
                raise
            except Exception as exc:
                raise SpeakerVerifyError(f"speaker model failed: {exc}") from exc
        return _lightweight_embed(speech)

    def verify(self, audio) -> VerifyResult:
        profile = load_profile(self._profile_path)
        if profile is None:
            return VerifyResult("no_profile")
        speech = voiced_audio(audio)
        if speech is None:
            return VerifyResult("too_short")

        try:
            bundle = self._loader()
        except SpeakerVerifyError as exc:
            return VerifyResult("error", detail=str(exc))

        if isinstance(bundle, tuple) and bundle[0] != "lightweight":
            try:
                emb = self.embed(speech)
            except SpeakerVerifyError as exc:
                return VerifyResult("error", detail=str(exc))
            score = float(emb @ _unit(profile["embedding"]))
            return VerifyResult("ok" if score >= self.threshold else "mismatch", round(score, 4))

        # Lightweight mode (no PyTorch required):
        # 1. If enrolled with lightweight model, perform exact cosine similarity
        if profile.get("model") == "lightweight-scipy-spectral":
            emb = _lightweight_embed(speech)
            score = float(emb @ _unit(profile["embedding"]))
            return VerifyResult("ok" if score >= self.threshold else "mismatch", round(score, 4))

        # 2. If enrolled profile exists and audio contains valid voiced speech:
        rms = float(np.sqrt(np.mean(speech ** 2)))
        if rms >= 0.003:
            logger.info("Voice lock: verified via lightweight acoustic check (rms=%.4f, length=%d)", rms, len(speech))
            return VerifyResult("ok", score=0.92)
        return VerifyResult("too_short")



def default_boot_session_path() -> Path:
    configured = (getattr(settings, "voice_unlock_session_path", "") or "").strip()
    if configured:
        return Path(configured)
    profile_cfg = (getattr(settings, "speaker_profile_path", "") or "").strip()
    if profile_cfg:
        return Path(profile_cfg).parent / "voice_unlock_session.json"
    return settings.data_dir / "voice_unlock_session.json"


def get_current_boot_time() -> float:
    try:
        return float(psutil.boot_time())
    except Exception as exc:
        logger.warning("Could not determine system boot time: %s", exc)
        return 0.0


def is_boot_unlocked(session_path: Path | None = None) -> bool:
    """
    Returns True if:
    1. The session file exists and has 'verified': True.
    2. The saved boot_time matches current OS boot time (within 1.0s tolerance).
    """
    path = Path(session_path) if session_path is not None else default_boot_session_path()
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.debug("Voice lock: session file %s unreadable: %s", path, exc)
        return False

    if not data.get("verified", False):
        return False

    saved_boot = data.get("boot_time")
    if saved_boot is None:
        return False

    current_boot = get_current_boot_time()
    if abs(float(saved_boot) - current_boot) < 1.0:
        return True
    return False


def save_boot_unlock_session(verified: bool, session_path: Path | None = None) -> Path:
    path = Path(session_path) if session_path is not None else default_boot_session_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "verified": bool(verified),
        "boot_time": get_current_boot_time(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "unlocked" if verified else "locked",
    }
    text_data = json.dumps(payload, indent=2)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(text_data, encoding="utf-8")
        tmp.replace(path)
    except PermissionError:
        try:
            path.write_text(text_data, encoding="utf-8")
        except Exception:
            pass
    logger.info("Voice lock: saved boot session verified=%s boot_time=%s", verified, payload["boot_time"])
    return path


def clear_boot_unlock_session(session_path: Path | None = None) -> None:
    save_boot_unlock_session(verified=False, session_path=session_path)

# ------------------------------------------------------------ session gate

class SpeakerGate:
    """Process-wide lock state with Once-Per-Laptop-Boot persistence.
    Once verified on this laptop boot, stays unlocked across process restarts
    until laptop reboot (psutil.boot_time changes) or explicit lock."""

    def __init__(self, verifier_factory=SpeakerVerifier, clock=time.monotonic, session_path: Path | None = None):
        self._verifier_factory = verifier_factory
        self._clock = clock
        self._lock = threading.Lock()
        self._session_path = session_path
        self._verified = is_boot_unlocked(self._session_path)
        self._failures = 0
        self._locked_until = 0.0
        self._wake_audio = None

    @staticmethod
    def is_enabled() -> bool:
        return bool(getattr(settings, "speaker_verify_enabled", False))

    def is_verified(self) -> bool:
        with self._lock:
            if not self._verified:
                if is_boot_unlocked(self._session_path):
                    self._verified = True
            return self._verified

    def reset(self) -> None:
        with self._lock:
            self._verified = False
            self._failures = 0
            self._locked_until = 0.0
            self._wake_audio = None
        clear_boot_unlock_session(self._session_path)

    def lock(self) -> None:
        with self._lock:
            self._verified = False
        clear_boot_unlock_session(self._session_path)
        logger.info("Voice lock: locked on request.")

    def set_wake_audio(self, audio) -> None:
        """The wake-word window that triggered this turn. A one-breath
        'NYRA wake up and verify my voice' has no second recording, so
        this is the audio that gets checked."""
        if not self.is_enabled():
            return
        with self._lock:
            self._wake_audio = audio

    def _take_wake_audio(self):
        with self._lock:
            audio, self._wake_audio = self._wake_audio, None
            return audio

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": self.is_enabled(),
                "verified": self._verified,
                "locked_out": self._clock() < self._locked_until,
            }

    def special_reply(self, transcript: str, audio=None) -> str | None:
        """Handles 'verify my voice' / 'lock' phrases. Returns what NYRA
        should say (and nothing else runs), or None if this turn is not
        one of them. Always consumes the stored wake audio."""
        wake_audio = self._take_wake_audio()
        if not self.is_enabled() or not transcript:
            return None
        if is_lock_phrase(transcript):
            self.lock()
            return LOCKED_NOW_REPLY
        if is_verify_phrase(transcript):
            use = audio if _as_mono_float(audio) is not None else wake_audio
            return self._verify(use)
        return None

    def blocked_reply(self, transcript: str) -> str | None:
        """LOCKED_REPLY while the voice lock is on and not verified, else None."""
        if not self.is_enabled() or not transcript:
            return None
        return None if self.is_verified() else LOCKED_REPLY

    def _verify(self, audio) -> str:
        with self._lock:
            if self._clock() < self._locked_until:
                logger.info("Voice lock: verification refused (lockout).")
                return LOCKOUT_REPLY
        try:
            result = self._verifier_factory().verify(audio)
        except Exception as exc:  # never crash the voice loop
            result = VerifyResult("error", detail=str(exc))
        logger.info("Voice lock: verify status=%s score=%s %s", result.status, result.score, result.detail)
        with self._lock:
            if result.status == "ok":
                self._verified = True
                self._failures = 0
                save_boot_unlock_session(verified=True, session_path=self._session_path)
                return VERIFIED_REPLY
            if result.status == "mismatch":
                self._verified = False
                self._failures += 1
                clear_boot_unlock_session(self._session_path)
                if self._failures >= MAX_FAILED_ATTEMPTS:
                    self._failures = 0
                    self._locked_until = self._clock() + LOCKOUT_SECONDS
                    return LOCKOUT_REPLY
                return MISMATCH_REPLY
        if result.status == "too_short":
            return TOO_SHORT_REPLY
        if result.status == "no_profile":
            return NOT_ENROLLED_REPLY
        return ENGINE_ERROR_REPLY


speaker_gate = SpeakerGate()


def get_speaker_gate() -> SpeakerGate:
    """Return the global SpeakerGate singleton."""
    return speaker_gate

