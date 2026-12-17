"""Shared settings for the local Cyber display."""

from threading import Lock
from typing import Literal

Theme = Literal["cyan", "amber", "red"]
Reactor = Literal["sphere", "ring", "wire"]
ReactorSize = Literal["small", "medium", "large"]
ReactorSpeed = Literal["slow", "normal", "fast"]
Effect = Literal["pulse", "scan", "flash", "shake", "glitch"]

_lock = Lock()
_defaults = {
    "theme": "cyan", "reactor": "sphere", "size": "medium", "speed": "normal",
    "reactor_visible": True, "orbit": False, "diagnostics": False,
}
_settings = {**_defaults, "effect": None, "effect_id": 0}


def snapshot() -> dict:
    with _lock:
        return dict(_settings)


def update(
    *,
    theme: Theme | None = None,
    reactor: Reactor | None = None,
    size: ReactorSize | None = None,
    speed: ReactorSpeed | None = None,
    reactor_visible: bool | None = None,
    orbit: bool | None = None,
    diagnostics: bool | None = None,
    effect: Effect | None = None,
    reset: bool = False,
) -> dict:
    with _lock:
        if reset:
            _settings.update(_defaults, effect=None)
        supplied = {
            "theme": theme, "reactor": reactor, "size": size, "speed": speed,
            "reactor_visible": reactor_visible, "orbit": orbit, "diagnostics": diagnostics,
        }
        _settings.update({key: value for key, value in supplied.items() if value is not None})
        if effect is not None:
            _settings["effect"] = effect
            _settings["effect_id"] += 1
        return dict(_settings)
