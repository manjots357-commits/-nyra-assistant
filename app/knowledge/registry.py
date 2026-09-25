"""
Phase 26: Episode Registry.

Searchable registry and index for every discovered Cyber Singh episode.
Combines:
1. Cyber Singh source library (scripts, story texts, raw assets)
2. Episode Studio workspaces (<episodes_root>/episode-<N>/)
3. SQLite episode database records (persisted state & story analysis)

Strictly reuses the existing EpisodeState enum -- does NOT create a
second state machine.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.core.episode_studio import resolve_episode_workspace_root
from app.core.episodes import Episode, EpisodeState, get_episode, get_or_create_episode
from app.knowledge.base import get_knowledge_base
from app.youtube.tools import check_episode_youtube_status


@dataclass
class EpisodeRecord:
    episode_number: int
    title: str = ""
    script_location: str | None = None
    source_documents: list[str] = field(default_factory=list)
    scenes: list[dict[str, Any]] = field(default_factory=list)
    workspace_path: str | None = None
    state: EpisodeState = EpisodeState.STORY_RECEIVED
    generated_images: list[str] = field(default_factory=list)
    generated_videos: list[str] = field(default_factory=list)
    qc_status: dict[str, str] = field(default_factory=dict)
    thumbnail_status: str = "PENDING"
    metadata_status: str = "PENDING"
    export_status: str = "PENDING"
    approval_status: str = "PENDING"
    publishing_status: str = "UNPUBLISHED"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["state"] = self.state.value
        return d


class EpisodeRegistry:
    """
    Searchable, unified episode registry.
    """

    def __init__(self) -> None:
        self._kb = get_knowledge_base()

    def get_episode_record(self, episode_number: int) -> EpisodeRecord:
        """
        Builds a complete, authoritative record for an episode by
        unifying the source knowledge library, the workspace files, and
        the SQLite episode database. Never fails.
        """
        record = EpisodeRecord(episode_number=episode_number)

        # 1. Knowledge Base data (lore, title, scripts)
        lore = self._kb.get_episode_lore(episode_number)
        if lore:
            record.title = lore.title or f"Episode {episode_number}"
            record.script_location = lore.script_path
            if lore.script_path:
                record.source_documents.append(lore.script_path)
            record.source_documents.extend(lore.other_assets)
            if lore.scenes:
                record.scenes = list(lore.scenes)

        # 2. Episode Database record (state, story analysis)
        ep = get_episode(episode_number)
        if ep:
            record.state = ep.state
            if ep.episode_name and not record.title:
                record.title = ep.episode_name

            # Story analysis scenes take precedence if available
            db_scenes = (ep.story_analysis or {}).get("scenes") or []
            if db_scenes:
                record.scenes = db_scenes

            yt_status = check_episode_youtube_status(ep)
            record.publishing_status = yt_status
            if yt_status in ("READY_TO_UPLOAD", "UPLOAD_PENDING", "UPLOADED", "PUBLISHED"):
                record.approval_status = "READY"

        # 3. Workspace filesystem inspection (images, videos, logs, exports)
        ws_root = resolve_episode_workspace_root(episode_number)
        if ws_root.is_dir():
            record.workspace_path = str(ws_root)

            # Images
            imgs_dir = ws_root / "images"
            if imgs_dir.is_dir():
                record.generated_images = [
                    str(p) for p in imgs_dir.glob("scene_*.png") if p.is_file()
                ]

            # Videos
            vids_dir = ws_root / "videos"
            if vids_dir.is_dir():
                record.generated_videos = [
                    str(p) for p in vids_dir.glob("scene_*.mp4") if p.is_file()
                ]

            # QC status from scenes
            if record.scenes:
                for sc in record.scenes:
                    sn = sc.get("scene_number")
                    if sn is not None:
                        img_qc = sc.get("image_qc_status", "UNVERIFIED")
                        vid_qc = sc.get("video_qc_status", "UNVERIFIED")
                        record.qc_status[f"scene_{sn}_image"] = img_qc
                        record.qc_status[f"scene_{sn}_video"] = vid_qc

            # Thumbnail -- Phase 15's Episode Studio workspace uses the
            # singular "thumbnail" subfolder (see
            # app/core/episode_studio.py::WORKSPACE_SUBDIRS); Phase 22's
            # real thumbnail engine (app/thumbnail/tools.py) writes
            # exactly this filename. Corrected from a stale "thumbnails"
            # (plural) guess made before Phase 22 existed.
            thumb_file = ws_root / "thumbnail" / f"thumbnail_ep{episode_number}.png"
            if thumb_file.is_file():
                record.thumbnail_status = "READY"

            # Final export
            export_file = ws_root / "exports" / f"episode_{episode_number}_final.mp4"
            if export_file.is_file():
                record.export_status = "READY"

        return record

    def list_all_episodes(self) -> list[EpisodeRecord]:
        """List all episodes known to either the library or database."""
        known_numbers = set(self._kb.list_known_episodes())

        # Also check local SQLite database
        for ep_num in range(1, 26):
            if get_episode(ep_num) is not None:
                known_numbers.add(ep_num)

        # Also check workspaces
        for ep_num in range(1, 26):
            if resolve_episode_workspace_root(ep_num).is_dir():
                known_numbers.add(ep_num)

        if not known_numbers:
            return []

        return [self.get_episode_record(n) for n in sorted(known_numbers)]

    def summarize_episode(self, episode_number: int) -> str:
        """Detailed spoken/textual summary of everything about this episode."""
        rec = self.get_episode_record(episode_number)
        state_name = rec.state.value.replace("_", " ").lower()
        title_str = f'"{rec.title}"' if rec.title else f"Episode {episode_number}"

        parts = [
            f"Episode {episode_number} ({title_str})",
            f"production state: {state_name}",
        ]
        if rec.script_location:
            parts.append(f"script: {Path(rec.script_location).name}")
        if rec.scenes:
            parts.append(f"{len(rec.scenes)} scenes")
        if rec.generated_images:
            parts.append(f"{len(rec.generated_images)} images generated")
        if rec.generated_videos:
            parts.append(f"{len(rec.generated_videos)} videos generated")
        if rec.workspace_path:
            parts.append(f"workspace: active")
        else:
            parts.append("workspace: not created")

        return "; ".join(parts) + "."

    def summarize_range(self, start_ep: int, end_ep: int) -> str:
        """Summarize story and production progress across a range of episodes."""
        return self._kb.get_story_summary(start_ep, end_ep)


_GLOBAL_REGISTRY = EpisodeRegistry()


def get_episode_registry() -> EpisodeRegistry:
    return _GLOBAL_REGISTRY
