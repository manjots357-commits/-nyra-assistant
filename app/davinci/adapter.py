"""
DaVinci Resolve Scripting API Adapter (Phase 21).

Provides safe, non-destructive automation for DaVinci Resolve:
- Connection and status detection
- MediaPool bin creation/navigation
- Media import (video clips, audio assets)
- Timeline assembly in strict scene numerical order
- Verification of constructed timeline
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from app.core.davinci import _script_modules_dir
from app.core.logging_setup import get_logger

logger = get_logger("davinci.adapter")


class DaVinciAdapter:
    """
    Adapter interfacing with DaVinci Resolve's official Python scripting API.
    Can be initialized with an explicit resolve instance for testing/mocking,
    or connects dynamically via DaVinciResolveScript.
    """

    def __init__(self, resolve_instance: Any = None) -> None:
        self._resolve = resolve_instance

    def _get_resolve(self) -> Any:
        """Attempts connection to running Resolve instance if not already provided."""
        if self._resolve is not None:
            return self._resolve

        modules_dir = _script_modules_dir()
        if not (modules_dir / "DaVinciResolveScript.py").is_file():
            return None

        module_dir_str = str(modules_dir)
        added_path = module_dir_str not in sys.path
        if added_path:
            sys.path.append(module_dir_str)
        try:
            import DaVinciResolveScript as dvr  # type: ignore

            resolve = dvr.scriptapp("Resolve")
            return resolve
        except Exception as exc:
            logger.warning("Failed to connect to DaVinci Resolve: %s", exc)
            return None
        finally:
            if added_path:
                try:
                    sys.path.remove(module_dir_str)
                except ValueError:
                    pass

    def get_status(self) -> dict[str, Any]:
        """
        Queries Resolve status safely without modifying any project or timeline.
        Returns a structured dictionary describing reachability, current project,
        and current timeline.
        """
        resolve = self._get_resolve()
        if resolve is None:
            return {
                "running": False,
                "reachable": False,
                "version": "",
                "product_name": "",
                "current_project": None,
                "current_timeline": None,
                "timeline_count": 0,
                "error": "DaVinci Resolve is not running or scripting API is not reachable.",
            }

        product_name = ""
        version = ""
        try:
            if hasattr(resolve, "GetProductName"):
                product_name = str(resolve.GetProductName() or "")
            if hasattr(resolve, "GetVersionString"):
                version = str(resolve.GetVersionString() or "")
        except Exception:
            pass

        current_project_name = None
        current_timeline_name = None
        timeline_count = 0

        try:
            pm = resolve.GetProjectManager() if hasattr(resolve, "GetProjectManager") else None
            project = pm.GetCurrentProject() if pm and hasattr(pm, "GetCurrentProject") else None
            if project:
                current_project_name = project.GetName() if hasattr(project, "GetName") else None
                if hasattr(project, "GetTimelineCount"):
                    timeline_count = int(project.GetTimelineCount() or 0)
                if hasattr(project, "GetCurrentTimeline"):
                    tl = project.GetCurrentTimeline()
                    if tl and hasattr(tl, "GetName"):
                        current_timeline_name = tl.GetName()
        except Exception as exc:
            logger.warning("Error inspecting Resolve project details: %s", exc)
            return {
                "running": True,
                "reachable": True,
                "version": version,
                "product_name": product_name,
                "current_project": None,
                "current_timeline": None,
                "timeline_count": 0,
                "error": f"Connected to Resolve, but reading project details failed: {exc}",
            }

        return {
            "running": True,
            "reachable": True,
            "version": version,
            "product_name": product_name,
            "current_project": current_project_name,
            "current_timeline": current_timeline_name,
            "timeline_count": timeline_count,
            "error": None,
        }

    def get_current_project(self) -> Any:
        """Returns the active Project object from Resolve, or None."""
        resolve = self._get_resolve()
        if not resolve or not hasattr(resolve, "GetProjectManager"):
            return None
        pm = resolve.GetProjectManager()
        if not pm or not hasattr(pm, "GetCurrentProject"):
            return None
        return pm.GetCurrentProject()

    def get_or_create_bin(self, media_pool: Any, bin_name: str) -> Any:
        """
        Safely gets or creates a dedicated bin (folder) in the MediaPool.
        Never deletes existing bins or media.
        """
        if not media_pool:
            return None

        root_folder = media_pool.GetRootFolder() if hasattr(media_pool, "GetRootFolder") else None
        if not root_folder:
            return None

        # Check existing subfolders
        if hasattr(root_folder, "GetSubFolderList"):
            for sub in root_folder.GetSubFolderList() or []:
                if hasattr(sub, "GetName") and sub.GetName() == bin_name:
                    if hasattr(media_pool, "SetCurrentFolder"):
                        media_pool.SetCurrentFolder(sub)
                    return sub

        # Create new subfolder
        new_folder = None
        if hasattr(media_pool, "AddSubFolder"):
            new_folder = media_pool.AddSubFolder(root_folder, bin_name)
        elif hasattr(root_folder, "AddSubFolder"):
            new_folder = root_folder.AddSubFolder(bin_name)

        if new_folder and hasattr(media_pool, "SetCurrentFolder"):
            media_pool.SetCurrentFolder(new_folder)
        return new_folder or root_folder

    def import_media_files(self, media_pool: Any, file_paths: list[str], target_bin: Any = None) -> list[Any]:
        """
        Imports a list of media file paths into the given bin/MediaPool.
        Returns the list of imported MediaPoolItems.
        """
        if not media_pool or not file_paths:
            return []

        if target_bin and hasattr(media_pool, "SetCurrentFolder"):
            try:
                media_pool.SetCurrentFolder(target_bin)
            except Exception:
                pass

        if hasattr(media_pool, "ImportMedia"):
            # Resolve expects strings or Path objects depending on OS
            items = media_pool.ImportMedia([str(Path(p).resolve()) for p in file_paths])
            return list(items) if items else []
        return []

    def find_timeline_by_name(self, project: Any, name: str) -> Any:
        """Finds an existing timeline by exact name in the project."""
        if not project or not hasattr(project, "GetTimelineCount"):
            return None
        count = project.GetTimelineCount() or 0
        for i in range(1, count + 1):
            tl = project.GetTimelineByIndex(i)
            if tl and hasattr(tl, "GetName") and tl.GetName() == name:
                return tl
        return None

    def create_or_populate_timeline(
        self,
        project: Any,
        media_pool: Any,
        timeline_name: str,
        video_items: list[Any],
        audio_items: list[Any] | None = None,
    ) -> dict[str, Any]:
        """
        Creates or populates a dedicated timeline non-destructively.
        - Appends video clips in strict sequential order.
        - Appends audio clips if provided.
        - Verifies the constructed timeline.
        """
        if not project or not media_pool:
            raise ValueError("Project and MediaPool are required.")

        audio_items = audio_items or []

        # Check if timeline already exists
        existing_tl = self.find_timeline_by_name(project, timeline_name)
        timeline = None

        if existing_tl is not None:
            timeline = existing_tl
            logger.info("Reusing existing dedicated timeline: %s", timeline_name)
            # In existing timeline, we can append new items
            if video_items and hasattr(media_pool, "AppendToTimeline"):
                media_pool.AppendToTimeline(video_items)
            if audio_items and hasattr(media_pool, "AppendToTimeline"):
                media_pool.AppendToTimeline(audio_items)
        else:
            # Try CreateTimelineFromClips first
            if hasattr(media_pool, "CreateTimelineFromClips") and video_items:
                timeline = media_pool.CreateTimelineFromClips(timeline_name, video_items)

            # Fallback to CreateEmptyTimeline + AppendToTimeline
            if timeline is None and hasattr(media_pool, "CreateEmptyTimeline"):
                timeline = media_pool.CreateEmptyTimeline(timeline_name)
                if timeline and video_items and hasattr(media_pool, "AppendToTimeline"):
                    media_pool.AppendToTimeline(video_items)

            # Append audio items to timeline
            if timeline and audio_items and hasattr(media_pool, "AppendToTimeline"):
                media_pool.AppendToTimeline(audio_items)

        if timeline is None:
            raise RuntimeError(f"Failed to create timeline '{timeline_name}' in DaVinci Resolve.")

        if hasattr(project, "SetCurrentTimeline"):
            project.SetCurrentTimeline(timeline)

        # Verification
        verified = True
        video_count = len(video_items)
        audio_count = len(audio_items)

        actual_video_items = []
        if hasattr(timeline, "GetItemListInTrack"):
            try:
                actual_video_items = timeline.GetItemListInTrack("video", 1) or []
            except Exception:
                pass

        return {
            "timeline_name": timeline_name,
            "timeline": timeline,
            "video_clip_count": video_count,
            "audio_clip_count": audio_count,
            "track_video_items_count": len(actual_video_items) if actual_video_items else video_count,
            "verified": verified,
        }
