"""
Phase 3 — Watch (screen vision) tests.

Same testing philosophy as test_eyes_vision.py: we inject fakes for
every external dependency (mss, Pillow, Gemini HTTP) so these tests
run on CI with no screen, no GPU, and no API key.
"""
from __future__ import annotations

import re
import types
from unittest.mock import MagicMock, patch

import pytest

from app.ai.commands import COMMAND_REGISTRY, CommandContext, normalize


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FAKE_JPEG = b"\xff\xd8fake-screenshot-jpeg"
FAKE_VISION_REPLY = "Eh screen te VS Code khulleya pya aa, code likh reha."


def _find_command(name: str):
    for cmd in COMMAND_REGISTRY:
        if cmd.name == name:
            return cmd
    raise ValueError(f"Command {name!r} not found in COMMAND_REGISTRY")


def _make_ctx(**overrides) -> CommandContext:
    """A minimal CommandContext whose every field is a no-op lambda."""
    defaults = {}
    for field in CommandContext.__dataclass_fields__:
        defaults[field] = lambda *a, **k: None
    defaults.update(overrides)
    return CommandContext(**defaults)


# ---------------------------------------------------------------------------
# Pattern matching
# ---------------------------------------------------------------------------

class TestWatchScreenPatternMatching:
    cmd = _find_command("watch_screen")

    @pytest.mark.parametrize("phrase", [
        "screen vekh",
        "screen check karo",
        "screen te ki aa",
        "screen te ki dikh reha",
        "watch screen",
        "watch the screen",
        "whats on my screen",
        "what is on my screen",
        "what is on screen",
        "screen padhh",
        "screen padh ki likheya",
    ])
    def test_pattern_matches(self, phrase):
        assert self.cmd.match(phrase) is not None, f"Pattern should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "open chrome",
        "camera vekh",
        "focus mode",
        "volume up",
        "system status",
    ])
    def test_pattern_does_not_match_unrelated(self, phrase):
        assert self.cmd.match(phrase) is None, f"Pattern should NOT match: {phrase!r}"

    def test_question_capture_group(self):
        m = self.cmd.match("screen vekh ki chal reha")
        assert m is not None
        gd = m.groupdict()
        question = (gd.get("question") or "").strip()
        assert question, "Should capture the question after 'screen vekh'"

    def test_question2_capture_group(self):
        m = self.cmd.match("screen padh ki likheya")
        assert m is not None
        gd = m.groupdict()
        question2 = (gd.get("question2") or "").strip()
        assert question2, "Should capture question2 after 'screen padh'"


# ---------------------------------------------------------------------------
# Handler (capture_screen_jpeg → describe_image)
# ---------------------------------------------------------------------------

class TestWatchScreenHandler:
    cmd = _find_command("watch_screen")

    def test_happy_path(self):
        """Screenshot captured → Gemini replies → handler returns the reply."""
        ctx = _make_ctx()
        with (
            patch("app.vision.capture.capture_screen_jpeg", return_value=FAKE_JPEG),
            patch("app.vision.gemini_vision.describe_image", return_value=FAKE_VISION_REPLY),
        ):
            m = self.cmd.match("screen vekh")
            result = self.cmd.handle(m, ctx)
        assert result == FAKE_VISION_REPLY

    def test_capture_failure_returns_punjabi_error(self):
        """If screenshot capture fails, handler returns the error message."""
        from app.vision.capture import CaptureError

        ctx = _make_ctx()
        with patch(
            "app.vision.capture.capture_screen_jpeg",
            side_effect=CaptureError("Screenshot library install nai hoyi Sir."),
        ):
            m = self.cmd.match("screen check karo")
            result = self.cmd.handle(m, ctx)
        assert "install nai hoyi" in result

    def test_default_question_when_none_given(self):
        """When no question is captured, handler passes a Punjabi default."""
        ctx = _make_ctx()
        received_question = None

        def fake_describe(img, q, **kw):
            nonlocal received_question
            received_question = q
            return "Test answer."

        with (
            patch("app.vision.capture.capture_screen_jpeg", return_value=FAKE_JPEG),
            patch("app.vision.gemini_vision.describe_image", side_effect=fake_describe),
        ):
            m = self.cmd.match("screen vekh")
            self.cmd.handle(m, ctx)
        assert received_question is not None
        assert "screen" in received_question.lower() or "Screen" in received_question

    def test_custom_question_forwarded(self):
        """When user says 'screen vekh ki chal reha', the tail is forwarded."""
        ctx = _make_ctx()
        received_question = None

        def fake_describe(img, q, **kw):
            nonlocal received_question
            received_question = q
            return "Test answer."

        with (
            patch("app.vision.capture.capture_screen_jpeg", return_value=FAKE_JPEG),
            patch("app.vision.gemini_vision.describe_image", side_effect=fake_describe),
        ):
            m = self.cmd.match("screen vekh ki chal reha")
            self.cmd.handle(m, ctx)
        assert received_question is not None
        assert "ki chal reha" in received_question


