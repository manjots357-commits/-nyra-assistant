"""
Frame capture for Cyber's Eyes (webcam) and Watch (screen).

Every heavy/optional dependency is imported lazily inside its function
and every failure comes back as a plain Punjabi sentence instead of an
exception -- the same rule the wake-word and TTS modules already follow,
so a missing camera library can never stop the dashboard or the voice
loop from starting.
"""
from __future__ import annotations

from app.core.logging_setup import get_logger

logger = get_logger("vision.capture")

JPEG_QUALITY = 80

NO_OPENCV_REPLY = (
    "Camera library install nai hoyi Sir. PowerShell vich eh chalao: "
    "pip install opencv-python"
)
NO_CAMERA_REPLY = "Camera khul nai rahi Sir. Vekh lyi koi hor app ne taan nai faddi hoyi."
NO_FRAME_REPLY = "Camera ton tasveer nai aayi Sir."

NO_SCREENSHOT_LIB_REPLY = (
    "Screenshot library install nai hoyi Sir. PowerShell vich eh chalao: "
    "pip install mss Pillow"
)
NO_SCREENSHOT_REPLY = "Screen da screenshot nai le saki Sir."


class CaptureError(Exception):
    """Carries an already-Punjabi, already-speakable message."""


def capture_webcam_jpeg(camera_index: int = 0, warmup_frames: int = 5) -> bytes:
    """
    Grabs one JPEG frame from the webcam.

    `warmup_frames` are read and thrown away first: most laptop cameras
    return a black or badly exposed first frame while auto-exposure
    settles, which would otherwise be what Cyber is asked to comment on.
    """
    try:
        import cv2  # type: ignore
    except Exception as exc:
        raise CaptureError(NO_OPENCV_REPLY) from exc

    cap = None
    try:
        # CAP_DSHOW is the reliable Windows backend; without it OpenCV
        # often takes several seconds to open a camera or fails outright.
        backend = getattr(cv2, "CAP_DSHOW", None)
        cap = cv2.VideoCapture(camera_index, backend) if backend else cv2.VideoCapture(camera_index)
        if not cap.isOpened():
            raise CaptureError(NO_CAMERA_REPLY)

        frame = None
        for _ in range(max(1, warmup_frames)):
            ok, candidate = cap.read()
            if ok and candidate is not None:
                frame = candidate
        if frame is None:
            raise CaptureError(NO_FRAME_REPLY)

        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
        if not ok:
            raise CaptureError(NO_FRAME_REPLY)
        return bytes(buf.tobytes())
    except CaptureError:
        raise
    except Exception as exc:
        logger.warning("Webcam capture failed: %s", exc)
        raise CaptureError(NO_CAMERA_REPLY) from exc
    finally:
        try:
            if cap is not None:
                cap.release()
        except Exception:
            pass


def capture_screen_jpeg(monitor_index: int = 0) -> bytes:
    """
    Grabs one JPEG screenshot of the primary monitor (or `monitor_index`).

    Uses `mss` (fast, cross-platform) as first choice, falls back to
    Pillow's ImageGrab on Windows.  Both are lazy imports so the command
    registry loads even without them installed.
    """
    # --- Ensure attached to interactive desktop on Windows ---
    import sys
    if sys.platform == "win32":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwinsta = user32.OpenWindowStationW("winsta0", False, 0x0000037F)
            if hwinsta:
                user32.SetProcessWindowStation(hwinsta)
                hdesk = user32.OpenDesktopW("default", 0, False, 0x01FF)
                if hdesk:
                    user32.SetThreadDesktop(hdesk)
        except Exception:
            pass

    # --- Try mss first (fast, cross-platform) ---
    try:
        import mss  # type: ignore
        from PIL import Image  # type: ignore
        import io

        with mss.mss() as sct:
            monitors = sct.monitors
            # monitors[0] is the "all in one" virtual screen; [1] is primary
            idx = min(monitor_index + 1, len(monitors) - 1)
            if idx < 1:
                idx = 1
            shot = sct.grab(monitors[idx])
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=JPEG_QUALITY)
            return buf.getvalue()
    except ImportError:
        pass  # mss or Pillow not installed, try fallback
    except Exception as exc:
        logger.warning("mss screenshot failed: %s", exc)

    # --- Fallback: Pillow ImageGrab (Windows only) ---
    try:
        from PIL import ImageGrab  # type: ignore
        import io

        img = ImageGrab.grab()
        if img is None:
            raise CaptureError(NO_SCREENSHOT_REPLY)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=JPEG_QUALITY)
        return buf.getvalue()
    except ImportError:
        raise CaptureError(NO_SCREENSHOT_LIB_REPLY)
    except CaptureError:
        raise
    except Exception as exc:
        logger.warning("Screenshot capture failed: %s", exc)
        raise CaptureError(NO_SCREENSHOT_REPLY) from exc
