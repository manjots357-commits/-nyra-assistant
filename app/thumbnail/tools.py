"""
Phase 22: Thumbnail Engine for the CYBER SINGH EPISODES workflow.

Reuses Phase 17's exact image-generation provider boundary
(app.image.tools.get_image_provider()/ImageGenerator) -- a thumbnail is
just another generated image at YouTube's standard aspect ratio, so no
second provider abstraction is created here. Reuses Phase 17's
reference material (app.image.references.resolve_reference_assets())
for Cyber Singh character/style continuity, and Phase 18's
dimension-parsing helper (app.image.qc.parse_image_dimensions()) for
technical validation -- never a second image-header parser.

TECHNICAL QC vs VISUAL/CONTENT QUALITY (explicit split, per spec):
  - check_thumbnail_technical() below verifies only what can actually be
    verified without a vision model: file exists, non-zero size, valid
    image format, dimensions/aspect ratio, correct episode association.
  - Whether the thumbnail "looks good" or faithfully renders Cyber
    Singh's likeness is NEVER claimed -- that would need a real
    vision-AI model, which does not exist in this build (see
    _visual_quality_not_implemented()).

EXISTING-THUMBNAIL PROTECTION: if episode.thumbnail_path already points
to a real, valid file, generate_episode_thumbnail() NEVER regenerates
or overwrites it -- it reports the existing one as-is and does not call
any provider. This project has no delete/replace capability for a
human-approved asset, so an existing valid thumbnail is preserved
until a human replaces the file directly -- exactly the "preserve it,
report it, never auto-replace" rule this phase was given.

Not a second state machine: the thumbnail's own status lives entirely
on the existing Episode.thumbnail_path field (Phase 9) -- no new
storage. Whether EpisodeState advances to THUMBNAIL_READY is decided by
app/command_center/tools.py's thumbnail stage runner, exactly the same
pattern as Phase 17/18/19/20's stage runners.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult
from app.image.qc import parse_image_dimensions
from app.image.references import resolve_reference_assets
from app.image.tools import get_image_provider, verify_generated_image

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("thumbnail.tools")

# YouTube's own recommended thumbnail spec: 1280x720, 16:9. Real
# thumbnails vary somewhat in exact pixel size, so both dimension and
# aspect-ratio checks use a reasonable tolerance rather than an exact
# pixel match.
RECOMMENDED_WIDTH = 1280
RECOMMENDED_HEIGHT = 720
_MIN_WIDTH = 640
_MIN_HEIGHT = 360
TARGET_ASPECT_RATIO = 16 / 9
_ASPECT_RATIO_TOLERANCE = 0.05  # ~5% -- accepts 16:9 and very close crops


class ThumbnailError(Exception):
    """A thumbnail operation was given invalid input. Caught by
    app/ai/orchestrator.py's generic error handler exactly like every
    other *Error type in this project -- never a crash, never silent."""


@dataclass
class ThumbnailCheck:
    name: str
    passed: bool
    detail: str
    category: str = "technical"  # "technical" | "visual"


@dataclass
class ThumbnailReport:
    episode_number: int
    thumbnail_path: str
    passed: bool
    checks: "list[ThumbnailCheck]" = field(default_factory=list)

    @property
    def technical_checks(self) -> "list[ThumbnailCheck]":
        return [c for c in self.checks if c.category == "technical"]

    @property
    def visual_checks(self) -> "list[ThumbnailCheck]":
        return [c for c in self.checks if c.category == "visual"]

    def summary(self) -> str:
        det = self.technical_checks
        passed_count = sum(1 for c in det if c.passed)
        if self.passed:
            return f"Technical QC passed: {passed_count}/{len(det)} checks."
        failed = "; ".join(f"{c.name}: {c.detail}" for c in det if not c.passed)
        return f"Technical QC failed: {passed_count}/{len(det)} checks. Failures: {failed}"


def _visual_quality_not_implemented() -> ThumbnailCheck:
    """Honestly reports NOT_IMPLEMENTED -- never claims to verify
    subjective visual/content quality without a real vision-AI model,
    which does not exist in this build."""
    return ThumbnailCheck(
        "visual_content_quality", False,
        "NOT_IMPLEMENTED -- verifying whether the thumbnail looks good or "
        "faithfully matches Cyber Singh's canonical appearance would "
        "require a real vision-AI model. No such capability exists in "
        "this build.",
        category="visual",
    )


def check_thumbnail_technical(path: "str | Path", episode_number: int) -> ThumbnailReport:
    """
    Deterministic TECHNICAL QC only -- never a subjective/visual verdict.
    Never raises, never modifies the file.
    """
    p = Path(path)
    checks: "list[ThumbnailCheck]" = []

    problem = verify_generated_image(p)
    if problem:
        checks.append(ThumbnailCheck("file_valid", False, problem))
        checks.append(_visual_quality_not_implemented())
        return ThumbnailReport(episode_number=episode_number, thumbnail_path=str(p), passed=False, checks=checks)
    checks.append(ThumbnailCheck("file_valid", True, "File exists, is non-empty, and is a recognized image format."))

    dims = parse_image_dimensions(p)
    if dims is None:
        checks.append(ThumbnailCheck("dimensions", False, "Could not parse image dimensions from the file header."))
    else:
        width, height = dims
        if width < _MIN_WIDTH or height < _MIN_HEIGHT:
            checks.append(ThumbnailCheck(
                "dimensions", False,
                f"Dimensions {width}x{height} are below the minimum {_MIN_WIDTH}x{_MIN_HEIGHT}.",
            ))
        else:
            checks.append(ThumbnailCheck("dimensions", True, f"Dimensions: {width}x{height}."))

        ratio = width / height if height else 0
        if abs(ratio - TARGET_ASPECT_RATIO) > _ASPECT_RATIO_TOLERANCE:
            checks.append(ThumbnailCheck(
                "aspect_ratio", False,
                f"Aspect ratio {ratio:.3f} is not close enough to the required 16:9 ({TARGET_ASPECT_RATIO:.3f}).",
            ))
        else:
            checks.append(ThumbnailCheck("aspect_ratio", True, f"Aspect ratio {ratio:.3f} matches 16:9."))

    try:
        from app.core.episode_studio import resolve_episode_workspace_root

        workspace_root = resolve_episode_workspace_root(episode_number)
        p.resolve().relative_to((workspace_root / "thumbnail").resolve())
        checks.append(ThumbnailCheck("episode_association", True, f"Thumbnail is inside episode {episode_number}'s own workspace."))
    except (ValueError, Exception) as exc:
        checks.append(ThumbnailCheck("episode_association", False, f"Thumbnail is not inside episode {episode_number}'s workspace: {exc}"))

    checks.append(_visual_quality_not_implemented())

    technical = [c for c in checks if c.category == "technical"]
    passed = all(c.passed for c in technical)
    return ThumbnailReport(episode_number=episode_number, thumbnail_path=str(p), passed=passed, checks=checks)


def _thumbnail_prompt(episode: "Episode") -> str:
    """Real, non-fabricated prompt: Cyber Singh's canonical identity
    (Phase 17's own reference material) plus this episode's real story
    summary/first-scene visual direction, framed for a thumbnail
    (close hero shot, bold, dramatic lighting) -- never invents story
    content that isn't already on the episode."""
    refs = resolve_reference_assets()
    parts = [refs.identity_prompt, "Format: dramatic close-up hero shot suitable for a YouTube thumbnail, bold lighting, high contrast, 16:9 composition."]

    summary = (episode.story_analysis or {}).get("summary") or ""
    if summary.strip():
        parts.append(f"Episode context: {summary.strip()}")

    scenes = (episode.story_analysis or {}).get("scenes") or []
    if scenes:
        first_visual = (scenes[0].get("visual_direction") or "").strip()
        if first_visual:
            parts.append(f"Visual direction: {first_visual}")

    episode_name = (episode.episode_name or "").strip()
    if episode_name:
        parts.append(f"Episode: {episode_name}")

    return "\n\n".join(parts)


def generate_episode_thumbnail(episode: "Episode") -> ProviderResult:
    """
    The ONE place an episode's thumbnail is ever produced. Never
    regenerates/overwrites an existing valid thumbnail -- reports it
    as-is instead. Builds the prompt from real data, resolves a
    path-confined output location inside the episode's own Episode
    Studio workspace, calls the configured provider, and verifies the
    result (technical QC) before ever recording it or reporting
    SUCCESS.
    """
    existing = (episode.thumbnail_path or "").strip()
    if existing:
        problem = verify_generated_image(existing)
        if problem is None:
            return ProviderResult(
                status="SUCCESS",
                message=f"An approved thumbnail already exists for this episode -- preserved, not regenerated: {existing}.",
                data={"thumbnail_path": existing, "preserved_existing": True},
            )
        logger.warning(
            "Episode %s has thumbnail_path=%s but it failed verification (%s) -- will attempt a new one.",
            episode.episode_number, existing, problem,
        )

    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(episode.episode_number)
    output_path = workspace.thumbnail_dir / f"thumbnail_ep{episode.episode_number}.png"

    try:
        output_path.resolve().relative_to(workspace.thumbnail_dir.resolve())
    except ValueError:  # pragma: no cover - unreachable given int-cast episode numbers
        return ProviderResult(status="ERROR", message="Resolved thumbnail path is outside the episode's workspace.")

    prompt = _thumbnail_prompt(episode)
    refs = resolve_reference_assets()
    provider = get_image_provider()
    result = provider.generate_image(
        prompt=prompt,
        negative_prompt=refs.negative_prompt,
        output_path=output_path,
        reference_image_paths=refs.reference_image_paths,
    )
    if result.status != "SUCCESS":
        return result

    report = check_thumbnail_technical(output_path, episode.episode_number)
    if not report.passed:
        logger.warning(
            "Thumbnail provider reported SUCCESS for episode %s but technical QC failed: %s",
            episode.episode_number, report.summary(),
        )
        return ProviderResult(status="ERROR", message=f"Provider reported success but {report.summary()}")

    episode.thumbnail_path = str(output_path)
    logger.info("Thumbnail generated and verified for episode %s -> %s", episode.episode_number, output_path)
    return ProviderResult(
        status="SUCCESS",
        message=f"Thumbnail generated and verified for episode {episode.episode_number}.",
        data={"thumbnail_path": str(output_path), "preserved_existing": False},
    )
