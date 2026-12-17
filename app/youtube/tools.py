"""
Phase 9: YouTube module for the CYBER SINGH EPISODES workflow.

Two layers, split the same way every other tools module in this
project is:

- SAFE / LOCAL: asset/metadata validation and readiness reporting for
  an episode (app/core/episodes.py::Episode) -- no network call, no
  credentials, nothing external touched. This is what the voice
  commands in app/ai/commands.py actually run.
- AUTHENTICATED: a clean provider boundary (YouTubeProvider) for the
  real YouTube Data API. See NullYouTubeProvider below -- it NEVER
  fakes an upload, NEVER claims YouTube is connected, and NEVER
  attempts browser-based publishing. If real OAuth credentials
  (YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN in .env) aren't all set, or
  even if they are, every write action returns a PROVIDER_NOT_CONFIGURED
  / NOT_IMPLEMENTED ProviderResult -- this build does not include a
  real YouTube Data API client (that needs the
  google-api-python-client / google-auth-oauthlib packages and a real,
  tested OAuth flow, neither of which exist here yet).

request_youtube_upload()/request_youtube_delete() are CONFIRM_REQUIRED
(upload) and HIGH_RISK+CONFIRM_REQUIRED (delete) in
app/security/permissions.py and are NEVER wired to a voice command --
no Command in app/ai/commands.py's registry references them, exactly
like Phase 7's delete_file and Phase 8's git_add/git_commit/git_push.
They exist so the provider boundary is real and testable, and so a
future Phase 12 confirmation UI has something to call.
"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("youtube.tools")


class YouTubeReadinessStatus(str, Enum):
    NOT_READY = "NOT_READY"
    READY_TO_UPLOAD = "READY_TO_UPLOAD"
    UPLOAD_PENDING = "UPLOAD_PENDING"
    UPLOADED = "UPLOADED"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


# Once an episode has reached one of these, revalidating its assets
# must never regress the stored status back to NOT_READY/READY_TO_UPLOAD
# -- an already-uploaded episode stays "uploaded" even if, say, the
# thumbnail file is later moved.
_ADVANCED_STATUSES = {
    YouTubeReadinessStatus.UPLOAD_PENDING.value,
    YouTubeReadinessStatus.UPLOADED.value,
    YouTubeReadinessStatus.PUBLISHED.value,
}


def validate_episode_for_youtube(episode: "Episode") -> list[str]:
    """Returns a list of human-readable missing-requirement messages;
    an empty list means the episode has everything YouTube needs."""
    problems: list[str] = []
    if not episode.video_path or not Path(episode.video_path).is_file():
        problems.append("final MP4 video file is missing")
    if not episode.thumbnail_path or not Path(episode.thumbnail_path).is_file():
        problems.append("thumbnail image is missing")
    if not (episode.title or "").strip():
        problems.append("title is missing")
    if not (episode.description or "").strip() and not (episode.caption or "").strip():
        problems.append("description/caption is missing")
    return problems


def check_episode_youtube_status(episode: "Episode") -> str:
    """Computes (and persists onto `episode.youtube_status`) the
    episode's current YouTube readiness, without regressing an
    already-advanced status -- see _ADVANCED_STATUSES above. Does not
    save the episode itself; callers save after any other changes."""
    if episode.youtube_status in _ADVANCED_STATUSES:
        return episode.youtube_status
    problems = validate_episode_for_youtube(episode)
    status = (
        YouTubeReadinessStatus.READY_TO_UPLOAD.value
        if not problems
        else YouTubeReadinessStatus.NOT_READY.value
    )
    episode.youtube_status = status
    return status


def prepare_youtube_metadata(episode: "Episode") -> dict:
    """Builds the title/description/tags/thumbnail a real upload would
    use -- never sent anywhere, never published, just assembled from
    what the episode package already has."""
    return {
        "title": episode.title,
        "description": episode.description or episode.caption,
        "tags": list(episode.tags),
        "hashtags": list(episode.hashtags),
        "thumbnail_path": episode.thumbnail_path,
        "video_path": episode.video_path,
    }


# --------------------------- provider boundary ---------------------------

class YouTubeProvider:
    """
    The full method surface a real YouTube Data API adapter would
    implement. Only get_youtube_provider()'s returned instance is ever
    used elsewhere in the app -- callers never reference a concrete
    provider class directly, so a real adapter can be dropped in later
    with no changes anywhere else.
    """

    def is_configured(self) -> bool:
        raise NotImplementedError

    def upload_video(self, episode: "Episode", visibility: str = "private") -> ProviderResult:
        raise NotImplementedError

    def set_title(self, video_id: str, title: str) -> ProviderResult:
        raise NotImplementedError

    def set_description(self, video_id: str, description: str) -> ProviderResult:
        raise NotImplementedError

    def upload_thumbnail(self, video_id: str, thumbnail_path: str) -> ProviderResult:
        raise NotImplementedError

    def set_visibility(self, video_id: str, visibility: str) -> ProviderResult:
        raise NotImplementedError

    def publish(self, video_id: str) -> ProviderResult:
        raise NotImplementedError

    def delete_video(self, video_id: str) -> ProviderResult:
        raise NotImplementedError


class NullYouTubeProvider(YouTubeProvider):
    """
    The only provider implementation that exists right now. Never
    fakes success -- every write action reports exactly why it can't
    run: either no credentials are configured at all, or (credentials
    aside) a real YouTube Data API client isn't implemented in this
    build yet. See the module docstring for what a real adapter needs.
    """

    def is_configured(self) -> bool:
        return bool(
            settings.youtube_client_id
            and settings.youtube_client_secret
            and settings.youtube_refresh_token
        )

    def _result(self) -> ProviderResult:
        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message=(
                    "YouTube is not connected. Set YOUTUBE_CLIENT_ID, "
                    "YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN in "
                    ".env to connect a YouTube account."
                ),
            )
        return ProviderResult(
            status="NOT_IMPLEMENTED",
            message=(
                "YouTube credentials are configured, but a real YouTube "
                "Data API client is not implemented in this build yet -- "
                "no upload/publish/delete was attempted."
            ),
        )

    def upload_video(self, episode: "Episode", visibility: str = "private") -> ProviderResult:
        return self._result()

    def set_title(self, video_id: str, title: str) -> ProviderResult:
        return self._result()

    def set_description(self, video_id: str, description: str) -> ProviderResult:
        return self._result()

    def upload_thumbnail(self, video_id: str, thumbnail_path: str) -> ProviderResult:
        return self._result()

    def set_visibility(self, video_id: str, visibility: str) -> ProviderResult:
        return self._result()

    def publish(self, video_id: str) -> ProviderResult:
        return self._result()

    def delete_video(self, video_id: str) -> ProviderResult:
        return self._result()


_YT_API = "https://www.googleapis.com/youtube/v3"
_YT_UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
_VISIBILITIES = ("private", "unlisted", "public")


class GoogleYouTubeProvider(YouTubeProvider):
    """
    Real YouTube Data API v3 adapter over plain urllib, authenticated by
    the shared Google OAuth token (app/google/auth.py, scope
    youtube.upload). Only chosen by get_youtube_provider() once that
    token exists, so tests and unconfigured installs keep the Null
    provider. Uploads default to private; delete stays refused.
    (Videos uploaded from an unaudited API project are locked private
    by YouTube regardless of what is requested.)
    """

    def is_configured(self) -> bool:
        from app.google import auth
        return auth.is_configured() and auth.has_scope(auth.YOUTUBE_UPLOAD_SCOPE)

    # ------------------------------ http ------------------------------

    def _request(self, method: str, url: str, body=None, headers=None,
                 timeout: int = 60):
        import json
        import urllib.error
        import urllib.request
        from app.google import auth

        hdrs = {"Authorization": f"Bearer {auth.get_valid_token()}"}
        hdrs.update(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json; charset=UTF-8")
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.headers, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"YouTube API {exc.code}: {detail}") from exc

    def _error(self, action: str, exc: Exception) -> ProviderResult:
        logger.warning("YouTube %s failed: %s", action, exc)
        return ProviderResult(status="ERROR", message=f"YouTube {action} failed: {exc}")

    def _not_connected(self) -> ProviderResult:
        return ProviderResult(
            status="PROVIDER_NOT_CONFIGURED",
            message="YouTube is not connected. Run: python -m app.google.auth",
        )

    # ----------------------------- actions -----------------------------

    def upload_video(self, episode: "Episode", visibility: str = "private") -> ProviderResult:
        import json
        import urllib.request

        if not self.is_configured():
            return self._not_connected()
        if visibility not in _VISIBILITIES:
            return ProviderResult(status="ERROR", message=f"Invalid visibility: {visibility}")
        meta = prepare_youtube_metadata(episode)
        video = Path(meta["video_path"] or "")
        if not video.is_file():
            return ProviderResult(status="ERROR", message=f"Video file not found: {video}")

        description = meta["description"] or ""
        if meta["hashtags"]:
            tags_line = " ".join(
                h if h.startswith("#") else f"#{h}" for h in meta["hashtags"]
            )
            description = f"{description}\n\n{tags_line}".strip()
        resource = {
            "snippet": {
                "title": (meta["title"] or "Untitled")[:100],
                "description": description[:5000],
                "tags": meta["tags"],
                "categoryId": "1",  # Film & Animation
            },
            "status": {"privacyStatus": visibility, "selfDeclaredMadeForKids": False},
        }
        size = video.stat().st_size
        try:
            headers, _ = self._request(
                "POST",
                f"{_YT_UPLOAD}/videos?uploadType=resumable&part=snippet,status",
                body=resource,
                headers={"X-Upload-Content-Type": "video/*",
                         "X-Upload-Content-Length": str(size)},
            )
            location = headers.get("Location")
            if not location:
                raise RuntimeError("no resumable upload URL returned")
            from app.google import auth
            with video.open("rb") as fh:
                req = urllib.request.Request(
                    location, data=fh, method="PUT",
                    headers={"Authorization": f"Bearer {auth.get_valid_token()}",
                             "Content-Type": "video/*",
                             "Content-Length": str(size)},
                )
                with urllib.request.urlopen(req, timeout=3600) as resp:
                    result = json.loads(resp.read() or b"{}")
        except Exception as exc:  # noqa: BLE001 - surfaced as typed ERROR
            return self._error("upload", exc)

        video_id = result.get("id", "")
        if not video_id:
            return ProviderResult(status="ERROR", message="YouTube upload returned no video id.")
        data = {"video_id": video_id,
                "url": f"https://youtu.be/{video_id}",
                "visibility": result.get("status", {}).get("privacyStatus", visibility)}
        if meta["thumbnail_path"]:
            thumb = self.upload_thumbnail(video_id, meta["thumbnail_path"])
            data["thumbnail"] = thumb.status
        return ProviderResult(
            status="SUCCESS",
            message=f"Uploaded to YouTube as {data['visibility']}: {data['url']}",
            data=data,
        )

    def upload_thumbnail(self, video_id: str, thumbnail_path: str) -> ProviderResult:
        if not self.is_configured():
            return self._not_connected()
        thumb = Path(thumbnail_path or "")
        if not thumb.is_file():
            return ProviderResult(status="ERROR", message=f"Thumbnail not found: {thumb}")
        ctype = "image/png" if thumb.suffix.lower() == ".png" else "image/jpeg"
        try:
            self._request(
                "POST",
                f"{_YT_UPLOAD}/thumbnails/set?videoId={video_id}",
                body=thumb.read_bytes(), headers={"Content-Type": ctype},
            )
        except Exception as exc:  # noqa: BLE001
            return self._error("thumbnail", exc)
        return ProviderResult(status="SUCCESS", message="Thumbnail set.",
                              data={"video_id": video_id})

    def _update_snippet(self, video_id: str, **changes) -> ProviderResult:
        if not self.is_configured():
            return self._not_connected()
        try:
            _, found = self._request("GET", f"{_YT_API}/videos?part=snippet&id={video_id}")
            items = found.get("items") or []
            if not items:
                return ProviderResult(status="ERROR", message=f"Video not found: {video_id}")
            snippet = items[0]["snippet"]
            snippet.update(changes)
            self._request("PUT", f"{_YT_API}/videos?part=snippet",
                          body={"id": video_id, "snippet": snippet})
        except Exception as exc:  # noqa: BLE001
            return self._error("update", exc)
        return ProviderResult(status="SUCCESS", message="Video updated.",
                              data={"video_id": video_id})

    def set_title(self, video_id: str, title: str) -> ProviderResult:
        return self._update_snippet(video_id, title=title[:100])

    def set_description(self, video_id: str, description: str) -> ProviderResult:
        return self._update_snippet(video_id, description=description[:5000])

    def set_visibility(self, video_id: str, visibility: str) -> ProviderResult:
        if not self.is_configured():
            return self._not_connected()
        if visibility not in _VISIBILITIES:
            return ProviderResult(status="ERROR", message=f"Invalid visibility: {visibility}")
        try:
            self._request("PUT", f"{_YT_API}/videos?part=status",
                          body={"id": video_id, "status": {"privacyStatus": visibility}})
        except Exception as exc:  # noqa: BLE001
            return self._error("visibility change", exc)
        return ProviderResult(status="SUCCESS", message=f"Video is now {visibility}.",
                              data={"video_id": video_id, "visibility": visibility})

    def publish(self, video_id: str) -> ProviderResult:
        return self.set_visibility(video_id, "public")

    def delete_video(self, video_id: str) -> ProviderResult:
        return ProviderResult(
            status="NOT_IMPLEMENTED",
            message="Deleting YouTube videos is intentionally not supported -- "
                    "delete it yourself in YouTube Studio.",
        )


def get_youtube_provider() -> YouTubeProvider:
    google = GoogleYouTubeProvider()
    try:
        if google.is_configured():
            return google
    except Exception:  # noqa: BLE001 - a broken token file must not break callers
        pass
    return NullYouTubeProvider()


# --------------------- CONFIRM_REQUIRED / HIGH_RISK, unwired ---------------------
# Neither function below is referenced by any Command in
# app/ai/commands.py's registry -- see the module docstring.

def request_youtube_upload(episode: "Episode", visibility: str = "private") -> ProviderResult:
    """CONFIRM_REQUIRED (app/security/permissions.py: "youtube_upload").
    Not wired to any voice command."""
    problems = validate_episode_for_youtube(episode)
    if problems:
        return ProviderResult(
            status="ERROR",
            message="Episode is not ready to upload: " + "; ".join(problems),
        )
    provider = get_youtube_provider()
    return provider.upload_video(episode, visibility=visibility)


def request_youtube_publish(video_id: str) -> ProviderResult:
    """CONFIRM_REQUIRED (app/security/permissions.py: "youtube_publish").
    Not wired to any voice command."""
    return get_youtube_provider().publish(video_id)


def request_youtube_delete(video_id: str) -> ProviderResult:
    """HIGH_RISK + CONFIRM_REQUIRED (app/security/permissions.py:
    "youtube_delete"). Not wired to any voice command, and stays that
    way until Phase 12's confirmation UI exists."""
    return get_youtube_provider().delete_video(video_id)


