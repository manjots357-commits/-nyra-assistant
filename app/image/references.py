"""
Phase 17: Cyber Singh reference-asset resolver.

READ-ONLY: every function in this module only ever reads from the
reference library (settings.cyber_singh_reference_root, default the
project's own known location) -- never writes, moves, or deletes
anything there, and never blindly sends the whole folder anywhere; see
resolve_reference_assets()'s bounded selection below.

Inspected before implementation (Phase 17): the real reference library
contains, among other things, a "CS KNOWLEDGE PACK" (character/world/
visual-rules notes) and a
"Cyber_Singh_Master_Character_Identity_Prompt_v1.0.pdf" -- a detailed,
already-approved positive + negative identity-lock prompt written
specifically to keep Cyber Singh's appearance consistent across image
generators. That PDF's full text is transcribed verbatim below
(_FALLBACK_IDENTITY_PROMPT / _FALLBACK_NEGATIVE_PROMPT) -- this project
has no PDF-text-extraction library installed, so it can't be re-parsed
at runtime without a new dependency; the transcription is the honest
alternative to either adding one or inventing a new description. It is
still only ever the FALLBACK: resolve_reference_assets() always prefers
the real, live, plain-text files under the reference library when they
are reachable (e.g. if the library is later updated), and only falls
back to this constant when they aren't -- so image generation is never
blocked just because a drive isn't mounted, while a real, current
source is always preferred over the transcription when present.

Never redesigns Cyber Singh, never invents an appearance when the real
reference material is unavailable -- the fallback IS the real,
already-approved text, not a guess.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("image.references")

_DEFAULT_REFERENCE_ROOT = r"E:\CYBER SINGH\CYBER SINGH"

# Transcribed verbatim from this project's own authoritative reference
# document (see module docstring). Never edited to "improve" or
# reinterpret Cyber Singh's design -- any real change belongs in the
# source document itself, not here.
_FALLBACK_IDENTITY_PROMPT = (
    "Cyber Singh is a 6'3\" (190 cm), broad-shouldered, powerfully athletic "
    "Sikh futuristic superhero with an unmistakable, permanently consistent "
    "identity that must never change between generations. His face is "
    "masculine, symmetrical, and sharply defined with a strong square jaw, "
    "medium-brown Punjabi skin tone, high cheekbones, a straight nose, thick "
    "dark eyebrows, and a calm, fearless expression that projects wisdom, "
    "discipline, and quiet authority. His eyes are completely hidden behind "
    "sleek wraparound translucent electric-blue tactical visor glasses "
    "emitting a soft neon cyan-blue glow with subtle holographic "
    "reflections. He has a perfectly groomed full black Sikh beard with "
    "medium volume, sharply defined cheek lines, and a connected mustache. "
    "He always wears a royal cobalt-blue Sikh turban tied in a high "
    "Dumalla-inspired warrior style with crisp layered folds. A polished "
    "silver metallic Khanda emblem is centered on the forehead with a "
    "subtle electric-blue glow. His armor is an advanced titanium-chrome "
    "nano-technology exosuit with layered silver and gunmetal plates, "
    "carbon-fiber detailing, and precisely routed electric-blue energy "
    "conduits flowing through every seam. A circular white-blue Arc-Core "
    "reactor is centered on the chest, or in upgraded forms a glowing "
    "Khanda replaces it in exactly the same position. He wears a long "
    "royal navy-blue cape attached at both shoulders with a glowing Khanda "
    "insignia near the lower corner. His physique remains consistently "
    "heroic with a massive chest, muscular arms, narrow waist, and "
    "powerful legs. The permanent palette is royal blue, electric blue, "
    "cyan energy, titanium silver, gunmetal gray, chrome, and black carbon "
    "fiber. The armor is photorealistic with microscopic scratches, rain "
    "droplets, metallic reflections, and premium cinematic realism. Never "
    "alter his facial structure, beard, turban shape or color, visor, "
    "Khanda emblem placement, armor silhouette, chest core position, cape "
    "style, body proportions, or signature blue-and-silver color scheme. "
    "This identity is canonical and must remain identical across every "
    "image, poster, comic panel, cinematic frame, animation, and future "
    "generation."
)

_FALLBACK_NEGATIVE_PROMPT = (
    "Do not redesign the character, do not change ethnicity, beard, turban "
    "style, helmet, visor, armor colors, proportions, cape length, emblem "
    "position, chest reactor placement, hairstyle, age, body type, or "
    "facial features. No cartoon style, low quality, blurry textures, "
    "plastic materials, fantasy redesigns, random accessories, or "
    "inconsistent costume."
)

# Never send more than this many reference images to a provider,
# regardless of how many files the reference library actually has.
MAX_REFERENCE_IMAGES = 5

# Name fragments identifying a genuine character-likeness reference
# image among the reference library's files (case-insensitive) --
# deliberately narrow so promotional/marketing assets (banners, "coming
# soon" graphics, trailers, FB covers) already sitting in the same
# folder are never mistaken for a character reference.
_REFERENCE_IMAGE_INCLUDE = ("cyber singh", "cybersingh")
_REFERENCE_IMAGE_EXCLUDE = (
    "banner", "coming soon", "comin soon", "poster", "profile", "cover",
    "trailer", "release", "reel", "story", "screenshot", "website",
    "thumbnail", "tommorow", "facebook",
)


@dataclass
class ReferenceAssets:
    identity_prompt: str
    negative_prompt: str
    reference_image_paths: list = field(default_factory=list)
    # "live" -- read from the real reference library on this machine;
    # "fallback" -- library unreachable, used the embedded transcription.
    # Purely informational (surfaced in logs/data), never changes what
    # gets sent -- the fallback text is the same real, approved source.
    source: str = "fallback"


def reference_root() -> Path:
    configured = (settings.cyber_singh_reference_root or "").strip()
    return Path(configured) if configured else Path(_DEFAULT_REFERENCE_ROOT)


def _read_text_if_present(path: Path) -> str:
    try:
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError as exc:  # pragma: no cover - defensive, e.g. permission error
        logger.warning("Could not read reference file %s: %s", path, exc)
        return ""


def _find_reference_images(root: Path) -> list:
    """Bounded, name-filtered selection of real character-reference
    image files -- never the whole folder. Read-only (only lists and
    checks names; never opens/reads image bytes here)."""
    images_dir = root / "images"
    if not images_dir.is_dir():
        return []
    candidates = []
    try:
        for p in sorted(images_dir.iterdir()):
            if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            name = p.name.lower()
            if not any(inc in name for inc in _REFERENCE_IMAGE_INCLUDE):
                continue
            if any(exc in name for exc in _REFERENCE_IMAGE_EXCLUDE):
                continue
            candidates.append(str(p))
            if len(candidates) >= MAX_REFERENCE_IMAGES:
                break
    except OSError as exc:  # pragma: no cover - defensive
        logger.warning("Could not list reference images under %s: %s", images_dir, exc)
        return []
    return candidates


def resolve_reference_assets() -> ReferenceAssets:
    """
    Read-only; never modifies anything under the reference root. Prefers
    the real, live plain-text identity/visual-rules files under the
    reference library's "CS KNOWLEDGE PACK" when reachable on this
    machine, appended to the always-included fallback transcription;
    falls back to the transcription alone otherwise. Returns at most
    MAX_REFERENCE_IMAGES real reference image paths, filtered by name to
    exclude obvious promotional/marketing assets -- never the entire
    folder.
    """
    root = reference_root()
    knowledge_pack = root / "CYBER SINGH STORY" / "other parts" / "CS KNOWLEDGE PACK"

    core_identity = _read_text_if_present(knowledge_pack / "01_Core_Identity.md")
    visual_rules = _read_text_if_present(knowledge_pack / "06_Visual_Rules.md")
    live_text = "\n".join(t for t in (core_identity, visual_rules) if t)

    if live_text:
        identity_prompt = _FALLBACK_IDENTITY_PROMPT + "\n\n" + live_text
        source = "live"
    else:
        identity_prompt = _FALLBACK_IDENTITY_PROMPT
        source = "fallback"

    return ReferenceAssets(
        identity_prompt=identity_prompt,
        negative_prompt=_FALLBACK_NEGATIVE_PROMPT,
        reference_image_paths=_find_reference_images(root),
        source=source,
    )
