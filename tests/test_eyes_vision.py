"""
Tests for Phase 2: Eyes (app/vision/*).

No camera, no network, no API key is ever touched: the webcam grab and
the httpx client are both injected/monkeypatched, matching how the voice
tests fake record_fn/stt_provider/tts_provider.
"""
from __future__ import annotations

import base64
import dataclasses
import json

import pytest

from app.ai.orchestrator import find_command
from app.vision import gemini_vision
from app.vision.capture import NO_OPENCV_REPLY, CaptureError, capture_webcam_jpeg
from app.vision.gemini_vision import FAILED_REPLY, NOT_CONFIGURED_REPLY, describe_image


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeClient:
    """Stands in for httpx.Client; records the request for assertions."""

    last_request: dict = {}

    def __init__(self, response=None, timeout=None):
        self._response = response or FakeResponse(
            payload={"candidates": [{"content": {"parts": [{"text": "Neeli shirt paayi hoyi aa Sir."}]}}]}
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, headers=None, json=None):
        FakeClient.last_request = {"url": url, "headers": headers or {}, "json": json or {}}
        return self._response


def _factory(response=None):
    def make(timeout=None):
        return FakeClient(response=response, timeout=timeout)
    return make


@pytest.fixture(autouse=True)
def _configured_key(monkeypatch):
    # Settings is a frozen dataclass: swap the module's copy instead of mutating it.
    monkeypatch.setattr(
        gemini_vision,
        "settings",
        dataclasses.replace(gemini_vision.settings, gemini_api_key="test-key", gemini_model="gemini-3.6-flash"),
    )


# ------------------------------------------------------------- happy path

def test_describe_image_returns_the_model_answer():
    answer = describe_image(b"\xff\xd8fake-jpeg", "eh ki aa?", client_factory=_factory())
    assert answer == "Neeli shirt paayi hoyi aa Sir."


def test_image_is_sent_as_base64_inline_data():
    describe_image(b"JPEGBYTES", "eh ki aa?", client_factory=_factory())
    parts = FakeClient.last_request["json"]["contents"][0]["parts"]
    inline = parts[0]["inline_data"]
    assert inline["mime_type"] == "image/jpeg"
    assert base64.b64decode(inline["data"]) == b"JPEGBYTES"
    assert parts[1]["text"] == "eh ki aa?"


def test_request_uses_the_configured_model_and_key_header():
    describe_image(b"x", "q", client_factory=_factory())
    req = FakeClient.last_request
    assert "gemini-3.6-flash:generateContent" in req["url"]
    assert req["headers"]["x-goog-api-key"] == "test-key"


def test_nyra_persona_is_sent_so_the_answer_stays_punjabi():
    from app.ai.brain import NYRA_PERSONA

    describe_image(b"x", "q", client_factory=_factory())
    sent = FakeClient.last_request["json"]["systemInstruction"]["parts"][0]["text"]
    assert sent == NYRA_PERSONA


def test_empty_question_falls_back_to_a_punjabi_default():
    describe_image(b"x", "   ", client_factory=_factory())
    text = FakeClient.last_request["json"]["contents"][0]["parts"][1]["text"]
    assert text == "Eh tasveer vich ki dikh reha?"


# ------------------------------------------------------------- failures

def test_missing_api_key_gives_a_punjabi_setup_message(monkeypatch):
    monkeypatch.setattr(gemini_vision, "settings", dataclasses.replace(gemini_vision.settings, gemini_api_key=""))
    assert describe_image(b"x", "q", client_factory=_factory()) == NOT_CONFIGURED_REPLY


def test_no_image_bytes_is_handled():
    assert "tasveer" in describe_image(b"", "q", client_factory=_factory())


def test_http_error_never_raises():
    bad = FakeResponse(status_code=404, payload={"error": {"message": "model gone"}})
    assert describe_image(b"x", "q", client_factory=_factory(bad)) == FAILED_REPLY


def test_network_exception_never_raises():
    def exploding(timeout=None):
        raise RuntimeError("no network")
    assert describe_image(b"x", "q", client_factory=exploding) == FAILED_REPLY


def test_unparseable_response_never_raises():
    weird = FakeResponse(payload={"unexpected": True})
    assert describe_image(b"x", "q", client_factory=_factory(weird)) == FAILED_REPLY


def test_all_error_replies_are_punjabi_not_english():
    for reply in (NOT_CONFIGURED_REPLY, FAILED_REPLY, NO_OPENCV_REPLY):
        lowered = reply.lower()
        for english in ("sorry", "could not", "i cannot", "please try"):
            assert english not in lowered


# ---------------------------------------------------------------- capture

def test_missing_opencv_raises_capture_error_with_install_hint(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def blocked(name, *a, **kw):
        if name == "cv2":
            raise ImportError("no cv2")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", blocked)
    with pytest.raises(CaptureError) as err:
        capture_webcam_jpeg()
    assert "pip install opencv-python" in str(err.value)


# ------------------------------------------------------------ voice command

@pytest.mark.parametrize("phrase", [
    "camera vekh", "webcam vekh", "camera naal vekho",
    "vekh ke dass", "what do you see", "eyes on", "mainu vekh",
])
def test_eyes_phrases_route_to_eyes_look(phrase):
    cmd, _ = find_command(phrase)
    assert cmd is not None and cmd.name == "eyes_look", phrase


def test_eyes_reply_is_spoken_in_full_not_short_acked():
    from app.ai.conversation import INFORMATIONAL_COMMANDS
    assert "eyes_look" in INFORMATIONAL_COMMANDS


def test_camera_failure_is_spoken_not_raised(monkeypatch):
    """A dead camera must come back as a sentence NYRA can say."""
    from app.ai import commands as cmds

    monkeypatch.setattr(
        "app.vision.capture.capture_webcam_jpeg",
        lambda *a, **kw: (_ for _ in ()).throw(CaptureError("Camera khul nai rahi Sir.")),
    )
    cmd, match = find_command("camera vekh")
    reply = cmd.handle(match, None)
    assert reply == "Camera khul nai rahi Sir."
