"""
Full Laptop File & Folder Indexer and File Opener for NYRA.

Indexes folders, projects, videos, images, documents, and code directories across:
- Desktop, Documents, Downloads, Pictures, Videos
- Root project directories under C:\\Users\\hp\\

Safely excludes:
- .venv, node_modules, .git, AppData, __pycache__, and kisan-saathi.
Never modifies user files.
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from app.core.logging_setup import get_logger

logger = get_logger("files.laptop_indexer")

# Common root directories to index
HOME_DIR = Path(os.path.expanduser("~")).resolve()

EXCLUDED_DIR_NAMES = frozenset({
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "appdata",
    "__pycache__",
    ".cache",
    ".idea",
    ".vscode",
    ".gemini",
    "kisan-saathi",
    "dist",
    "build",
    "$recycle.bin",
    "system volume information",
    "application data",
    "local settings",
    "cookies",
    "recent",
    "sendto",
    "start menu",
    "templates",
    "netneighborhood",
    "printneighborhood",
})

MEDIA_EXTS = frozenset({
    ".mp4", ".mov", ".mkv", ".avi", ".webm",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg",
    ".mp3", ".wav", ".aac", ".flac",
})

DOC_CODE_EXTS = frozenset({
    ".pdf", ".docx", ".doc", ".txt", ".md", ".json",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".csv", ".xlsx",
})


@dataclass
class IndexedItem:
    name: str
    path: str
    is_dir: bool
    parent: str
    ext: str = ""
    size_bytes: int = 0
    modified_time: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LaptopIndexer:
    """Fast, threaded, in-memory indexer for user laptop folders and files."""

    def __init__(self, home_dir: Path | None = None, max_depth: int = 4) -> None:
        self.home_dir = Path(home_dir or HOME_DIR).resolve()
        self.max_depth = max_depth
        self._items: list[IndexedItem] = []
        self._projects: list[IndexedItem] = []
        self._lock = threading.Lock()
        self._last_indexed_time: float = 0.0
        self._is_indexing: bool = False
        self._has_indexed: bool = False

    def get_scan_roots(self) -> list[Path]:
        """Resolves target scan roots."""
        roots: list[Path] = []
        standard_folders = ["Desktop", "Documents", "Downloads", "Pictures", "Videos"]
        for sf in standard_folders:
            p = self.home_dir / sf
            if p.is_dir():
                roots.append(p)

        # Include project folders directly under HOME_DIR
        try:
            for entry in os.scandir(self.home_dir):
                if entry.is_dir():
                    name_lower = entry.name.lower()
                    if name_lower not in EXCLUDED_DIR_NAMES and not name_lower.startswith("."):
                        p = Path(entry.path)
                        if p not in roots:
                            roots.append(p)
        except Exception as exc:
            logger.debug("Error discovering scan roots: %s", exc)

        return roots

    def index_laptop(self, force: bool = False, max_items: int = 25000) -> int:
        """
        Indexes laptop folders and files recursively up to max_depth and max_items.
        Thread-safe; can be called synchronously or run in a background daemon thread.
        """
        with self._lock:
            # If already indexing or recently indexed (< 120s), return existing count
            if self._is_indexing:
                return len(self._items)
            if not force and self._has_indexed and (time.time() - self._last_indexed_time < 120):
                return len(self._items)
            self._is_indexing = True

        new_items: list[IndexedItem] = []
        new_projects: list[IndexedItem] = []
        scan_roots = self.get_scan_roots()

        try:
            # First, register scan roots as major folders/projects
            for root in scan_roots:
                if root.name.lower() in EXCLUDED_DIR_NAMES:
                    continue
                try:
                    stat = root.stat()
                    item = IndexedItem(
                        name=root.name,
                        path=str(root),
                        is_dir=True,
                        parent=str(root.parent),
                        modified_time=stat.st_mtime,
                    )
                    new_projects.append(item)
                    new_items.append(item)
                except Exception:
                    pass

            for root in scan_roots:
                if len(new_items) >= max_items:
                    break
                self._scan_directory(root, current_depth=1, max_depth=self.max_depth, items=new_items, max_items=max_items)

        except Exception as exc:
            logger.warning("Laptop indexing encountered warning: %s", exc)
        finally:
            with self._lock:
                self._items = new_items
                self._projects = new_projects
                self._last_indexed_time = time.time()
                self._has_indexed = True
                self._is_indexing = False
                logger.info("Laptop indexing complete: %d items indexed across %d roots.", len(self._items), len(scan_roots))

        return len(new_items)

    def _scan_directory(
        self,
        folder_path: Path,
        current_depth: int,
        max_depth: int,
        items: list[IndexedItem],
        max_items: int,
    ) -> None:
        if current_depth > max_depth or len(items) >= max_items:
            return

        try:
            with os.scandir(folder_path) as it:
                for entry in it:
                    if len(items) >= max_items:
                        break
                    name_lower = entry.name.lower()
                    if name_lower in EXCLUDED_DIR_NAMES or name_lower.startswith("."):
                        continue
                    if "kisan" in name_lower and "saathi" in name_lower:
                        continue

                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        stat = entry.stat(follow_symlinks=False)
                        p = Path(entry.path)
                        item = IndexedItem(
                            name=entry.name,
                            path=str(p),
                            is_dir=is_dir,
                            parent=str(p.parent),
                            ext=p.suffix.lower() if not is_dir else "",
                            size_bytes=stat.st_size if not is_dir else 0,
                            modified_time=stat.st_mtime,
                        )
                        items.append(item)

                        if is_dir:
                            self._scan_directory(p, current_depth + 1, max_depth, items, max_items)
                    except (PermissionError, OSError):
                        continue
        except (PermissionError, OSError):
            return

    def start_background_indexing(self) -> None:
        """Triggers a scan in a background daemon thread."""
        t = threading.Thread(target=self.index_laptop, kwargs={"force": False}, daemon=True, name="laptop-indexer")
        t.start()

    def search(
        self,
        query: str,
        limit: int = 20,
        dirs_only: bool = False,
        files_only: bool = False,
    ) -> list[IndexedItem]:
        """Fuzzy/token search across indexed folders and files."""
        # Auto-index if not yet done
        if not self._has_indexed:
            self.index_laptop(force=False, max_items=10000)

        raw = (query or "").strip().lower()
        if not raw:
            with self._lock:
                return self._projects[:limit]

        # Clean search terms
        tokens = [t for t in re.split(r"[\s_\-\.\/\\]+", raw) if t]
        scored: list[tuple[float, IndexedItem]] = []

        with self._lock:
            candidates = self._items

        for item in candidates:
            if dirs_only and not item.is_dir:
                continue
            if files_only and item.is_dir:
                continue

            name_lower = item.name.lower()
            path_lower = item.path.lower()

            score = 0.0

            # Exact match
            if name_lower == raw:
                score += 100.0
            elif raw in name_lower:
                score += 50.0
                if name_lower.startswith(raw):
                    score += 20.0
            elif all(token in name_lower for token in tokens):
                score += 35.0
            elif any(token in name_lower for token in tokens):
                score += 15.0

            if raw in path_lower:
                score += 10.0

            # Boost directories if looking for folders
            if dirs_only and item.is_dir:
                score += 15.0
            # Boost top-level projects
            if item.is_dir and item.parent.lower() == str(self.home_dir).lower():
                score += 10.0

            if score > 0.0:
                scored.append((score, item))

        scored.sort(key=lambda s: (s[0], s[1].modified_time), reverse=True)
        return [item for _, item in scored[:limit]]

    def find_and_open_path(self, target: str) -> tuple[bool, str, str]:
        """
        Locates target path or fuzzy-matches item name, and opens it using os.startfile on Windows.
        Returns (success, path, message).
        """
        clean = (target or "").strip().strip('"\'')
        if not clean:
            return False, "", "ਕੋਈ ਫ਼ਾਈਲ ਜਾਂ ਫ਼ੋਲਡਰ ਦਾ ਨਾਮ ਨਹੀਂ ਦਿੱਤਾ ਗਿਆ।"

        # 1. Direct path check
        p = Path(clean).resolve()
        if p.exists():
            try:
                os.startfile(str(p))
                return True, str(p), f"ਫ਼ੋਲਡਰ/ਫ਼ਾਈਲ ਸਫ਼ਲਤਾਪੂਰਵਕ ਖੋਲ੍ਹ ਦਿੱਤੀ ਗਈ ਹੈ: {p.name}"
            except Exception as exc:
                return False, str(p), f"ਓਪਨ ਕਰਨ ਵਿੱਚ ਐਰਰ: {exc}"

        # 2. Search index
        results = self.search(clean, limit=5)
        if not results:
            # Re-index and try once more
            self.index_laptop(force=True, max_items=15000)
            results = self.search(clean, limit=5)

        if results:
            best = results[0]
            try:
                os.startfile(best.path)
                item_type = "ਫ਼ੋਲਡਰ" if best.is_dir else "ਫ਼ਾਈਲ"
                return True, best.path, f"ਲੈਪਟਾਪ ਵਿੱਚੋਂ {item_type} '{best.name}' ਖੋਲ੍ਹ ਦਿੱਤੀ ਗਈ ਹੈ ({best.path})।"
            except Exception as exc:
                return False, best.path, f"ਫ਼ਾਈਲ ਓਪਨ ਕਰਨ ਵਿੱਚ ਐਰਰ: {exc}"

        return False, "", f"ਮਾਫ਼ ਕਰਨਾ, ਲੈਪਟਾਪ ਉੱਤੇ '{clean}' ਨਾਮ ਦਾ ਕੋਈ ਫ਼ੋਲਡਰ ਜਾਂ ਫ਼ਾਈਲ ਨਹੀਂ ਮਿਲੀ।"

    def list_folders_and_projects_punjabi(self) -> str:
        """Returns a spoken Gurmukhi Punjabi list of top folders and projects."""
        if not self._has_indexed:
            self.index_laptop(force=False, max_items=10000)

        with self._lock:
            # Prefer directories under home
            projects = [item.name for item in self._projects if item.name.lower() not in EXCLUDED_DIR_NAMES]
            if not projects:
                projects = [item.name for item in self._items if item.is_dir][:10]

        top_names = ", ".join(projects[:8]) if projects else "Desktop, Documents, Downloads, cyber-laptop-agent"
        return (
            f"ਮਨਜੋਤ ਸਿੰਘ ਪਰਮ ਜੀ, ਤੁਹਾਡੇ ਲੈਪਟਾਪ ਉੱਤੇ ਇਹ ਮੁੱਖ ਫ਼ੋਲਡਰ ਅਤੇ ਪ੍ਰੋਜੈਕਟਸ ਮਿਲੇ ਹਨ: {top_names}। "
            "ਤੁਸੀਂ ਕਿਸੇ ਵੀ ਫ਼ੋਲਡਰ ਜਾਂ ਫ਼ਾਈਲ ਨੂੰ ਖੋਲ੍ਹਣ ਲਈ ਕਹਿ ਸਕਦੇ ਹੋ, ਜਿਵੇਂ 'open folder Downloads' ਜਾਂ 'cyber-laptop-agent folder kholo'।"
        )


# Singleton
_LAPTOP_INDEXER: LaptopIndexer | None = None


def get_laptop_indexer() -> LaptopIndexer:
    global _LAPTOP_INDEXER
    if _LAPTOP_INDEXER is None:
        _LAPTOP_INDEXER = LaptopIndexer()
        _LAPTOP_INDEXER.start_background_indexing()
    return _LAPTOP_INDEXER
