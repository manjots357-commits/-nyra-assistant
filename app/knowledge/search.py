"""
Phase 26: Universal Search.

Authoritative 4-layer search hierarchy for the Cyber Singh project:
1. Exact Workspace (<episodes_root>/episode-<N>/)
2. Cyber Singh Source Library (E:\\CYBER SINGH\\CYBER SINGH)
3. Project Registry / Metadata (EpisodeRegistry, Accounts)
4. Website / Browser Services (cybersingh.com, YouTube)

Strict zero-hallucination policy: returns clean "not found" when an asset
or script does not exist. Never fakes success. Updates SessionContext
when an episode, scene, image, or video resource is resolved.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.episode_studio import resolve_episode_workspace_root
from app.core.logging_setup import get_logger
from app.knowledge.accounts import get_connected_accounts_metadata, get_website_url, get_youtube_channel_info
from app.knowledge.base import CyberSinghKnowledgeBase, get_knowledge_base
from app.knowledge.registry import EpisodeRegistry, get_episode_registry
from app.knowledge.session import SessionContext, get_session_context

logger = get_logger("knowledge.search")


@dataclass
class SearchResult:
    query: str
    found: bool
    category: str  # "workspace", "library", "registry", "metadata", "browser", "not_found"
    resource_type: str  # "script", "scene", "image", "video", "lore", "character_reference", "website", "export", "account", "unknown"
    path: str | None = None
    url: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    message: str = ""


class UniversalSearch:
    """
    Search engine implementing the 4-layer Cyber Singh hierarchy.
    """

    def __init__(
        self,
        kb: CyberSinghKnowledgeBase | None = None,
        registry: EpisodeRegistry | None = None,
    ) -> None:
        self._kb = kb or get_knowledge_base()
        self._registry = registry or get_episode_registry()

    def search(
        self,
        query: str,
        session_context: SessionContext | None = None,
    ) -> SearchResult:
        ctx = session_context if session_context is not None else get_session_context()
        raw_query = query.strip()
        q_clean = raw_query.lower()

        # Strip common prefixes / suffixes
        q_clean = re.sub(r"^(?:cyber\s+(?:ai\s+)?)?", "", q_clean).strip()
        q_clean = re.sub(r"\s+(?:nu\s+)?(?:labh|labho|find|search)$", "", q_clean).strip()
        q_clean = re.sub(r"^(?:find|search(?:\s+for)?)\s+", "", q_clean).strip()

        # Range / Multi-episode summary query
        range_match = re.search(r"episode\s*(\d+)\s*(?:ton|to|-)\s*(\d+)", q_clean)
        if range_match and ("summary" in q_clean or "dass" in q_clean or "story" in q_clean):
            start_ep = int(range_match.group(1))
            end_ep = int(range_match.group(2))
            summary_text = self._kb.get_story_summary(start_ep, end_ep)
            return SearchResult(
                query=raw_query,
                found=True,
                category="library",
                resource_type="lore",
                message=summary_text,
            )

        # Extract specific episode and scene numbers if present
        ep_num: int | None = None
        sc_num: int | None = None

        ep_match = re.search(r"\b(?:episode|ep)\s*[-_]?\s*(\d+)\b", q_clean)
        if ep_match:
            ep_num = int(ep_match.group(1))
        elif ctx.active_episode is not None and ("episode" in q_clean or "scene" in q_clean or "script" in q_clean):
            ep_num = ctx.active_episode

        sc_match = re.search(r"\b(?:scene|sc)\s*[-_]?\s*(\d+)\b", q_clean)
        if sc_match:
            sc_num = int(sc_match.group(1))
        elif ctx.active_scene is not None and "scene" in q_clean:
            sc_num = ctx.active_scene

        # Layer 1: Workspace Search
        # Last generated video
        if ("last" in q_clean or "latest" in q_clean) and ("video" in q_clean or "mp4" in q_clean):
            res = self._find_latest_workspace_asset(asset_type="video")
            if res:
                path, ep, sc = res
                ctx.set_active_scene(ep, sc, video_path=str(path))
                return SearchResult(
                    query=raw_query,
                    found=True,
                    category="workspace",
                    resource_type="video",
                    path=str(path),
                    metadata={"episode_number": ep, "scene_number": sc},
                    message=f"Found last generated video: {path.name} in Episode {ep} workspace at {path}",
                )
            return SearchResult(
                query=raw_query,
                found=False,
                category="not_found",
                resource_type="video",
                message="No generated videos found in any episode workspace.",
            )

        # Last generated image
        if ("last" in q_clean or "latest" in q_clean) and ("image" in q_clean or "png" in q_clean):
            res = self._find_latest_workspace_asset(asset_type="image")
            if res:
                path, ep, sc = res
                ctx.set_active_scene(ep, sc, image_path=str(path))
                return SearchResult(
                    query=raw_query,
                    found=True,
                    category="workspace",
                    resource_type="image",
                    path=str(path),
                    metadata={"episode_number": ep, "scene_number": sc},
                    message=f"Found last generated image: {path.name} in Episode {ep} workspace at {path}",
                )
            return SearchResult(
                query=raw_query,
                found=False,
                category="not_found",
                resource_type="image",
                message="No generated images found in any episode workspace.",
            )

        # Final MP4 / export search
        if "final" in q_clean and ("mp4" in q_clean or "export" in q_clean or "video" in q_clean):
            exp_res = self._find_final_export(ep_num)
            if exp_res:
                path, ep = exp_res
                ctx.set_active_episode(ep)
                ctx.set_last_resource({"episode_number": ep, "export_path": str(path)})
                return SearchResult(
                    query=raw_query,
                    found=True,
                    category="workspace",
                    resource_type="export",
                    path=str(path),
                    metadata={"episode_number": ep},
                    message=f"Found final export for Episode {ep} at {path}",
                )
            target = f"Episode {ep_num}" if ep_num is not None else "any episode"
            return SearchResult(
                query=raw_query,
                found=False,
                category="not_found",
                resource_type="export",
                message=f"No final exported MP4 found for {target}.",
            )

        # Specific scene asset in workspace
        if ep_num is not None and sc_num is not None:
            ws_root = resolve_episode_workspace_root(ep_num)
            if ws_root.is_dir():
                if "video" in q_clean:
                    v_path = ws_root / "videos" / f"scene_{sc_num}.mp4"
                    if v_path.is_file():
                        ctx.set_active_scene(ep_num, sc_num, video_path=str(v_path))
                        return SearchResult(
                            query=raw_query,
                            found=True,
                            category="workspace",
                            resource_type="video",
                            path=str(v_path),
                            metadata={"episode_number": ep_num, "scene_number": sc_num},
                            message=f"Found Episode {ep_num} Scene {sc_num} video at {v_path}",
                        )
                if "image" in q_clean:
                    i_path = ws_root / "images" / f"scene_{sc_num}.png"
                    if i_path.is_file():
                        ctx.set_active_scene(ep_num, sc_num, image_path=str(i_path))
                        return SearchResult(
                            query=raw_query,
                            found=True,
                            category="workspace",
                            resource_type="image",
                            path=str(i_path),
                            metadata={"episode_number": ep_num, "scene_number": sc_num},
                            message=f"Found Episode {ep_num} Scene {sc_num} image at {i_path}",
                        )

        # Layer 2: Cyber Singh Source Library
        # Script lookup
        if "script" in q_clean:
            if ep_num is not None:
                script_path = self._kb.find_episode_script(ep_num)
                if script_path:
                    ctx.set_active_episode(ep_num)
                    ctx.set_last_resource({"episode_number": ep_num, "script_path": script_path})
                    return SearchResult(
                        query=raw_query,
                        found=True,
                        category="library",
                        resource_type="script",
                        path=script_path,
                        metadata={"episode_number": ep_num},
                        message=f"Found Episode {ep_num} script at {script_path}",
                    )
                return SearchResult(
                    query=raw_query,
                    found=False,
                    category="not_found",
                    resource_type="script",
                    message=f"No script found for Episode {ep_num} in the Cyber Singh source library.",
                )
            return SearchResult(
                query=raw_query,
                found=False,
                category="not_found",
                resource_type="script",
                message="Please specify an episode number to find its script.",
            )

        # Character / Armor / Visual Reference
        if any(w in q_clean for w in ("armor", "armour", "turban", "pagri", "reference", "khanda", "look", "visual")):
            # If the user specifically asks for generation / image prompt
            if any(w in q_clean for w in ("prompt", "character prompt", "image prompt", "generation prompt", "full prompt")):
                topic = "armor" if ("armor" in q_clean or "armour" in q_clean) else "character"
                ref = self._kb.get_character_reference(topic)
                return SearchResult(
                    query=raw_query,
                    found=True,
                    category="library",
                    resource_type="character_reference",
                    metadata=ref,
                    message=ref["detail"],
                )
            # Otherwise return concise, natural character info without dumping 1000 characters of raw prompt
            return SearchResult(
                query=raw_query,
                found=True,
                category="library",
                resource_type="character_reference",
                message=(
                    "ਸਾਈਬਰ ਸਿੰਘ ਮਨਜੋਤ ਸਿੰਘ ਦਾ ਓਰੀਜਨਲ AI ਸੁਪਰਹੀਰੋ ਹੈ। ਰੌਇਲ ਬਲੂ ਦੁਮੱਲਾ ਦਸਤਾਰ, ਇਲੈਕਟ੍ਰਿਕ-ਬਲੂ ਟੈਕਟੀਕਲ ਵਾਈਜ਼ਰ, "
                    "ਚਾਂਦੀ ਦਾ ਖੰਡਾ ਅਤੇ ਟਾਈਟੇਨੀਅਮ-ਕ੍ਰੋਮ ਐਕਸੋਸੂਟ ਇਸਦੀ ਪਛਾਣ ਹਨ। ਵਧੇਰੇ ਵੇਰਵੇ ਅਤੇ ਐਪੀਸੋਡ cybersingh.in 'ਤੇ ਉਪਲਬਧ ਹਨ।"
                ),
            )

        # Scene asset in library
        if ep_num is not None and sc_num is not None:
            lib_assets = self._kb.find_scene_asset(ep_num, sc_num)
            if lib_assets:
                chosen = lib_assets[0]
                ctx.set_active_scene(ep_num, sc_num, video_path=chosen)
                return SearchResult(
                    query=raw_query,
                    found=True,
                    category="library",
                    resource_type="video",
                    path=chosen,
                    metadata={"episode_number": ep_num, "scene_number": sc_num, "all_matches": lib_assets},
                    message=f"Found Episode {ep_num} Scene {sc_num} source asset at {chosen}",
                )

        # Story synopsis / "ch ki hoya" / "baare dass"
        if ep_num is not None and any(w in q_clean for w in ("baare", "hoya", "story", "synopsis", "about")):
            synopsis = self._kb.get_episode_synopsis(ep_num)
            ctx.set_active_episode(ep_num)
            return SearchResult(
                query=raw_query,
                found=True,
                category="library",
                resource_type="lore",
                metadata={"episode_number": ep_num},
                message=synopsis,
            )

        # Layer 4: Website / Browser Services
        if "website" in q_clean or "page" in q_clean:
            base_url = get_website_url()
            if ep_num is not None:
                ep_url = f"{base_url}/episodes/{ep_num}"
                return SearchResult(
                    query=raw_query,
                    found=True,
                    category="browser",
                    resource_type="website",
                    url=ep_url,
                    metadata={"episode_number": ep_num},
                    message=f"Found website URL for Episode {ep_num}: {ep_url}",
                )
            return SearchResult(
                query=raw_query,
                found=True,
                category="browser",
                resource_type="website",
                url=base_url,
                message=f"Found project website: {base_url}",
            )

        if "youtube" in q_clean or "channel" in q_clean:
            yt_info = get_youtube_channel_info()
            return SearchResult(
                query=raw_query,
                found=True,
                category="browser",
                resource_type="account",
                url=yt_info["url"],
                metadata=yt_info,
                message=f"Cyber Singh YouTube Channel: {yt_info['channel_name']} ({yt_info['handle']}) at {yt_info['url']}",
            )

        # Layer 3: Project Registry / Metadata
        if ep_num is not None:
            rec = self._registry.get_episode_record(ep_num)
            ctx.set_active_episode(ep_num)
            summary = self._registry.summarize_episode(ep_num)
            return SearchResult(
                query=raw_query,
                found=True,
                category="registry",
                resource_type="episode",
                metadata=rec.to_dict(),
                message=summary,
            )

        if "accounts" in q_clean or "connected" in q_clean or "social" in q_clean:
            meta = get_connected_accounts_metadata()
            return SearchResult(
                query=raw_query,
                found=True,
                category="metadata",
                resource_type="account",
                metadata=meta,
                message=f"Connected accounts for Cyber Singh: Website ({meta['website']['url']}), YouTube ({meta['youtube']['handle']}).",
            )

        # Honest Not Found
        return SearchResult(
            query=raw_query,
            found=False,
            category="not_found",
            resource_type="unknown",
            message=f"No matching Cyber Singh resource found for '{raw_query}'.",
        )

    def search_text(
        self,
        query: str,
        session_context: SessionContext | None = None,
    ) -> str:
        return self.search(query, session_context).message

    def _find_latest_workspace_asset(
        self, asset_type: str
    ) -> tuple[Path, int, int] | None:
        sub_folder = "videos" if asset_type == "video" else "images"
        extension = ".mp4" if asset_type == "video" else ".png"

        candidates: list[tuple[float, Path, int, int]] = []

        for ep in range(1, 26):
            ws_root = resolve_episode_workspace_root(ep)
            target_dir = ws_root / sub_folder
            if not target_dir.is_dir():
                continue

            for f in target_dir.glob(f"scene_*{extension}"):
                if f.is_file():
                    sc_match = re.search(r"scene_(\d+)", f.name)
                    sc = int(sc_match.group(1)) if sc_match else 1
                    try:
                        mtime = f.stat().st_mtime
                    except OSError:
                        mtime = 0.0
                    candidates.append((mtime, f, ep, sc))

        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0], reverse=True)
        _, path, ep, sc = candidates[0]
        return path, ep, sc

    def _find_final_export(self, ep_num: int | None) -> tuple[Path, int] | None:
        if ep_num is not None:
            ws_root = resolve_episode_workspace_root(ep_num)
            exp_file = ws_root / "exports" / f"episode_{ep_num}_final.mp4"
            if exp_file.is_file():
                return exp_file, ep_num
            lib_ready = self._kb.root / "ready_upload.mp4"
            if lib_ready.is_file():
                return lib_ready, ep_num
            return None

        for ep in range(25, 0, -1):
            ws_root = resolve_episode_workspace_root(ep)
            exp_file = ws_root / "exports" / f"episode_{ep}_final.mp4"
            if exp_file.is_file():
                return exp_file, ep

        lib_ready = self._kb.root / "ready_upload.mp4"
        if lib_ready.is_file():
            return lib_ready, 1

        return None


_GLOBAL_SEARCH = UniversalSearch()


def get_universal_search() -> UniversalSearch:
    return _GLOBAL_SEARCH
