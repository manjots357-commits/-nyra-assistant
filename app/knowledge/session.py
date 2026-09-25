"""
Phase 26: Session Context Tracking.

Maintains conversation/session context across turns:
- active episode
- active scene
- active image
- active video
- active project
- last safely resolved resource

Allows follow-up requests like "hun is ton video banao" to safely resolve
the active scene/image without guessing.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SessionContext:
    active_episode: int | None = None
    active_scene: int | None = None
    active_image: str | None = None
    active_video: str | None = None
    active_project: str | None = None
    last_resolved_resource: dict[str, Any] | None = None

    def set_active_episode(self, episode_number: int | None) -> None:
        self.active_episode = episode_number

    def set_active_scene(
        self,
        episode_number: int,
        scene_number: int,
        image_path: str | None = None,
        video_path: str | None = None,
    ) -> None:
        self.active_episode = episode_number
        self.active_scene = scene_number
        if image_path:
            self.active_image = str(image_path)
        if video_path:
            self.active_video = str(video_path)

    def set_last_resource(self, resource: dict[str, Any]) -> None:
        self.last_resolved_resource = resource
        if "episode_number" in resource and resource["episode_number"] is not None:
            self.active_episode = int(resource["episode_number"])
        if "scene_number" in resource and resource["scene_number"] is not None:
            self.active_scene = int(resource["scene_number"])
        if resource.get("image_path"):
            self.active_image = str(resource["image_path"])
        if resource.get("video_path"):
            self.active_video = str(resource["video_path"])

    def has_active_scene(self) -> bool:
        return self.active_episode is not None and self.active_scene is not None

    def clear(self) -> None:
        self.active_episode = None
        self.active_scene = None
        self.active_image = None
        self.active_video = None
        self.active_project = None
        self.last_resolved_resource = None


_LOCK = threading.Lock()
_SESSION = SessionContext()


def get_session_context() -> SessionContext:
    with _LOCK:
        return _SESSION


def reset_session_context() -> None:
    with _LOCK:
        _SESSION.clear()
