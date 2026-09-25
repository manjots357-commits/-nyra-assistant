"""
Phase 16: AI Story Engine for the CYBER SINGH EPISODES workflow.

Two layers, split the same way app/youtube/tools.py and
app/social/tools.py are:

- SAFE / LOCAL: reading an episode's story text, validating it's
  present, and composing the spoken status of any analysis already on
  record (app/core/episodes.py::Episode.story_analysis) -- no network
  call, nothing external touched.
- PROVIDER BOUNDARY: a clean, provider-independent interface
  (AIStoryProvider) for turning a story into structured analysis
  (characters, locations, scenes, narration, image/video prompts,
  estimated durations). See NullAIStoryProvider below -- it NEVER
  fabricates an analysis. If no AI provider is configured
  (AI_API_KEY blank in .env), it reports PROVIDER_NOT_CONFIGURED; if
  one is configured, it reports NOT_IMPLEMENTED, because this build
  does not include a real LLM client (that needs a real SDK -- e.g.
  the `anthropic` or `openai` package -- and a tested prompt/parsing
  pipeline, neither of which exist here yet).

Unlike YouTube upload/publish or a social post, calling a configured AI
provider to analyze a story doesn't publish anything externally-visible
or write to any external account -- it only consumes API usage to
produce LOCAL output stored on the episode's own record. That is why
"analyze episode <N> story" (app/security/permissions.py:
"episode_story_analyze") is classified LOW_RISK and IS wired to voice,
unlike Phase 9/10's YouTube/social provider actions -- it can never
fake success (NullAIStoryProvider never returns SUCCESS), so wiring it
directly is safe: worst case it truthfully reports the provider isn't
configured yet.

request_story_analysis() only ever writes `episode.story_analysis` and
advances `episode.state` to ANALYSIS_COMPLETE when the provider result
status is actually "SUCCESS" -- on PROVIDER_NOT_CONFIGURED/
NOT_IMPLEMENTED/ERROR, the episode is left exactly as it was.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("story.tools")


class StoryEngineError(Exception):
    """A story-engine operation was given invalid input. Caught by
    app/ai/orchestrator.py's generic error handler exactly like every
    other *Error type in this project -- never a crash, never silent."""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------- data model ---------------------------

@dataclass
class Scene:
    scene_number: int
    description: str = ""
    narration: str = ""
    visual_direction: str = ""
    image_prompt: str = ""
    video_prompt: str = ""
    estimated_duration_seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Scene":
        return cls(**d)


@dataclass
class StoryAnalysis:
    summary: str = ""
    characters: list = field(default_factory=list)
    locations: list = field(default_factory=list)
    scenes: list = field(default_factory=list)  # list[Scene]
    provider: str = ""
    generated_at: str = ""

    def to_dict(self) -> dict:
        return {
            "summary": self.summary,
            "characters": list(self.characters),
            "locations": list(self.locations),
            "scenes": [s.to_dict() if isinstance(s, Scene) else dict(s) for s in self.scenes],
            "provider": self.provider,
            "generated_at": self.generated_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "StoryAnalysis":
        d = dict(d)
        scenes = [Scene.from_dict(s) if not isinstance(s, Scene) else s for s in d.get("scenes", [])]
        return cls(
            summary=d.get("summary", ""),
            characters=list(d.get("characters", [])),
            locations=list(d.get("locations", [])),
            scenes=scenes,
            provider=d.get("provider", ""),
            generated_at=d.get("generated_at", ""),
        )


# --------------------------- SAFE / local ---------------------------

def validate_episode_for_story_analysis(episode: "Episode") -> list[str]:
    """Returns a list of human-readable missing-requirement messages;
    an empty list means the episode has what's needed to attempt an
    analysis (a real provider call may still fail or be unconfigured)."""
    problems: list[str] = []
    if not (episode.story_text or "").strip():
        problems.append("story text is missing")
    return problems


def story_analysis_status_text(episode: "Episode") -> str:
    """Short spoken clause describing analysis state, composed into the
    fuller "check episode <N>" status by app/ai/orchestrator.py."""
    if not episode.story_analysis:
        return "story not analyzed yet"
    scene_count = len(episode.story_analysis.get("scenes") or [])
    return f"story analysis complete ({scene_count} scene{'s' if scene_count != 1 else ''})"


# --------------------------- provider boundary ---------------------------

class AIStoryProvider:
    """
    The full method surface a real AI story-analysis adapter would
    implement. Only get_ai_story_provider()'s returned instance is ever
    used elsewhere in the app -- callers never reference a concrete
    provider class directly, so a real adapter can be dropped in later
    with no changes anywhere else.
    """

    def is_configured(self) -> bool:
        raise NotImplementedError

    def analyze_story(self, story_text: str, episode_name: str = "") -> ProviderResult:
        raise NotImplementedError


class NullAIStoryProvider(AIStoryProvider):
    """
    The only provider implementation that exists right now. Never
    fabricates an analysis -- reports exactly why it can't run: either
    no AI_API_KEY is configured at all, or (configured or not) a real
    AI client isn't implemented in this build yet. See the module
    docstring for what a real adapter needs.
    """

    def is_configured(self) -> bool:
        return bool((settings.ai_api_key or "").strip())

    def analyze_story(self, story_text: str, episode_name: str = "") -> ProviderResult:
        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message=(
                    "No AI provider is connected. Set AI_PROVIDER and "
                    "AI_API_KEY in .env to enable story analysis."
                ),
            )
        return ProviderResult(
            status="NOT_IMPLEMENTED",
            message=(
                f'AI_PROVIDER={settings.ai_provider!r} is configured, but a '
                "real AI story-analysis client is not implemented in this "
                "build yet -- no analysis was attempted."
            ),
        )


def get_ai_story_provider() -> AIStoryProvider:
    return NullAIStoryProvider()


def request_story_analysis(episode: "Episode") -> ProviderResult:
    """
    LOW_RISK (app/security/permissions.py: "episode_story_analyze") --
    wired to voice, unlike Phase 9/10's YouTube/social provider actions,
    because it can never publish anything or fake success (see module
    docstring). Only writes `episode.story_analysis` and advances
    `episode.state` to ANALYSIS_COMPLETE when the provider genuinely
    returns SUCCESS; does not save the episode itself -- callers save
    after (see app/core/episodes.py::set_episode_state()).
    """
    problems = validate_episode_for_story_analysis(episode)
    if problems:
        return ProviderResult(
            status="ERROR",
            message=f"Cannot analyze episode: {'; '.join(problems)}.",
        )

    result = get_ai_story_provider().analyze_story(episode.story_text, episode.episode_name)
    if result.status == "SUCCESS":
        analysis_dict = result.data.get("story_analysis")
        if analysis_dict is None:
            # Defensive: a real provider is required to hand back the
            # analysis via result.data -- a SUCCESS with none is a
            # provider bug, not something to silently accept as done.
            return ProviderResult(
                status="ERROR",
                message="AI provider reported success but returned no analysis data.",
            )
        episode.story_analysis = analysis_dict
    return result


# --------------------------- voice-facing wrapper ---------------------------
# Thin LOW_RISK wrapper -- what app/ai/orchestrator.py's default_context()
# wires into CommandContext.

def voice_analyze_episode_story(episode_number: int) -> str:
    from app.core.episodes import EpisodeState, get_episode, set_episode_state

    episode = get_episode(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    result = request_story_analysis(episode)
    if result.status == "SUCCESS":
        set_episode_state(episode, EpisodeState.ANALYSIS_COMPLETE)
        scene_count = len(episode.story_analysis.get("scenes") or [])
        return (
            f"Episode {episode_number} story analysis complete: "
            f"{scene_count} scene{'s' if scene_count != 1 else ''} identified."
        )
    return f"Episode {episode_number} story analysis: {result.message}"