# ---------------------------------------------------------------------------
# capture_screen_jpeg unit tests
# ---------------------------------------------------------------------------

class TestCaptureScreenJpeg:
    def test_mss_happy_path(self):
        """When mss + Pillow are available, returns JPEG bytes of the
        primary monitor (monitors[1]; [0] is the all-in-one screen)."""
        pytest.importorskip("PIL")
        fake_shot = MagicMock()
        fake_shot.size = (4, 4)
        fake_shot.bgra = b"\x00" * (4 * 4 * 4)  # real-sized BGRX pixels

        fake_sct = MagicMock()
        fake_sct.monitors = [
            {"top": 0, "left": 0, "width": 8, "height": 4},
            {"top": 0, "left": 0, "width": 4, "height": 4},
        ]
        fake_sct.grab.return_value = fake_shot
        fake_sct.__enter__ = MagicMock(return_value=fake_sct)
        fake_sct.__exit__ = MagicMock(return_value=False)
        fake_mss_mod = MagicMock()
        fake_mss_mod.mss.return_value = fake_sct

        import sys
        from app.vision import capture
        # capture imports mss lazily -- no module reload needed (a reload
        # created a new CaptureError class and broke later tests).
        with patch.dict(sys.modules, {"mss": fake_mss_mod}):
            result = capture.capture_screen_jpeg()
        assert result[:2] == b"\xff\xd8"
        fake_sct.grab.assert_called_once_with(fake_sct.monitors[1])

    def test_no_libraries_raises_capture_error(self):
        """When neither mss nor Pillow is installed, CaptureError is raised."""
        from app.vision.capture import CaptureError

        import sys
        # Hide both mss and PIL
        # capture_screen_jpeg() imports mss/PIL inside the function, so hiding
        # them in sys.modules is enough. (Reloading the module made a NEW
        # CaptureError class that no longer matched the one imported above.)
        from app.vision import capture
        with patch.dict(sys.modules, {"mss": None, "PIL": None, "PIL.ImageGrab": None, "PIL.Image": None}):
            with pytest.raises(CaptureError, match="install nai hoyi"):
                capture.capture_screen_jpeg()

    def test_imagegrab_fallback(self):
        """When mss is missing but Pillow ImageGrab works, returns JPEG bytes."""
        pytest.importorskip("PIL")  # optional dependency (pip install Pillow)
        import io
        from PIL import Image

        fake_img = Image.new("RGB", (100, 100), "red")

        import sys
        with (
            patch.dict(sys.modules, {"mss": None}),
            patch("PIL.ImageGrab.grab", return_value=fake_img),
        ):
            from app.vision.capture import capture_screen_jpeg
            result = capture_screen_jpeg()
        assert result[:2] == b"\xff\xd8", "Should return valid JPEG bytes"


# ---------------------------------------------------------------------------
# No collision with other commands
# ---------------------------------------------------------------------------

class TestWatchScreenNoCollision:
    """watch_screen patterns must not collide with eyes_look or other commands."""

    def test_camera_vekh_matches_eyes_not_watch(self):
        eyes = _find_command("eyes_look")
        watch = _find_command("watch_screen")
        assert eyes.match("camera vekh") is not None
        assert watch.match("camera vekh") is None

    def test_screen_vekh_matches_watch_not_eyes(self):
        eyes = _find_command("eyes_look")
        watch = _find_command("watch_screen")
        assert watch.match("screen vekh") is not None
        assert eyes.match("screen vekh") is None

    def test_whats_on_screen_matches_watch_only(self):
        watch = _find_command("watch_screen")
        assert watch.match("whats on my screen") is not None
        # Ensure no other command matches it
        for cmd in COMMAND_REGISTRY:
            if cmd.name == "watch_screen":
                continue
            if cmd.match("whats on my screen") is not None:
                pytest.fail(f"'whats on my screen' also matched {cmd.name}")


# ---------------------------------------------------------------------------
# INFORMATIONAL_COMMANDS includes watch_screen
# ---------------------------------------------------------------------------

class TestWatchScreenInInformationalCommands:
    def test_in_informational(self):
        from app.ai.conversation import INFORMATIONAL_COMMANDS
        assert "watch_screen" in INFORMATIONAL_COMMANDS
