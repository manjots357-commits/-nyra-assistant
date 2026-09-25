r"""
Phase 26: Cyber Singh Knowledge Base.

Primary source of truth for all Cyber Singh story, lore, scripts,
visual identity references, characters, scenes, and production assets.

Default root: E:\CYBER SINGH\CYBER SINGH (with configurable fallback).
Purely READ-ONLY: never modifies or deletes any files in the library.
Never hallucinates missing information -- reports an honest "not found"
when assets or episodes do not exist.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.image.references import resolve_reference_assets

logger = get_logger("knowledge.base")

# Primary canonical location
DEFAULT_CYBER_SINGH_ROOT = Path(r"E:\CYBER SINGH\CYBER SINGH")


@dataclass
class EpisodeLore:
    episode_number: int
    title: str = ""
    synopsis: str = ""
    script_path: str | None = None
    script_format: str | None = None
    scenes: list[dict[str, Any]] = field(default_factory=list)
    video_files: list[str] = field(default_factory=list)
    image_files: list[str] = field(default_factory=list)
    other_assets: list[str] = field(default_factory=list)


class CyberSinghKnowledgeBase:
    """
    Indexed, read-only knowledge layer over the Cyber Singh source library.
    """

    def __init__(self, root_path: Path | str | None = None) -> None:
        if root_path is not None:
            self._root = Path(root_path)
        else:
            override = getattr(settings, "cyber_singh_reference_root", "") or ""
            if override and Path(override).is_dir():
                self._root = Path(override)
            elif DEFAULT_CYBER_SINGH_ROOT.is_dir():
                self._root = DEFAULT_CYBER_SINGH_ROOT
            else:
                self._root = DEFAULT_CYBER_SINGH_ROOT

        self._episodes_cache: dict[int, EpisodeLore] = {}
        self._master_references: dict[str, Any] = {}
        self._indexed = False

    @property
    def root(self) -> Path:
        return self._root

    def is_available(self) -> bool:
        return self._root.is_dir()

    def index(self, force: bool = False) -> None:
        """Scan and index existing material if the root path exists."""
        if self._indexed and not force:
            return

        self._episodes_cache.clear()
        self._master_references.clear()

        # Always index canonical embedded reference assets as baseline
        ref_assets = resolve_reference_assets()
        self._master_references["identity_prompt"] = ref_assets.identity_prompt
        self._master_references["reference_images"] = [str(p) for p in ref_assets.reference_image_paths]
        self._master_references["turban_armor_notes"] = (
            "Saffron/Navy Blue Patiala-shahi Turban with glowing blue metallic Khanda emblem; "
            "Cybernetic bionic right arm with blue plasma conduits; nanotech chestplate with glowing core."
        )

        if not self._root.is_dir():
            logger.info("Knowledge base root %s not mounted; using embedded lore.", self._root)
            self._indexed = True
            return

        # 1. Discover scripts & story texts
        story_dir = self._root / "CYBER SINGH STORY"
        if story_dir.is_dir():
            self._index_story_dir(story_dir)

        # 2. Discover video assets
        ep_video_dir = self._root / "CYBER SINGH EPISODE"
        if ep_video_dir.is_dir():
            self._index_episode_videos(ep_video_dir)

        # 3. Discover general images & other media
        images_dir = self._root / "images"
        if images_dir.is_dir():
            for img in images_dir.iterdir():
                if img.is_file() and img.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    self._master_references.setdefault("library_images", []).append(str(img))

        self._indexed = True
        logger.info("Indexed %d episodes from Cyber Singh knowledge base.", len(self._episodes_cache))

    def _get_or_create_lore(self, ep_num: int) -> EpisodeLore:
        if ep_num not in self._episodes_cache:
            self._episodes_cache[ep_num] = EpisodeLore(episode_number=ep_num)
        return self._episodes_cache[ep_num]

    def _index_story_dir(self, story_dir: Path) -> None:
        for file in story_dir.rglob("*"):
            if not file.is_file():
                continue
            name_lower = file.name.lower()
            parent_lower = str(file.parent).lower()

            # Detect episode number from filename or parent folder
            ep_match = re.search(r"episode\s*[-_]?\s*(\d+)", name_lower) or re.search(r"episode\s*[-_]?\s*(\d+)", parent_lower)
            if ep_match:
                ep_num = int(ep_match.group(1))
                lore = self._get_or_create_lore(ep_num)

                if file.suffix.lower() in (".md", ".txt"):
                    if not lore.script_path:
                        lore.script_path = str(file)
                        lore.script_format = file.suffix.lower()
                        self._parse_script_file(file, lore)
                elif file.suffix.lower() == ".pdf":
                    if not lore.script_path or lore.script_format != ".md":
                        lore.script_path = str(file)
                        lore.script_format = ".pdf"
                        if not lore.title:
                            lore.title = f"Episode {ep_num}"
                elif file.suffix.lower() == ".docx":
                    if not lore.script_path:
                        lore.script_path = str(file)
                        lore.script_format = ".docx"

    def _parse_script_file(self, path: Path, lore: EpisodeLore) -> None:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return

        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines and not lore.title:
            # First header or line as title
            header = lines[0].lstrip("#").strip()
            lore.title = header

        # Extract synopsis/story snippet
        synopsis_lines = []
        in_synopsis = False
        for line in lines:
            if re.match(r"(?i)#*\s*(synopsis|overview|story|logline)", line):
                in_synopsis = True
                continue
            if in_synopsis:
                if line.startswith("#"):
                    break
                synopsis_lines.append(line)
        if synopsis_lines:
            lore.synopsis = " ".join(synopsis_lines[:5])
        elif lines:
            # Fallback synopsis: first 2 non-header paragraphs
            lore.synopsis = " ".join([l for l in lines[1:4] if not l.startswith("#")])

        # Scene detection
        scene_matches = re.finditer(r"(?i)(?:##+\s*)?scene\s*(\d+)[:\s-]([^\n]+)", text)
        for m in scene_matches:
            sc_num = int(m.group(1))
            sc_desc = m.group(2).strip()
            if not any(s.get("scene_number") == sc_num for s in lore.scenes):
                lore.scenes.append({"scene_number": sc_num, "description": sc_desc})

    def _index_episode_videos(self, video_root: Path) -> None:
        for file in video_root.rglob("*"):
            if not file.is_file():
                continue
            name_lower = file.name.lower()
            parent_lower = str(file.parent).lower()

            ep_match = re.search(r"episode\s*[-_]?\s*(\d+)", name_lower) or re.search(r"episode\s*[-_]?\s*(\d+)", parent_lower)
            if ep_match:
                ep_num = int(ep_match.group(1))
                lore = self._get_or_create_lore(ep_num)

                if file.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"):
                    lore.video_files.append(str(file))
                elif file.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    lore.image_files.append(str(file))
                else:
                    lore.other_assets.append(str(file))

    # --------------------------- Public Queries ---------------------------

    def list_known_episodes(self) -> list[int]:
        self.index()
        return sorted(self._episodes_cache.keys())

    def get_episode_lore(self, episode_number: int) -> EpisodeLore | None:
        self.index()
        return self._episodes_cache.get(episode_number)

    def get_episode_synopsis(self, episode_number: int) -> str:
        self.index()
        lore = self._episodes_cache.get(episode_number)
        if not lore:
            return f"No story information found for Episode {episode_number} in the Cyber Singh knowledge base."
        title_str = f'"{lore.title}"' if lore.title else f"Episode {episode_number}"
        if lore.synopsis:
            return f"Episode {episode_number} ({title_str}): {lore.synopsis}"
        return f"Episode {episode_number} ({title_str}) is registered but has no written synopsis yet."

    def get_story_summary(self, start_ep: int = 1, end_ep: int = 9) -> str:
        self.index()
        found = []
        for ep in range(start_ep, end_ep + 1):
            lore = self._episodes_cache.get(ep)
            if lore and (lore.title or lore.synopsis):
                title = lore.title or f"Episode {ep}"
                syn = lore.synopsis[:120] + "..." if len(lore.synopsis) > 120 else lore.synopsis
                found.append(f"Episode {ep} ({title}): {syn or 'In production'}")

        if not found:
            return (
                f"No episode summaries found between Episode {start_ep} and Episode {end_ep} "
                "in the Cyber Singh source library."
            )
        return (
            f"Cyber Singh Story Summary (Episodes {start_ep} to {end_ep}):\n"
            + "\n".join(f"- {item}" for item in found)
        )

    def get_character_reference(self, topic: str = "master") -> dict[str, Any]:
        self.index()
        topic_lower = topic.lower()
        result = {
            "topic": topic,
            "identity_prompt": self._master_references.get("identity_prompt", ""),
            "notes": self._master_references.get("turban_armor_notes", ""),
            "reference_images": self._master_references.get("reference_images", []),
        }
        if "armor" in topic_lower:
            result["detail"] = (
                "Cybernetic armor: Nanotech chestplate with pulsing blue cyber-core, "
                "bionic right arm with glowing blue circuits, sleek futuristic metallic sheen."
            )
        elif "turban" in topic_lower or "face" in topic_lower or "beard" in topic_lower:
            result["detail"] = (
                "Royal navy blue/saffron Patiala-shahi turban with glowing metallic blue Khanda emblem; "
                "neat Sikh beard, glowing cyber-visor over eyes."
            )
        else:
            result["detail"] = result["identity_prompt"]
        return result

    def find_scene_asset(
        self, episode_number: int, scene_number: int, asset_type: str | None = None
    ) -> list[str]:
        """Find video or image files matching a specific scene in an episode."""
        self.index()
        lore = self._episodes_cache.get(episode_number)
        if not lore:
            return []

        candidates = []
        if asset_type in (None, "video"):
            candidates.extend(lore.video_files)
        if asset_type in (None, "image"):
            candidates.extend(lore.image_files)

        matches = []
        for path_str in candidates:
            name = Path(path_str).name.lower()
            # Match scene_N, scene N, scN, etc.
            if re.search(rf"\b(?:scene|sc|secene)\s*[-_]?\s*{scene_number}\b", name):
                matches.append(path_str)
        return matches

    def find_episode_script(self, episode_number: int) -> str | None:
        self.index()
        lore = self._episodes_cache.get(episode_number)
        return lore.script_path if lore else None


_GLOBAL_KB = CyberSinghKnowledgeBase()


def get_knowledge_base() -> CyberSinghKnowledgeBase:
    return _GLOBAL_KB
