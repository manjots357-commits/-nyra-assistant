"""
Phase 22: Metadata Engine (title / description / caption / hashtags)
for the CYBER SINGH EPISODES workflow.

Deterministic, template-based composition from REAL episode/story data
-- unlike image/thumbnail generation, this genuinely needs no external
AI provider: every word comes from data already on the episode record
or its real story analysis (Phase 16). This module POPULATES those
fields for the first time from real content; it never invents story
details that aren't there, and it is a different job from
app.youtube.tools.prepare_youtube_metadata()/app.social.tools's
prepare_social_posts(), which only ever REPACKAGE whatever is already
on the record -- this module is what puts real values there in the
first place.

Context resolution (per Phase 26 integration): uses
app.knowledge.registry.get_episode_registry() as the authoritative,
already-conflict-resolved combined view (source library lore + DB
record + workspace state) for the episode's title, falling back to the
episode's own real story_analysis summary / story_text for narrative
content -- never guesses when sources disagree; the registry's own
precedence (DB state wins once a real story analysis exists) is reused
as-is, not re-decided here.

NEVER overwrites an already-set field: generate_episode_metadata() only
ever fills in fields that are currently blank -- an existing title/
description/caption/hashtags/tags value (however it got there) is
always preserved and reported back unchanged, never silently replaced.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("metadata.tools")

ALL_METADATA_FIELDS = frozenset({"title", "description", "caption", "hashtags"})

# Real, established lore text (app/image/references.py's own fallback
# transcription / CS KNOWLEDGE PACK's 01_Core_Identity.md) -- reused
# verbatim as the branding tagline, never a separately invented phrase.
_BRAND_TAGLINE = "Cyber Singh -- Punjab's First AI Superhero"
_BASE_HASHTAGS = ["#CyberSingh", "#CyberSinghAI", "#PunjabiSuperhero"]
_BASE_TAGS = ["Cyber Singh", "Cyber Singh AI", "Punjabi superhero", "AI superhero series"]

_MAX_TITLE_LENGTH = 100  # YouTube's own title limit is 100 characters


class MetadataError(Exception):
    """A metadata operation was given invalid input. Caught by
    app/ai/orchestrator.py's generic error handler exactly like every
    other *Error type in this project -- never a crash, never silent."""


def _truncate(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def resolve_story_context(episode: "Episode") -> str:
    """
    The real narrative content this module composes from, in order of
    authority: this episode's own AI-analyzed summary (Phase 16, the
    most specific and current) -> its raw story text (always real, set
    by the user) -> the external Cyber Singh source library's synopsis
    for this same episode number (only if the DB has nothing at all).
    Returns "" if none exist -- callers must treat that as a missing
    prerequisite, never fabricate around it.
    """
    summary = ((episode.story_analysis or {}).get("summary") or "").strip()
    if summary:
        return summary

    story_text = (episode.story_text or "").strip()
    if story_text:
        return story_text

    try:
        from app.knowledge.base import get_knowledge_base

        lore = get_knowledge_base().get_episode_lore(episode.episode_number)
        if lore and (lore.synopsis or "").strip():
            return lore.synopsis.strip()
    except Exception as exc:  # pragma: no cover - defensive, knowledge base is optional
        logger.warning("Could not consult the knowledge base for episode %s: %s", episode.episode_number, exc)

    return ""


def _authoritative_title(episode: "Episode") -> str:
    """Prefers Phase 26's already-conflict-resolved registry title
    (source library lore, falling back to the DB's episode_name) over
    re-deriving one here -- never guesses between disagreeing sources
    itself."""
    try:
        from app.knowledge.registry import get_episode_registry

        record = get_episode_registry().get_episode_record(episode.episode_number)
        if record and record.title:
            return record.title
    except Exception as exc:  # pragma: no cover - defensive, registry is optional
        logger.warning("Could not consult the episode registry for episode %s: %s", episode.episode_number, exc)
    return (episode.episode_name or "").strip()


def generate_title(episode: "Episode", story_context: str) -> str:
    known_title = _authoritative_title(episode)
    if known_title and known_title.lower() != f"episode {episode.episode_number}":
        base = f"Cyber Singh Episode {episode.episode_number}: {known_title}"
    else:
        hook = story_context.split(".")[0].strip() if story_context else ""
        base = f"Cyber Singh Episode {episode.episode_number}" + (f" -- {hook}" if hook else "")
    return _truncate(base, _MAX_TITLE_LENGTH)


def generate_description(episode: "Episode", story_context: str) -> str:
    lines = [f"Cyber Singh -- Episode {episode.episode_number}", "", _BRAND_TAGLINE, ""]
    lines.append(story_context)
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if scenes:
        lines.append("")
        lines.append(f"{len(scenes)} scene(s) in this episode.")
    lines.append("")
    lines.append(" ".join(_BASE_HASHTAGS))
    return "\n".join(l for l in lines if l is not None).strip()


def generate_caption(episode: "Episode", story_context: str) -> str:
    hook = story_context.split(".")[0].strip() if story_context else _BRAND_TAGLINE
    hook = _truncate(hook, 200)
    return f"{hook} -- #CyberSingh Episode {episode.episode_number}"


def generate_hashtags_and_tags(episode: "Episode") -> "tuple[list, list]":
    characters = (episode.story_analysis or {}).get("characters") or []
    locations = (episode.story_analysis or {}).get("locations") or []

    hashtags = list(_BASE_HASHTAGS) + [f"#Episode{episode.episode_number}"]
    tags = list(_BASE_TAGS) + [f"Episode {episode.episode_number}"]

    for name in characters:
        name = str(name).strip()
        if not name:
            continue
        tags.append(name)
        hashtags.append("#" + "".join(ch for ch in name if ch.isalnum()))

    for place in locations:
        place = str(place).strip()
        if place:
            tags.append(place)

    # De-duplicate while preserving order.
    hashtags = list(dict.fromkeys(h for h in hashtags if h and h != "#"))
    tags = list(dict.fromkeys(t for t in tags if t))
    return hashtags, tags


def generate_episode_metadata(episode: "Episode", fields: "set[str] | frozenset[str]") -> ProviderResult:
    """
    Generates ONLY the requested fields that are currently blank on
    `episode` -- an already-set field is reported as preserved, never
    replaced. Refuses (ERROR, no mutation) if this episode has no real
    story content anywhere to compose from. Does not save the episode
    itself -- callers save (see app/command_center/tools.py's metadata
    stage runner / app/command_center/tools.py's field-specific voice
    wrapper).
    """
    requested = set(fields) & ALL_METADATA_FIELDS
    if not requested:
        requested = set(ALL_METADATA_FIELDS)

    story_context = resolve_story_context(episode)
    if not story_context:
        return ProviderResult(
            status="ERROR",
            message=(
                f"Episode {episode.episode_number} has no story information yet "
                "(no story analysis, no story text, and nothing found in the "
                "Cyber Singh source library) -- run the story analysis first."
            ),
        )

    generated: list = []
    preserved: list = []

    if "title" in requested:
        if (episode.title or "").strip():
            preserved.append("title")
        else:
            episode.title = generate_title(episode, story_context)
            generated.append("title")

    if "description" in requested:
        if (episode.description or "").strip():
            preserved.append("description")
        else:
            episode.description = generate_description(episode, story_context)
            generated.append("description")

    if "caption" in requested:
        if (episode.caption or "").strip():
            preserved.append("caption")
        else:
            episode.caption = generate_caption(episode, story_context)
            generated.append("caption")

    if "hashtags" in requested:
        if episode.hashtags:
            preserved.append("hashtags")
        else:
            hashtags, tags = generate_hashtags_and_tags(episode)
            episode.hashtags = hashtags
            if not episode.tags:
                episode.tags = tags
            generated.append("hashtags")

    message_bits = []
    if generated:
        message_bits.append("generated: " + ", ".join(generated))
    if preserved:
        message_bits.append("already set, preserved: " + ", ".join(preserved))
    message = f"Episode {episode.episode_number} metadata -- " + "; ".join(message_bits) + "."

    return ProviderResult(
        status="SUCCESS",
        message=message,
        data={"generated_fields": generated, "preserved_fields": preserved},
    )
