"""Generate and display vetted local images in the Cyber console."""

from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import Lock
from uuid import uuid4

from app.core.config import settings

_ID = re.compile(r"[a-f0-9]{32}")
_SERIAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_lock = Lock()
_latest: dict | None = None


def _directory() -> Path:
    return Path(settings.data_dir).resolve() / "hud-media"


def media_path(image_id: str) -> Path | None:
    if not _ID.fullmatch(image_id):
        return None
    directory = _directory()
    path = directory / f"{image_id}.png"
    return path if path.is_file() and path.resolve().parent == directory else None


def latest_media() -> dict | None:
    with _lock:
        return dict(_latest) if _latest else None


def clear_media() -> None:
    global _latest
    with _lock:
        _latest = None


def _publish(content: bytes, title: str) -> Path:
    global _latest

    from PIL import Image

    if not 0 < len(content) <= 12 * 1024 * 1024:
        raise ValueError("Invalid image size.")
    with Image.open(BytesIO(content), formats=("PNG", "JPEG", "WEBP")) as image:
        if image.width * image.height > 16_000_000:
            raise ValueError("Image dimensions exceed the dashboard limit.")
        clean = image.convert("RGB")

    image_id = uuid4().hex
    directory = _directory()
    directory.mkdir(parents=True, exist_ok=True)
    if directory.resolve() != directory:
        raise ValueError("Invalid media directory.")
    path = directory / f"{image_id}.png"
    clean.save(path, format="PNG")
    with _lock:
        _latest = {"id": image_id, "title": title}
    return path


def generate_preview(prompt: str) -> str:
    from tempfile import TemporaryDirectory

    from app.image.tools import get_image_provider

    with TemporaryDirectory(prefix="cyber-image-") as scratch:
        output = Path(scratch) / "generated.png"
        provider = get_image_provider()
        result = provider.generate_image(prompt, "", output)
        if not result.ok:
            return result.message
        _publish(output.read_bytes(), "Generated image")
    return "ਤਸਵੀਰ ਤਿਆਰ ਹੈ। ਸਕ੍ਰੀਨ ’ਤੇ ਵੇਖ ਲਓ ਜੀ।"


def _adb_target() -> tuple[str | None, str]:
    serial = os.getenv("CYBER_ANDROID_SERIAL", "").strip()
    if not _SERIAL.fullmatch(serial):
        return None, ""
    return shutil.which("adb.exe" if os.name == "nt" else "adb"), serial


def android_ready() -> bool:
    executable, serial = _adb_target()
    return bool(executable and serial)


def capture_phone_preview() -> str:
    executable, serial = _adb_target()
    if not executable or not serial:
        return "Android screenshot ਲਈ ADB ਅਤੇ paired device ਦਾ CYBER_ANDROID_SERIAL ਸੈੱਟ ਕਰੋ ਜੀ।"
    try:
        result = subprocess.run(
            [executable, "-s", serial, "exec-out", "screencap", "-p"],
            capture_output=True, check=True, timeout=12,
        )
        _publish(result.stdout, "Android screenshot")
    except (subprocess.SubprocessError, OSError, ValueError):
        return "ਫੋਨ ਤੋਂ screenshot ਨਹੀਂ ਆਇਆ। Android connection ਅਤੇ pairing ਚੈੱਕ ਕਰੋ ਜੀ।"
    return "Android screenshot ਸਕ੍ਰੀਨ ’ਤੇ ਆ ਗਿਆ ਜੀ।"
