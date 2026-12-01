"""
Phase 17: Image Generation for the CYBER SINGH EPISODES workflow.

Same split as app/story/tools.py and app/youtube/tools.py:

- SAFE / LOCAL: building the generation prompt from real episode/scene
  data plus the real Cyber Singh reference material
  (app/image/references.py), resolving the target output path inside
  the episode's own Episode Studio workspace (app/core/episode_studio.py),
  and verifying whatever a provider actually produced. No network call,
  no credentials, nothing external touched.
- PROVIDER BOUNDARY: a clean, provider-independent interface
  (ImageGenerator) for turning a prompt into a real image file. See
  NullImageGenerator below -- it NEVER fabricates an image. If no image
  provider is configured (IMAGE_API_KEY blank in .env), it reports
  PROVIDER_NOT_CONFIGURED; if one is configured, it reports
  NOT_IMPLEMENTED, because this build does not include a real
  image-generation API client yet.

generate_scene_image() is the ONE place a scene's image is ever
produced. It NEVER writes a placeholder file itself -- the output path
is only ever written to by a real ImageGenerator implementation
(NullImageGenerator writes nothing at all), and generate_scene_image()
verifies the result (exists, non-zero size, real image-format header)
before ever reporting SUCCESS or recording it on the episode. A scene's
`generated_image_path` is only ever set after that verification passes.

Not a second state machine: per-scene generation results are recorded
as ordinary new keys on the SAME scene dicts app.story.tools already
produces inside episode.story_analysis["scenes"] -- no new storage, no
new EpisodeState value. Whether the whole episode's EpisodeState
advances to IMAGES_GENERATED is decided by
app/command_center/tools.py's image-generation stage runner (it only
advances once every scene has a verified image) -- see that module.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult
from app.image.references import resolve_reference_assets

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("image.tools")


class ImageGenerationError(Exception):
    """An image-generation operation was given invalid input. Caught by
    app/ai/orchestrator.py's generic error handler exactly like every
    other *Error type in this project -- never a crash, never silent."""


# Known image-file magic byte signatures -- this project has no
# Pillow/PIL dependency, so "valid image format" is verified by
# signature sniffing rather than a full decode. This still catches a
# provider that wrote something that isn't actually an image (e.g. an
# HTML error page saved with a .png extension); it does not attempt to
# fully decode/validate pixel data.
_IMAGE_SIGNATURES = {
    b"\x89PNG\r\n\x1a\n": "PNG",
    b"\xff\xd8\xff": "JPEG",
}


def _sniff_image_format(path: Path) -> "str | None":
    try:
        with open(path, "rb") as f:
            header = f.read(16)
    except OSError:
        return None
    for signature, name in _IMAGE_SIGNATURES.items():
        if header.startswith(signature):
            return name
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "WEBP"
    return None


def verify_generated_image(path: "str | Path") -> "str | None":
    """
    Returns None if `path` is a real, non-empty, recognizable image
    file; otherwise a human-readable reason it failed verification.
    Never raises. This is the ONE gate a provider's output must pass
    before generate_scene_image() will ever report SUCCESS.
    """
    p = Path(path)
    if not p.is_file():
        return "output file does not exist"
    try:
        size = p.stat().st_size
    except OSError as exc:  # pragma: no cover - defensive
        return f"could not read output file: {exc}"
    if size <= 0:
        return "output file is empty (0 bytes)"
    fmt = _sniff_image_format(p)
    if fmt is None:
        return "output file is not a recognized image format (PNG/JPEG/WEBP)"
    return None


# --------------------------- prompt construction ---------------------------

def build_scene_image_prompt(episode: "Episode", scene: dict) -> str:
    """
    Combines the real Cyber Singh identity/style reference with the
    scene's OWN real, already-produced content (app.story.tools's
    Scene.description/visual_direction/image_prompt) -- never invents
    scene content. Returns "" if the scene has no real content to build
    a prompt from at all.
    """
    refs = resolve_reference_assets()
    parts = [refs.identity_prompt]

    description = (scene.get("description") or "").strip()
    visual_direction = (scene.get("visual_direction") or "").strip()
    scene_prompt = (scene.get("image_prompt") or "").strip()

    if not (description or visual_direction or scene_prompt):
        return ""

    if description:
        parts.append(f"Scene: {description}")
    if visual_direction:
        parts.append(f"Visual direction: {visual_direction}")
    if scene_prompt:
        parts.append(scene_prompt)

    episode_name = (episode.episode_name or "").strip()
    if episode_name:
        parts.append(f"Episode: {episode_name}")

    return "\n\n".join(parts)


# --------------------------- provider boundary ---------------------------

class ImageGenerator:
    """
    The full method surface a real image-generation adapter would
    implement. Only get_image_provider()'s returned instance is ever
    used elsewhere in the app -- callers never reference a concrete
    provider class directly, so a real adapter can be dropped in later
    with no changes anywhere else.
    """

    def is_configured(self) -> bool:
        raise NotImplementedError

    def generate_image(
        self,
        prompt: str,
        negative_prompt: str,
        output_path: Path,
        reference_image_paths: "list | None" = None,
    ) -> ProviderResult:
        """A real implementation writes the generated image to
        `output_path` and returns SUCCESS with
        data={"image_path": str(output_path)} only if that write
        actually happened."""
        raise NotImplementedError


class NullImageGenerator(ImageGenerator):
    """
    Reports missing credentials or an unsupported provider without creating a file.
    """

    def is_configured(self) -> bool:
        return bool((settings.image_api_key or "").strip())

    def generate_image(
        self,
        prompt: str,
        negative_prompt: str,
        output_path: Path,
        reference_image_paths: "list | None" = None,
    ) -> ProviderResult:
        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message=(
                    "No image-generation provider is connected. Set "
                    "IMAGE_PROVIDER and IMAGE_API_KEY in .env to enable "
                    "image generation (Phase 17)."
                ),
            )
        return ProviderResult(
            status="NOT_IMPLEMENTED",
            message=(
                f'IMAGE_PROVIDER={settings.image_provider!r} is configured, '
                "but a real image-generation client is not implemented in "
                "this build yet -- no image was generated."
            ),
        )


class GeminiImageGenerator(ImageGenerator):
    """Opt-in Gemini adapter. Only the requested text leaves the machine."""

    def is_configured(self) -> bool:
        return bool(settings.image_api_key.strip())

    def generate_image(
        self,
        prompt: str,
        negative_prompt: str,
        output_path: Path,
        reference_image_paths: "list | None" = None,
    ) -> ProviderResult:
        import base64

        import httpx

        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message="Set the image provider's credentials locally to generate images.",
            )
        if reference_image_paths:
            return ProviderResult(
                status="REFERENCE_NOT_SUPPORTED",
                message="This image provider is configured for text prompts. Scene reference files stay on this PC.",
            )
        text = prompt[:4000].strip()
        if not text:
            return ProviderResult(status="ERROR", message="Describe the image you want to make.")
        if negative_prompt:
            text += "\nAvoid: " + negative_prompt[:1200]
        try:
            response = httpx.post(
                "https://generativelanguage.googleapis.com/v1beta/interactions",
                headers={"x-goog-api-key": settings.image_api_key, "Api-Revision": "2026-05-20"},
                json={
                    "model": "gemini-nano-banana-2.1",
                    "store": False,
                    "input": text,
                    "response_format": {"type": "image", "image_size": "1K"},
                },
                timeout=45.0,
            )
            response.raise_for_status()
            parts = [
                item for step in response.json()["steps"] if step.get("type") == "model_output"
                for item in step.get("content", []) if item.get("type") == "image"
            ]
            encoded = parts[-1]["data"]
            if not isinstance(encoded, str) or len(encoded) > 16 * 1024 * 1024:
                raise ValueError("Invalid image response.")
            output_path.write_bytes(base64.b64decode(encoded, validate=True))
            if verify_generated_image(output_path) is not None:
                return ProviderResult(status="ERROR", message="The image provider did not return a usable image.")
        except (httpx.HTTPError, OSError, ValueError, TypeError, IndexError, KeyError):
            return ProviderResult(status="ERROR", message="Gemini did not return an image. Check the configured provider and try again.")
        return ProviderResult(status="SUCCESS", message="Image generated.", data={"image_path": str(output_path)})


def get_image_provider() -> ImageGenerator:
    if settings.image_provider.strip().lower() == "gemini":
        return GeminiImageGenerator()
    return NullImageGenerator()


# --------------------------- generation orchestration ---------------------------

def generate_scene_image(episode: "Episode", scene: dict) -> ProviderResult:
    """
    The ONE place a scene's image is ever produced. Builds the prompt
    from real data, resolves a path-confined output location inside the
    episode's own Episode Studio workspace, calls the configured
    provider, and verifies the result before ever recording it or
    reporting SUCCESS. Does not save the episode itself -- callers save
    (see app/command_center/tools.py's image-generation stage runner).
    """
    scene_number = scene.get("scene_number")

    prompt = build_scene_image_prompt(episode, scene)
    if not prompt:
        return ProviderResult(
            status="ERROR",
            message=f"Scene {scene_number} has no description or image prompt yet -- run the story analysis first.",
        )

    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(episode.episode_number)
    output_path = workspace.images_dir / f"scene_{scene_number}.png"

    # Defense in depth, matching every other module's path-confinement
    # discipline: the resolved output path must stay inside this
    # episode's own images_dir, even though it's built entirely from an
    # int-cast episode/scene number and can't itself contain a path
    # separator or "..".
    try:
        output_path.resolve().relative_to(workspace.images_dir.resolve())
    except ValueError:  # pragma: no cover - unreachable given int-cast inputs
        return ProviderResult(status="ERROR", message="Resolved output path is outside the episode's workspace.")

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

    problem = verify_generated_image(output_path)
    if problem:
        logger.warning(
            "Image provider reported SUCCESS for episode %s scene %s but output failed verification: %s",
            episode.episode_number, scene_number, problem,
        )
        return ProviderResult(
            status="ERROR",
            message=f"Provider reported success but the output failed verification: {problem}.",
        )

    scene["generated_image_path"] = str(output_path)
    scene["image_status"] = "IMAGE_GENERATED"
    logger.info("Image generated and verified: episode %s scene %s -> %s", episode.episode_number, scene_number, output_path)
    return ProviderResult(
        status="SUCCESS",
        message=f"Image generated and verified for scene {scene_number}.",
        data={"image_path": str(output_path)},
    )
