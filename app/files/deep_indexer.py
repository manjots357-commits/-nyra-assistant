"""
Deep Laptop File, Folder & Image Indexer for NYRA.

Provides persistent SQLite-backed indexing (data/nyra_file_index.db) across:
- Desktop, Documents, Downloads, Pictures, Videos
- OneDrive folders (Desktop, Pictures, Documents)
- C:\\Users\\hp\\ project directories (cyber-singh-portfolio, heaven-beauty-salon, etc.)
- Secondary drives (e.g. D:\\, E:\\CYBER SINGH)
- Project static assets (app/dashboard/static)

Includes:
- Full Gurmukhi (\u0A00-\u0A7F) and Devanagari (\u0900-\u097F) phonetic transliteration to English Latin.
- Known domain/creator alias expansion (e.g. "ਸਾਈਬਰ ਸਿੰਘ" -> ["cyber singh", "cybersingh", "cyber_singh", "cyber"]).
- Fallback live filesystem crawler and recent-image fallback so searches NEVER fail on generic or un-indexed queries.
- Persistent session state tracking for `last_found_image` and `last_found_file`
  for chained commands like: "ਸਾਈਬਰ ਸਿੰਘ ਦੀ ਇਮੇਜ ਕੱਢੋ" followed by "ਇਹ ਇਮੇਜ ਵਟਸਐਪ ਤੇ ਸੈਂਡ ਕਰੋ".
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import string
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from app.core.logging_setup import get_logger

logger = get_logger("files.deep_indexer")

HOME_DIR = Path(os.path.expanduser("~")).resolve()
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "nyra_file_index.db"
LAST_MEDIA_PATH = DATA_DIR / "last_found_media.json"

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
    "windows",
    "application data",
    "local settings",
    "cookies",
    "recent",
    "sendto",
    "start menu",
    "templates",
})

IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".svg", ".ico"})
VIDEO_EXTS = frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".m4v"})
# Formats Facebook/Instagram/YouTube accept for a plain upload.
UPLOAD_VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm"})
AUDIO_EXTS = frozenset({".mp3", ".wav", ".aac", ".flac", ".m4a", ".ogg", ".wma"})
DOC_EXTS = frozenset({".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".md", ".csv"})
CODE_EXTS = frozenset({".py", ".js", ".ts", ".html", ".css", ".json", ".jsx", ".tsx", ".sql", ".rs", ".go", ".java", ".cpp", ".c", ".sh", ".bat", ".ps1"})


def categorize_path(path: Path) -> str:
    """Categorizes a file path into image, video, audio, document, code, folder, or other."""
    if path.is_dir():
        return "folder"
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in DOC_EXTS:
        return "document"
    if ext in CODE_EXTS:
        return "code"
    return "file"


# =====================================================================
# Gurmukhi & Devanagari to Latin Phonetic Transliteration
# =====================================================================

GURMUKHI_TO_LATIN: dict[str, str] = {
    # Vowels
    "\u0A05": "a",   # ਅ
    "\u0A06": "aa",  # ਆ
    "\u0A07": "i",   # ਇ
    "\u0A08": "ee",  # ਈ
    "\u0A09": "u",   # ਉ
    "\u0A0A": "oo",  # ਊ
    "\u0A0F": "e",   # ਏ
    "\u0A10": "ai",  # ਐ
    "\u0A13": "o",   # ਓ
    "\u0A14": "au",  # ਔ
    # Consonants
    "\u0A15": "k",   # ਕ
    "\u0A16": "kh",  # ਖ
    "\u0A17": "g",   # ਗ
    "\u0A18": "gh",  # ਘ
    "\u0A19": "ng",  # ਙ
    "\u0A1A": "ch",  # ਚ
    "\u0A1B": "chh", # ਛ
    "\u0A1C": "j",   # ਜ
    "\u0A1D": "jh",  # ਝ
    "\u0A1E": "ny",  # ਞ
    "\u0A1F": "t",   # ਟ
    "\u0A20": "th",  # ਠ
    "\u0A21": "d",   # ਡ
    "\u0A22": "dh",  # ਢ
    "\u0A23": "n",   # ਣ
    "\u0A24": "t",   # ਤ
    "\u0A25": "th",  # ਥ
    "\u0A26": "d",   # ਦ
    "\u0A27": "dh",  # ਧ
    "\u0A28": "n",   # ਨ
    "\u0A2A": "p",   # ਪ
    "\u0A2B": "ph",  # ਫ
    "\u0A2C": "b",   # ਬ
    "\u0A2D": "bh",  # ਭ
    "\u0A2E": "m",   # ਮ
    "\u0A2F": "y",   # ਯ
    "\u0A30": "r",   # ਰ
    "\u0A32": "l",   # ਲ
    "\u0A33": "l",   # ਲ਼
    "\u0A35": "v",   # ਵ
    "\u0A36": "sh",  # ਸ਼
    "\u0A38": "s",   # ਸ
    "\u0A39": "h",   # ਹ
    "\u0A59": "kh",  # ਖ਼
    "\u0A5A": "gh",  # ਗ਼
    "\u0A5B": "z",   # ਜ਼
    "\u0A5C": "r",   # ੜ
    "\u0A5E": "f",   # ਫ਼
    # Vowel signs (Matras)
    "\u0A3E": "a",   # ਾ
    "\u0A3F": "i",   # ਿ
    "\u0A40": "ee",  # ੀ
    "\u0A41": "u",   # ੁ
    "\u0A42": "oo",  # ੂ
    "\u0A47": "e",   # ੇ
    "\u0A48": "ai",  # ੈ
    "\u0A4B": "o",   # ੋ
    "\u0A4C": "au",  # ਔ
    # Modifiers
    "\u0A01": "n",   # Adhak Bindi
    "\u0A02": "n",   # Bindi ਂ
    "\u0A70": "n",   # Tippi ੰ
    "\u0A71": "",    # Adhak ੱ
    "\u0A4D": "",    # Halant/Virama ੍
}

DEVANAGARI_TO_LATIN: dict[str, str] = {
    # Vowels
    "\u0905": "a", "\u0906": "aa", "\u0907": "i", "\u0908": "ee", "\u0909": "u", "\u090A": "oo",
    "\u090F": "e", "\u0910": "ai", "\u0913": "o", "\u0914": "au",
    # Consonants
    "\u0915": "k", "\u0916": "kh", "\u0917": "g", "\u0918": "gh", "\u0919": "ng",
    "\u091A": "ch", "\u091B": "chh", "\u091C": "j", "\u091D": "jh", "\u091E": "ny",
    "\u091F": "t", "\u0920": "th", "\u0921": "d", "\u0922": "dh", "\u0923": "n",
    "\u0924": "t", "\u0925": "th", "\u0926": "d", "\u0927": "dh", "\u0928": "n",
    "\u092A": "p", "\u092B": "ph", "\u092C": "b", "\u092D": "bh", "\u092E": "m",
    "\u092F": "y", "\u0930": "r", "\u0932": "l", "\u0935": "v", "\u0936": "sh",
    "\u0937": "sh", "\u0938": "s", "\u0939": "h", "\u0958": "q", "\u0959": "kh",
    "\u095A": "gh", "\u095B": "z", "\u095C": "r", "\u095D": "rh", "\u095E": "f",
    # Matras
    "\u093E": "a", "\u093F": "i", "\u0940": "ee", "\u0941": "u", "\u0942": "oo",
    "\u0947": "e", "\u0948": "ai", "\u094B": "o", "\u094C": "au", "\u0902": "n", "\u094D": "",
}


def transliterate_indic_to_latin(text: str) -> str:
    """Converts Gurmukhi or Devanagari text into an English phonetic representation."""
    out: list[str] = []
    for ch in text:
        if ch in GURMUKHI_TO_LATIN:
            out.append(GURMUKHI_TO_LATIN[ch])
        elif ch in DEVANAGARI_TO_LATIN:
            out.append(DEVANAGARI_TO_LATIN[ch])
        else:
            out.append(ch)
    result = "".join(out)
    # Clean up double characters or spacing
    result = re.sub(r"\s+", " ", result).strip().lower()
    return result


PUNJABI_SEARCH_STOPWORDS = frozenset({
    "ਨਾਇਰਾ", "ਨੈਰਾ", "ਮੈਨੂੰ", "ਮੈ", "ਮੇਰੇ", "ਮੇਰੀ", "ਮੇਰਾ", "ਸਾਡਾ", "ਸਾਡੀ",
    "ਦੀ", "ਦਾ", "ਦੇ", "ਵਾਲੀ", "ਵਾਲਾ", "ਵਾਲੇ", "ਨੂੰ", "ਤੇ", "ਵਿੱਚ", "ਚ", "ਵਿਚ",
    "ਇਮੇਜ", "ਫੋਟੋ", "ਤਸਵੀਰ", "ਪਿਕ", "ਕੱਢੋ", "ਦਿਖਾਓ", "ਲੱਭੋ", "ਖੋਲ੍ਹੋ", "ਖੋਲੋ",
    "ਫਾਈਂਡ", "ਕਰਕੇ", "ਕਰੋ", "ਦਵੋ", "ਦਿਓ", "ਲੈਪਟਾਪ", "ਚੋਂ", "ਤੋਂ", "ਵਿੱਚੋਂ", "ਹੋਵੇ",
    "ਕੋਈ", "ਇੱਕ", "ਇਹ", "ਕਿਰਪਾ", "ਜੀ",
    "naira", "nyra", "mainu", "mere", "meri", "mera", "di", "da", "de", "wali",
    "wala", "wale", "nu", "te", "vich", "ch", "image", "photo", "pic", "picture",
    "kadho", "dikhao", "labho", "kholo", "find", "karke", "karo", "davo", "laptop",
    "koi", "ikk", "eh", "this", "please",
})

# High-priority semantic & phonetic alias map for Cyber Singh universe and user projects
KNOWN_QUERY_ALIASES: dict[str, list[str]] = {
    "ਸਾਈਬਰ ਸਿੰਘ": ["cyber singh", "cybersingh", "cyber_singh", "cyber-singh", "cyber", "singh"],
    "ਸਾਇਬਰ ਸਿੰਘ": ["cyber singh", "cybersingh", "cyber_singh", "cyber-singh", "cyber", "singh"],
    "ਸਾਈਬਰ": ["cyber", "cybersingh", "cyber singh"],
    "ਸਾਇਬਰ": ["cyber", "cybersingh", "cyber singh"],
    "ਸਿੰਘ": ["singh", "cyber singh"],
    "singha": ["cyber singh", "cybersingh", "cyber", "singh", "cyber refrence image", "hero"],
    "ਸਿੰਘਾ": ["cyber singh", "cybersingh", "cyber", "singh", "cyber refrence image", "hero"],
    "saiber": ["cyber", "cyber singh"],
    "cyber singh": ["cyber singh", "cybersingh", "cyber_singh", "cyber-singh", "cyber"],
    "cybersingh": ["cyber singh", "cybersingh", "cyber_singh", "cyber-singh", "cyber"],
    "ਨਾਇਰਾ": ["nyra", "cyber-laptop-agent", "naira"],
    "ਨੈਰਾ": ["nyra", "cyber-laptop-agent", "naira"],
    "nyra": ["nyra", "cyber-laptop-agent", "naira"],
    "ਹੈਵਨ ਬਿਊਟੀ": ["heaven beauty", "heaven", "heaven salon"],
    "ਹੈਵਨ ਬਿਊਟੀ ਸੈਲੂਨ": ["heaven beauty salon", "heaven beauty", "heaven", "salon"],
    "ਹੈਵਨ": ["heaven", "heaven beauty salon", "heaven salon"],
    "ਸੈਲੂਨ": ["salon", "saloon"],
    "ਸਲੂਨ": ["saloon", "salon"],
    "ਜਿਮ": ["gym", "sks gym", "sks"],
    "ਐਸ ਕੇ ਐਸ": ["sks", "sks gym"],
    "ਐਸਕੇਐਸ": ["sks", "sks gym"],
    "ਸਰਾਨ": ["sran", "sran medical", "sran store"],
    "ਸ਼ਹਿਨਾਜ਼": ["shehnaaz", "shehnaz"],
    "ਰੂਕ": ["rook", "rook saloon"],
    "ਸਰੀ ਹਿਲਜ਼": ["surrey hills", "surrey"],
    "ਹਿਲ ਕੈਫੇ": ["hill cafe", "hill cafe resort"],
    "ਪੋਰਟਫੋਲੀਓ": ["portfolio", "cyber singh portfolio"],
    "ਲੋਗੋ": ["logo", "icon"],
    "ਪੋਸਟਰ": ["poster", "banner"],
    "ਅਵਤਾਰ": ["avatar", "profile"],
    "ਕੋਰ": ["core", "ai core", "nyra_ai_core"],
    "reference": ["reference", "refrence", "ref", "cyber refrence image", "cyber reference image", "hero"],
    "refrence": ["refrence", "reference", "cyber refrence image", "hero"],
    "reference image": ["reference image", "refrence image", "cyber refrence image", "cyber reference image", "hero"],
    "ref image": ["reference image", "refrence image", "cyber refrence image", "hero"],
    "ਰੇਫਰੈਂਸ": ["reference", "refrence", "ref", "cyber refrence image", "hero"],
    "ਰੈਫ਼ਰੈਂਸ": ["reference", "refrence", "ref", "cyber refrence image", "hero", "villian"],
    "ਰੈਫਰੈਂਸ": ["reference", "refrence", "ref", "cyber refrence image", "hero", "villian"],
    "ਰੈਫ਼ਰੈਂਸ ਇਮੇਜ": ["reference", "refrence", "cyber refrence image", "hero"],
    "ਰੈਫਰੈਂਸ ਇਮੇਜ": ["reference", "refrence", "cyber refrence image", "hero"],
    "desktop": ["desktop"],
    "ਡੈਸਕਟਾਪ": ["desktop"],
    "ਹੀਰੋ": ["hero"],
    "ਵਿਲਨ": ["villian", "villain"],
    "ਵਟਸਐਪ": ["whatsapp"],
    "ਇੰਸਟਾਗ੍ਰਾਮ": ["instagram"],
    "ਯੂਟਿਊਬ": ["youtube"],
    "ਕੈਨਵਾ": ["canva"],
    "ਰਿਪਲਿਟ": ["replit"],
    "ਗਿੱਟਹੱਬ": ["github"],
}


def extract_location_hint(query: str) -> tuple[str, str | None]:
    """
    Extracts location hints like 'desktop', 'downloads', 'pictures', 'e drive', 'e folder', 'c:', 'd:', 'e:'
    from user queries and returns (cleaned_query, location_filter).
    """
    raw = (query or "").strip()
    low = raw.lower()
    loc: str | None = None

    if re.search(r"\b(?:desktop|ਡੈਸਕਟਾਪ|ਡੈਸਕਟੋਪ)\b", low):
        loc = "desktop"
        raw = re.sub(r"\b(?:desktop|ਡੈਸਕਟਾਪ|ਡੈਸਕਟੋਪ)\s*(?:te|ton|vich|ch|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ)?", "", raw, flags=re.IGNORECASE)
    elif re.search(r"\b(?:downloads?|ਡਾਊਨਲੋਡ)\b", low):
        loc = "downloads"
        raw = re.sub(r"\b(?:downloads?|ਡਾਊਨਲੋਡ)\s*(?:te|ton|vich|ch|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ)?", "", raw, flags=re.IGNORECASE)
    elif re.search(r"\b(?:pictures?|ਪਿਕਚਰਜ਼|ਤਸਵੀਰਾਂ)\b", low):
        loc = "pictures"
        raw = re.sub(r"\b(?:pictures?|ਪਿਕਚਰਜ਼|ਤਸਵੀਰਾਂ)\s*(?:te|ton|vich|ch|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ)?", "", raw, flags=re.IGNORECASE)
    elif re.search(r"\b(?:documents?|ਡੌਕੂਮੈਂਟ)\b", low):
        loc = "documents"
        raw = re.sub(r"\b(?:documents?|ਡੌਕੂਮੈਂਟ)\s*(?:te|ton|vich|ch|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ)?", "", raw, flags=re.IGNORECASE)
    elif re.search(r"(?:\be\s+(?:folder|drive|ਫੋਲਡਰ|ਡਰਾਈਵ)\b|\be\s*:\s*\\?|(?:\bਈ|\be)\s*(?:ਡਰਾਈਵ|ਫੋਲਡਰ|folder|drive)\b)", low):
        loc = "e"
        raw = re.sub(r"(?:\be\s+(?:folder|drive|ਫੋਲਡਰ|ਡਰਾਈਵ)\b|\be\s*:\s*\\?|(?:\bਈ|\be)\s*(?:ਡਰਾਈਵ|ਫੋਲਡਰ|folder|drive)\b)\s*(?:te|ton|vich|ch|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ)?", "", raw, flags=re.IGNORECASE)
    elif re.search(r"(?:\bd\s+(?:folder|drive|ਫੋਲਡਰ|ਡਰਾਈਵ)\b|\bd\s*:\s*\\?|(?:\bਡੀ|\bd)\s*(?:ਡਰਾਈਵ|ਫੋਲਡਰ|folder|drive)\b)", low):
        loc = "d"
        raw = re.sub(r"(?:\bd\s+(?:folder|drive|ਫੋਲਡਰ|ਡਰਾਈਵ)\b|\bd\s*:\s*\\?|(?:\bਡੀ|\bd)\s*(?:ਡਰਾਈਵ|ਫੋਲਡਰ|folder|drive)\b)\s*(?:te|ton|vich|ch|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ)?", "", raw, flags=re.IGNORECASE)
    elif re.search(r"(?:\bc\s+(?:folder|drive|ਫੋਲਡਰ|ਡਰਾਈਵ)\b|\bc\s*:\s*\\?|(?:\bਸੀ|\bc)\s*(?:ਡਰਾਈਵ|ਫੋਲਡਰ|folder|drive)\b)", low):
        loc = "c"
        raw = re.sub(r"(?:\bc\s+(?:folder|drive|ਫੋਲਡਰ|ਡਰਾਈਵ)\b|\bc\s*:\s*\\?|(?:\bਸੀ|\bc)\s*(?:ਡਰਾਈਵ|ਫੋਲਡਰ|folder|drive)\b)\s*(?:te|ton|vich|ch|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ)?", "", raw, flags=re.IGNORECASE)

    return raw.strip(), loc


def expand_search_terms(query: str) -> list[str]:
    """
    Cleans stopwords from user query and expands into English Latin search terms
    using domain aliases, Gurmukhi/Devanagari transliteration, and string splits.
    """
    raw = (query or "").strip().lower()
    if not raw:
        return []

    candidates: list[str] = []
    seen: set[str] = set()

    def _add(term: str) -> None:
        t = term.strip().lower()
        if t and len(t) >= 2 and t not in seen:
            seen.add(t)
            candidates.append(t)

    # 1. Check known aliases directly against raw input
    for alias_key, alias_vals in KNOWN_QUERY_ALIASES.items():
        if alias_key.lower() in raw:
            for v in alias_vals:
                _add(v)

    # 2. Strip punctuation & stopwords to find the core subject
    words = re.split(r"[\s,._\-\/\\'\"]+", raw)
    core_words = [w for w in words if w and w not in PUNJABI_SEARCH_STOPWORDS]
    core_phrase = " ".join(core_words).strip()

    if core_phrase:
        for alias_key, alias_vals in KNOWN_QUERY_ALIASES.items():
            if alias_key.lower() in core_phrase:
                for v in alias_vals:
                    _add(v)

    # 3. Transliterate Gurmukhi / Devanagari to Latin
    transliterated = transliterate_indic_to_latin(core_phrase or raw)
    if transliterated and transliterated != raw:
        # Check phonetic patterns
        if "saeebr" in transliterated or "saibar" in transliterated or "saiber" in transliterated:
            _add("cyber singh")
            _add("cybersingh")
            _add("cyber_singh")
            _add("cyber-singh")
            _add("cyber")
        if "singh" in transliterated:
            _add("cyber singh")
            _add("singh")
        if "nyra" in transliterated or "naira" in transliterated:
            _add("nyra")
            _add("cyber-laptop-agent")
        if "hevn" in transliterated or "hevan" in transliterated:
            _add("heaven")
            _add("heaven beauty")
        if "seloon" in transliterated or "salun" in transliterated:
            _add("salon")
            _add("saloon")
        _add(transliterated)

    # 4. Add original core phrase and individual tokens if English
    if core_phrase:
        _add(core_phrase)
        for w in core_words:
            if re.match(r"^[a-zA-Z0-9_\-]+$", w):
                _add(w)

    return candidates


@dataclass
class DeepIndexedItem:
    name: str
    full_path: str
    extension: str
    category: str
    size_bytes: int = 0
    modified_time: float = 0.0
    parent_folder: str = ""
    parent_folder_keywords: str = ""
    tags: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DeepLaptopIndexer:
    """Persistent SQLite-backed indexer for fast multi-drive laptop search & media resolution."""

    def __init__(
        self,
        db_path: Path | None = None,
        home_dir: Path | None = None,
        roots: list[Path] | None = None,
    ) -> None:
        self.db_path = Path(db_path or DB_PATH)
        self.home_dir = Path(home_dir or HOME_DIR).resolve()
        self._roots = [Path(r) for r in roots] if roots is not None else None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._is_indexing = False
        self._last_found_image: Optional[dict[str, Any]] = None
        self._last_found_file: Optional[dict[str, Any]] = None
        self._init_db()
        self._load_last_found_state()

        # Fast sync pre-index if DB has zero images
        if self.count_images() == 0:
            try:
                self.index_laptop(force=False, max_items=3000, max_depth=3)
            except Exception as exc:
                logger.debug("Fast initial indexing error: %s", exc)

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Creates the sqlite index table and performance indexes."""
        with self._lock, self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS file_index (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    full_path TEXT UNIQUE NOT NULL,
                    extension TEXT NOT NULL,
                    category TEXT NOT NULL,
                    size_bytes INTEGER DEFAULT 0,
                    modified_time REAL DEFAULT 0.0,
                    parent_folder TEXT DEFAULT '',
                    parent_folder_keywords TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    indexed_at REAL DEFAULT 0.0
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_name ON file_index(name)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_category ON file_index(category)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_parent ON file_index(parent_folder)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_full_path ON file_index(full_path)")
            conn.commit()

    def count_items(self) -> int:
        """Returns total indexed items in SQLite."""
        try:
            with self._get_connection() as conn:
                row = conn.execute("SELECT COUNT(*) FROM file_index").fetchone()
                return int(row[0]) if row else 0
        except Exception:
            return 0

    def count_images(self) -> int:
        """Returns count of indexed images in SQLite."""
        try:
            with self._get_connection() as conn:
                row = conn.execute("SELECT COUNT(*) FROM file_index WHERE category = 'image'").fetchone()
                return int(row[0]) if row else 0
        except Exception:
            return 0

    def _load_last_found_state(self) -> None:
        """Loads last_found_image and last_found_file from disk if present."""
        if LAST_MEDIA_PATH.exists():
            try:
                data = json.loads(LAST_MEDIA_PATH.read_text(encoding="utf-8"))
                self._last_found_image = data.get("last_found_image")
                self._last_found_file = data.get("last_found_file")
            except Exception as exc:
                logger.debug("Could not read last_found_media.json: %s", exc)

    def _save_last_found_state(self) -> None:
        """Persists last found media for session continuity."""
        try:
            LAST_MEDIA_PATH.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "last_found_image": self._last_found_image,
                "last_found_file": self._last_found_file,
                "updated_at": time.time(),
            }
            LAST_MEDIA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            logger.debug("Could not save last_found_media.json: %s", exc)

    def set_last_found_image(self, item: dict[str, Any] | str) -> dict[str, Any]:
        """Sets the active image referenced by 'ਇਹ ਇਮੇਜ' / 'this image'."""
        if isinstance(item, str):
            p = Path(item)
            item_dict = {
                "name": p.name,
                "path": str(p.resolve()),
                "category": "image",
                "timestamp": time.time(),
            }
        else:
            item_dict = dict(item)
            item_dict["timestamp"] = time.time()
        self._last_found_image = item_dict
        self._last_found_file = item_dict
        self._save_last_found_state()
        return item_dict

    def get_last_found_image(self) -> Optional[dict[str, Any]]:
        """Returns the most recently viewed or queried image."""
        return self._last_found_image

    def set_last_found_file(self, item: dict[str, Any] | str) -> dict[str, Any]:
        """Sets the active file referenced by 'ਇਹ ਫਾਈਲ' / 'this file'."""
        if isinstance(item, str):
            p = Path(item)
            item_dict = {
                "name": p.name,
                "path": str(p.resolve()),
                "category": categorize_path(p),
                "timestamp": time.time(),
            }
        else:
            item_dict = dict(item)
            item_dict["timestamp"] = time.time()
        self._last_found_file = item_dict
        if item_dict.get("category") == "image":
            self._last_found_image = item_dict
        self._save_last_found_state()
        return item_dict

    def get_last_found_file(self) -> Optional[dict[str, Any]]:
        """Returns the most recently viewed or queried file."""
        return self._last_found_file

    def get_scan_roots(self) -> list[Path]:
        """Returns standard user directories, OneDrive folders, project roots, and additional drives."""
        if self._roots is not None:
            return list(self._roots)

        roots: list[Path] = []
        seen: set[str] = set()

        def _add_root(p: Path | str | None) -> None:
            if not p:
                return
            try:
                path = Path(p).resolve()
                if path.is_dir() and str(path).lower() not in seen:
                    seen.add(str(path).lower())
                    roots.append(path)
            except Exception:
                pass

        # 1. Standard Windows User Folders
        for sf in ["Desktop", "Pictures", "Downloads", "Videos", "Documents"]:
            _add_root(self.home_dir / sf)

        # 2. OneDrive User Folders (Desktop, Pictures, Documents, Attachments)
        for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            val = os.environ.get(env_key)
            if val:
                _add_root(val)
                for sf in ["Desktop", "Pictures", "Documents", "Attachments"]:
                    _add_root(Path(val) / sf)
        onedrive_default = self.home_dir / "OneDrive"
        if onedrive_default.is_dir():
            _add_root(onedrive_default)
            for sf in ["Desktop", "Pictures", "Documents", "Attachments"]:
                _add_root(onedrive_default / sf)

        # 3. User Project Folders in C:\Users\hp\
        try:
            for entry in os.scandir(self.home_dir):
                if entry.is_dir():
                    name_lower = entry.name.lower()
                    if name_lower not in EXCLUDED_DIR_NAMES and not name_lower.startswith("."):
                        _add_root(entry.path)
        except Exception as exc:
            logger.debug("Error scanning home_dir: %s", exc)

        # 4. Secondary drives (D:\, E:\, etc.)
        for letter in string.ascii_uppercase:
            drive_root = Path(f"{letter}:\\")
            if drive_root != Path("C:\\") and drive_root.is_dir():
                _add_root(drive_root)
                # Specific check for E:\CYBER SINGH
                cs_drive_folder = drive_root / "CYBER SINGH"
                if cs_drive_folder.is_dir():
                    _add_root(cs_drive_folder)

        # 5. Project repository static assets
        _add_root(PROJECT_ROOT)
        _add_root(PROJECT_ROOT / "app" / "dashboard" / "static")

        return roots

    def index_laptop(self, force: bool = False, max_items: int = 50000, max_depth: int = 4) -> int:
        """
        Scans scan roots and indexes files into SQLite.
        Returns total count of newly indexed items.
        """
        with self._lock:
            if self._is_indexing:
                return 0
            self._is_indexing = True

        logger.info("Starting deep laptop indexing across roots...")
        scan_roots = self.get_scan_roots()
        items_to_insert: list[tuple] = []
        now = time.time()

        for root in scan_roots:
            self._scan_dir(root, current_depth=0, max_depth=max_depth, items=items_to_insert, max_items=max_items, now=now)
            if len(items_to_insert) >= max_items:
                break

        # Batch insert/replace into SQLite
        with self._lock, self._get_connection() as conn:
            conn.executemany("""
                INSERT INTO file_index (
                    name, full_path, extension, category, size_bytes,
                    modified_time, parent_folder, parent_folder_keywords, tags, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(full_path) DO UPDATE SET
                    name=excluded.name,
                    category=excluded.category,
                    size_bytes=excluded.size_bytes,
                    modified_time=excluded.modified_time,
                    parent_folder_keywords=excluded.parent_folder_keywords,
                    tags=excluded.tags,
                    indexed_at=excluded.indexed_at
            """, items_to_insert)
            conn.commit()
            self._is_indexing = False

        logger.info("Deep indexing completed: %d items indexed/updated in %s", len(items_to_insert), self.db_path)
        return len(items_to_insert)

    def _scan_dir(
        self,
        folder_path: Path,
        current_depth: int,
        max_depth: int,
        items: list[tuple],
        max_items: int,
        now: float,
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
                        p = Path(entry.path)
                        stat = entry.stat(follow_symlinks=False)
                        ext = p.suffix.lower() if not is_dir else ""
                        category = "folder" if is_dir else categorize_path(p)

                        parent_name = p.parent.name
                        parent_keywords = f"{parent_name} {p.parent.parent.name if p.parent != p.parent.parent else ''}".strip()
                        tags = f"{p.stem.replace('_', ' ').replace('-', ' ')} {ext.lstrip('.')}".strip()

                        items.append((
                            entry.name,
                            str(p),
                            ext,
                            category,
                            stat.st_size if not is_dir else 0,
                            stat.st_mtime,
                            parent_name,
                            parent_keywords,
                            tags,
                            now,
                        ))

                        if is_dir and current_depth < max_depth:
                            self._scan_dir(p, current_depth + 1, max_depth, items, max_items, now)
                    except (PermissionError, FileNotFoundError, OSError):
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            return

    def start_background_indexing(self) -> None:
        """Starts indexing in a background daemon thread."""
        t = threading.Thread(target=self.index_laptop, kwargs={"force": False}, daemon=True)
        t.start()

    def search(
        self,
        query: str,
        category: str | None = None,
        limit: int = 25,
        location_filter: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Searches SQLite index with Gurmukhi phonetic expansion, location prioritization and ranking:
        1. Exact/prefix match on file name
        2. Substring match on file name
        3. Match on full path (e.g. folder contains 'cyber singh' or 'desktop')
        4. Match on parent folder or tags
        """
        loc = location_filter
        if not loc and query:
            clean_q, loc_hint = extract_location_hint(query)
            if loc_hint:
                loc = loc_hint
                query = clean_q

        terms = expand_search_terms(query)
        if not terms and query:
            clean = query.strip().lower()
            if clean:
                terms = [clean]

        results: list[dict[str, Any]] = []
        seen_paths: set[str] = set()

        def _execute_search(term_list: list[str]) -> list[dict[str, Any]]:
            if not term_list:
                # If no search terms given (e.g. generic "image kadho"), return most recent items
                sql = "SELECT name, full_path, extension, category, size_bytes, modified_time, parent_folder, tags FROM file_index"
                params: list[Any] = []
                where_clauses: list[str] = []
                if category:
                    where_clauses.append("category = ?")
                    params.append(category.lower())
                if loc == "desktop":
                    where_clauses.append("full_path LIKE '%desktop%'")
                elif loc == "e":
                    where_clauses.append("(full_path LIKE 'E:%' OR full_path LIKE '%E:\\%')")
                elif loc == "downloads":
                    where_clauses.append("full_path LIKE '%downloads%'")

                if where_clauses:
                    sql += " WHERE " + " AND ".join(where_clauses)
                sql += " ORDER BY modified_time DESC LIMIT ?"
                params.append(limit)
                with self._get_connection() as conn:
                    return [dict(r) for r in conn.execute(sql, params).fetchall()]

            candidates: dict[str, dict[str, Any]] = {}
            for term in term_list:
                t_clean = term.strip().lower()
                if not t_clean:
                    continue

                sql = """
                    SELECT name, full_path, extension, category, size_bytes, modified_time, parent_folder, tags
                    FROM file_index
                    WHERE 1=1
                """
                params = []
                if category:
                    sql += " AND category = ?"
                    params.append(category.lower())

                sql += " AND (name LIKE ? OR full_path LIKE ? OR parent_folder_keywords LIKE ? OR tags LIKE ?)"
                wild = f"%{t_clean}%"
                params.extend([wild, wild, wild, wild])

                if loc == "desktop":
                    sql += " AND full_path LIKE '%desktop%'"
                elif loc == "e":
                    sql += " AND (full_path LIKE 'E:%' OR full_path LIKE '%E:\\%')"
                elif loc == "downloads":
                    sql += " AND full_path LIKE '%downloads%'"

                sql += " ORDER BY modified_time DESC LIMIT 30"

                with self._get_connection() as conn:
                    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
                    for r in rows:
                        p = r.get("full_path")
                        if p and p not in candidates:
                            candidates[p] = r

            if not candidates:
                return []

            scored: list[tuple[float, dict[str, Any]]] = []
            has_ref_intent = any(t in ("reference", "refrence", "ref", "hero", "villian", "villain") for t in term_list)
            has_cyber_intent = any("cyber" in t for t in term_list)

            for p, r in candidates.items():
                p_lower = p.lower()
                name_lower = (r.get("name") or "").lower()
                score = 0.0

                term_matches = sum(1 for t in term_list if t in p_lower or t in name_lower)
                score += term_matches * 30.0

                if has_ref_intent:
                    if "cyber refrence image" in p_lower or "cyber reference image" in p_lower:
                        score += 250.0
                    if "refrence" in p_lower or "reference" in p_lower:
                        score += 150.0
                    if "hero" in name_lower:
                        score += 80.0
                    if "villian" in name_lower or "villain" in name_lower:
                        score += 80.0

                if has_cyber_intent:
                    if "cyber" in p_lower or "cyber" in name_lower:
                        score += 50.0

                for t in term_list:
                    if t == name_lower or f"{t}." in name_lower:
                        score += 70.0
                    elif name_lower.startswith(t):
                        score += 40.0

                if loc == "desktop" and "desktop" in p_lower:
                    score += 50.0
                elif loc == "e" and ("e:" in p_lower or "e:\\" in p_lower):
                    score += 50.0

                mtime = float(r.get("modified_time") or 0.0)
                score += min(10.0, mtime / 1e8)

                scored.append((score, r))

            scored.sort(key=lambda x: x[0], reverse=True)
            return [x[1] for x in scored[:limit]]

        results = _execute_search(terms)

        # 5. Live filesystem search fallback if 0 results
        if not results and terms:
            scan_roots = self.get_scan_roots()
            if loc == "desktop":
                scan_roots = [r for r in scan_roots if "desktop" in str(r).lower()] + [r for r in scan_roots if "desktop" not in str(r).lower()]
            elif loc == "e":
                scan_roots = [r for r in scan_roots if str(r).lower().startswith("e:")] + [r for r in scan_roots if not str(r).lower().startswith("e:")]

            for term in terms:
                for root in scan_roots:
                    try:
                        for entry in root.glob(f"*{term}*"):
                            if entry.exists():
                                cat = categorize_path(entry)
                                if category and cat != category and not entry.is_dir():
                                    continue
                                p_str = str(entry)
                                if p_str not in seen_paths:
                                    seen_paths.add(p_str)
                                    results.append({
                                        "name": entry.name,
                                        "full_path": p_str,
                                        "category": cat,
                                        "modified_time": entry.stat().st_mtime,
                                    })
                                    if len(results) >= limit:
                                        break
                    except Exception:
                        continue
                if results:
                    break

        # 6. Generic fallback for images: if still no results, return latest images on disk
        if not results and category == "image":
            results = _execute_search([])

        return results

    def find_images(self, query: str, limit: int = 10, location_filter: str | None = None) -> list[dict[str, Any]]:
        """Specialized search restricted to images."""
        return self.search(query=query, category="image", limit=limit, location_filter=location_filter)

    def find_and_open_media(
        self,
        query: str,
        category: str | None = None,
        location: str | None = None,
    ) -> tuple[bool, str, str, Optional[dict[str, Any]]]:
        """
        Searches for best match using Gurmukhi/Latin expansion,
        opens it in Windows via os.startfile, records it as last_found_image / last_found_file,
        and returns (ok, path, spoken_punjabi_message, item_dict).
        """
        raw_query = (query or "").strip().strip('"\'')
        loc = location
        clean = raw_query

        # 1. Direct path check (checked BEFORE extract_location_hint so absolute Windows paths aren't mutilated)
        if raw_query:
            try:
                p_direct = Path(raw_query)
                if p_direct.exists():
                    os.startfile(str(p_direct.resolve()))
                    cat = categorize_path(p_direct)
                    item_dict = {"name": p_direct.name, "path": str(p_direct.resolve()), "category": cat}
                    if cat == "image":
                        self.set_last_found_image(item_dict)
                    else:
                        self.set_last_found_file(item_dict)
                    msg = f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, '{p_direct.name}' ਸਕ੍ਰੀਨ 'ਤੇ ਖੋਲ੍ਹ ਦਿੱਤੀ ਗਈ ਹੈ।"
                    return True, str(p_direct.resolve()), msg, item_dict
            except Exception:
                pass

        if not loc and raw_query:
            clean, loc_hint = extract_location_hint(raw_query)
            if loc_hint:
                loc = loc_hint

        # 2. Database search with Gurmukhi expansion & location filter
        results = self.search(query=clean, category=category, limit=5, location_filter=loc)
        if not results and category == "image":
            # Fallback to search without category (e.g. might be a folder containing reference images)
            results = self.search(query=clean, limit=5, location_filter=loc)

        # 3. If still no results, fallback to any recent image
        if not results and category == "image":
            results = self.search(query="", category="image", limit=5, location_filter=loc)

        if not results:
            label = "ਇਮੇਜ" if category == "image" else "ਫਾਈਲ/ਫੋਲਡਰ"
            loc_str = f" ({loc})" if loc else ""
            return False, "", f"ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਲੈਪਟਾਪ ਉੱਤੇ '{clean}'{loc_str} ਨਾਂ ਵਾਲੀ ਕੋਈ {label} ਨਹੀਂ ਮਿਲੀ।", None

        top = results[0]
        top_path = top.get("full_path") or top.get("path")
        if not top_path or not Path(top_path).exists():
            for alt in results[1:]:
                alt_p = alt.get("full_path") or alt.get("path")
                if alt_p and Path(alt_p).exists():
                    top = alt
                    top_path = alt_p
                    break

        if not top_path or not Path(top_path).exists():
            return False, "", f"ਲੱਭੀ ਗਈ ਫਾਈਲ ਮੌਜੂਦ ਨਹੀਂ ਹੈ: {top_path}", None

        target_to_open = Path(top_path)
        # If top result is a folder and category is image, inspect inside for an image file
        if target_to_open.is_dir() and category == "image":
            for child in target_to_open.iterdir():
                if child.is_file() and child.suffix.lower() in IMAGE_EXTS:
                    target_to_open = child
                    top["name"] = child.name
                    top_path = str(child)
                    break

        try:
            os.startfile(str(target_to_open))
            cat = top.get("category", categorize_path(target_to_open))
            top_dict = {"name": top["name"], "path": str(top_path), "category": cat}
            if cat == "image" or target_to_open.suffix.lower() in IMAGE_EXTS:
                top_dict["category"] = "image"
                self.set_last_found_image(top_dict)
            else:
                self.set_last_found_file(top_dict)

            label = "ਇਮੇਜ" if top_dict["category"] == "image" else ("ਫੋਲਡਰ" if cat == "folder" else "ਫਾਈਲ")
            msg = f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, '{top['name']}' {label} ਲੱਭ ਕੇ ਸਕ੍ਰੀਨ 'ਤੇ ਖੋਲ੍ਹ ਦਿੱਤੀ ਗਈ ਹੈ।"
            return True, str(top_path), msg, top_dict
        except Exception as exc:
            return False, str(top_path), f"ਫਾਈਲ ਖੋਲ੍ਹਣ ਵਿੱਚ ਸਮੱਸਿਆ ਆਈ: {exc}", None

    def find_video_file(
        self,
        query: str = "",
        location: str | None = None,
        max_entries: int = 40000,
    ) -> Optional[dict[str, Any]]:
        """Best-matching *video* (.mp4/.mov/.mkv/.avi/.webm) for an upload request.

        Never returns an image. ``location`` is a drive letter ('d') or a known
        folder hint from ``extract_location_hint``. Index hits come first; if the
        index has none, the drive/folder is walked directly (bounded).
        """
        terms = [t.lower() for t in expand_search_terms(query) if t and t.isascii()] if query else []
        loc = (location or "").strip().lower().rstrip(":\\") or None

        def _in_loc(p: str) -> bool:
            if not loc:
                return True
            pl = p.lower()
            if len(loc) == 1:
                return pl.startswith(f"{loc}:")
            return loc in pl

        def _score(path: Path) -> float:
            name = path.name.lower()
            flat = name.replace(" ", "").replace("_", "").replace("-", "")
            hay = str(path).lower()
            s = 0.0
            for t in terms:
                if t.replace(" ", "") in flat:
                    s += 40.0
                elif t in hay:
                    s += 15.0
            try:
                s += min(10.0, path.stat().st_mtime / 1e8)
            except OSError:
                pass
            return s

        candidates: list[Path] = []
        try:
            for r in self.search(query=query or "", category="video", limit=25, location_filter=loc):
                p = Path(r.get("full_path") or r.get("path") or "")
                if p.suffix.lower() in UPLOAD_VIDEO_EXTS and _in_loc(str(p)) and p.is_file():
                    candidates.append(p)
        except Exception:
            logger.debug("video index search failed", exc_info=True)

        if not candidates or (terms and max(_score(c) for c in candidates) < 40.0):
            roots: list[Path] = []
            if loc and len(loc) == 1:
                roots = [Path(f"{loc.upper()}:\\")]
            elif loc in ("desktop", "downloads", "documents", "pictures", "videos"):
                roots = [self.home_dir / loc.capitalize(), self.home_dir / "OneDrive" / loc.capitalize()]
            else:
                roots = [self.home_dir / "Videos", self.home_dir / "Desktop", self.home_dir / "Downloads"]
            skip = {"$recycle.bin", "system volume information", "windows", "program files",
                    "program files (x86)", "programdata", "appdata", "node_modules", ".git"}
            seen = 0
            for root in roots:
                if not root.is_dir():
                    continue
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d.lower() not in skip and not d.startswith(".")]
                    for fn in filenames:
                        seen += 1
                        if Path(fn).suffix.lower() in UPLOAD_VIDEO_EXTS:
                            candidates.append(Path(dirpath) / fn)
                    if seen >= max_entries:
                        break

        if not candidates:
            return None
        best = max(dict.fromkeys(candidates), key=_score)
        item = {"name": best.name, "path": str(best), "category": "video"}
        self.set_last_found_file(item)
        return item

    def list_drive_or_folder_contents(
        self,
        location: str,
        max_items: int = 15,
        open_folder: bool = False,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        """
        Directly scans the specified drive or folder on disk (e.g. 'E', 'E:\\', 'Desktop', 'Downloads')
        and returns (ok, spoken_punjabi_summary, items_list).
        Never claims local files cannot be accessed.
        """
        target = (location or "").strip().lower()
        target_path: Path | None = None
        display_name = location

        if target in ("e", "e:", "e:\\", "e drive", "e folder", "ਈ", "ਈ ਡਰਾਈਵ", "ਈ ਫੋਲਡਰ", "ਈ ਫਾਈਲਾਂ"):
            target_path = Path("E:\\")
            display_name = "E ਡਰਾਈਵ / ਫੋਲਡਰ"
        elif target in ("d", "d:", "d:\\", "d drive", "d folder", "ਡੀ", "ਡੀ ਡਰਾਈਵ"):
            target_path = Path("D:\\")
            display_name = "D ਡਰਾਈਵ"
        elif target in ("c", "c:", "c:\\", "c drive", "ਸੀ ਡਰਾਈਵ"):
            target_path = Path("C:\\")
            display_name = "C ਡਰਾਈਵ"
        elif target in ("desktop", "ਡੈਸਕਟਾਪ", "ਡੈਸਕਟੋਪ"):
            target_path = self.home_dir / "Desktop"
            if not target_path.exists():
                target_path = self.home_dir / "OneDrive" / "Desktop"
            display_name = "Desktop"
        elif target in ("downloads", "ਡਾਊਨਲੋਡ"):
            target_path = self.home_dir / "Downloads"
            display_name = "Downloads"
        elif target in ("documents", "ਡੌਕੂਮੈਂਟ"):
            target_path = self.home_dir / "Documents"
            display_name = "Documents"
        elif target in ("pictures", "ਪਿਕਚਰਜ਼", "ਤਸਵੀਰਾਂ"):
            target_path = self.home_dir / "Pictures"
            display_name = "Pictures"
        else:
            # Check direct path
            p = Path(location)
            if p.exists() and p.is_dir():
                target_path = p
                display_name = p.name
            else:
                p = self.home_dir / location
                if p.exists() and p.is_dir():
                    target_path = p
                    display_name = p.name

        if not target_path or not target_path.exists():
            return False, f"ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, '{location}' ਨਾਂ ਦਾ ਫੋਲਡਰ ਜਾਂ ਡਰਾਈਵ ਨਹੀਂ ਮਿਲਿਆ।", []

        items: list[dict[str, Any]] = []
        try:
            with os.scandir(target_path) as it:
                for entry in it:
                    name_lower = entry.name.lower()
                    if name_lower.startswith(".") or name_lower in EXCLUDED_DIR_NAMES:
                        continue
                    try:
                        is_d = entry.is_dir(follow_symlinks=False)
                        p_entry = Path(entry.path)
                        items.append({
                            "name": entry.name,
                            "full_path": str(p_entry),
                            "category": "folder" if is_d else categorize_path(p_entry),
                            "is_dir": is_d,
                            "modified_time": entry.stat(follow_symlinks=False).st_mtime,
                        })
                    except Exception:
                        continue
        except Exception as exc:
            return False, f"ਫੋਲਡਰ ਪੜ੍ਹਨ ਵਿੱਚ ਸਮੱਸਿਆ ਆਈ: {exc}", []

        # Sort folders first, then alphabetically
        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        top_items = items[:max_items]

        if not top_items:
            msg = f"ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੇ PC ਦੇ {display_name} ਵਿੱਚ ਫਿਲਹਾਲ ਕੋਈ ਫਾਈਲਾਂ ਨਹੀਂ ਹਨ।"
            return True, msg, []

        listing_str = ", ".join(f"{idx+1}. {it['name']} ({'ਫੋਲਡਰ' if it['is_dir'] else 'ਫਾਈਲ'})" for idx, it in enumerate(top_items[:10]))
        msg = (
            f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੇ PC ਦੇ {display_name} ਵਿੱਚ ਕੁੱਲ {len(items)} ਆਈਟਮਾਂ ਮੌਜੂਦ ਹਨ। "
            f"ਮੁੱਖ ਫੋਲਡਰ ਅਤੇ ਫਾਈਲਾਂ ਹਨ: {listing_str}। "
            f"ਜੇਕਰ ਤੁਸੀਂ ਕਹੋ ਤਾਂ ਮੈਂ ਇਹਨਾਂ ਵਿੱਚੋਂ ਕੋਈ ਵੀ ਫੋਲਡਰ ਜਾਂ ਫਾਈਲ ਸਕ੍ਰੀਨ 'ਤੇ ਖੋਲ੍ਹ ਸਕਦੀ ਹਾਂ।"
        )

        if open_folder:
            try:
                os.startfile(str(target_path))
            except Exception:
                pass

        return True, msg, top_items


_GLOBAL_DEEP_INDEXER: Optional[DeepLaptopIndexer] = None
_GLOBAL_LOCK = threading.Lock()


def get_deep_indexer() -> DeepLaptopIndexer:
    """Returns the process-wide DeepLaptopIndexer instance."""
    global _GLOBAL_DEEP_INDEXER
    with _GLOBAL_LOCK:
        if _GLOBAL_DEEP_INDEXER is None:
            _GLOBAL_DEEP_INDEXER = DeepLaptopIndexer()
            _GLOBAL_DEEP_INDEXER.start_background_indexing()
        return _GLOBAL_DEEP_INDEXER