# --------------------------- voice-facing wrappers ---------------------------
# Thin SAFE wrappers -- what app/ai/orchestrator.py's default_context()
# wires into CommandContext. Both only read/update local episode state;
# neither ever calls request_youtube_upload/publish/delete above.

def voice_check_youtube_ready(episode_number: int) -> str:
    from app.core.episodes import get_episode, save_episode

    episode = get_episode(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."
    status = check_episode_youtube_status(episode)
    save_episode(episode)
    if status == YouTubeReadinessStatus.READY_TO_UPLOAD.value:
        return f"Episode {episode_number} is ready to upload to YouTube."
    if status in _ADVANCED_STATUSES:
        return f"Episode {episode_number} is already {status.replace('_', ' ').lower()}."
    problems = validate_episode_for_youtube(episode)
    return f"Episode {episode_number} is not ready to upload: {'; '.join(problems)}."


def voice_prepare_youtube_upload(episode_number: int) -> str:
    from app.core.episodes import get_episode, save_episode

    episode = get_episode(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."
    problems = validate_episode_for_youtube(episode)
    if problems:
        return f"Cannot prepare YouTube upload for episode {episode_number}: {'; '.join(problems)}."
    metadata = prepare_youtube_metadata(episode)
    if episode.youtube_status not in _ADVANCED_STATUSES:
        episode.youtube_status = YouTubeReadinessStatus.READY_TO_UPLOAD.value
    save_episode(episode)
    return (
        f'YouTube metadata prepared for episode {episode_number}: title "{metadata["title"]}". '
        "It's ready to upload -- actually publishing requires confirmation, "
        "which isn't wired up yet."
    )
