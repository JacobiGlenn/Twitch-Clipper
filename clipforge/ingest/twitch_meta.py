"""VOD metadata from Helix when keys exist, otherwise from a yt-dlp info dict."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import ClipForgeError, VodUnavailableError
from clipforge.core.logging import log_event, logger
from clipforge.core.models import VodMetadata
from clipforge.core.util import parse_helix_duration
from clipforge.ingest.urlparse import ParsedUrl

_UNAVAILABLE = (
    "subscriber-only",
    "subscriber only",
    "sub only",
    "vod_manifest_restricted",
    "unauthorized_entitlements",
    "does not exist",
    "video not found",
    "private",
    "expired",
    "login required",
    "no access",
    "404",
)


def classify_download_error(message: str) -> Exception:
    """Turn a downloader error into a short message. Never a bypass hint."""
    lower = message.lower()
    if "cancel" in lower:
        return ClipForgeError("Cancelled.")
    if any(token in lower for token in _UNAVAILABLE):
        if any(token in lower for token in ("subscriber", "entitlement", "sub only", "login required", "no access")):
            return VodUnavailableError(
                "This VOD is subscriber-only or private. ClipForge will not bypass that. "
                "If your own account can already watch it, pass a cookies file and try again."
            )
        return VodUnavailableError("This VOD is missing, private, or expired. Nothing was downloaded.")
    if "403" in lower or "forbidden" in lower:
        return VodUnavailableError(
            "Twitch refused that VOD. It may be private, expired, or blocked. Nothing was downloaded."
        )
    if "is live" in lower or "live stream" in lower or "currently live" in lower:
        return VodUnavailableError("That link is a live stream. ClipForge needs a finished VOD.")
    if any(token in lower for token in ("timed out", "timeout", "network", "connection", "name resolution", "temporary failure", "unreachable")):
        return ClipForgeError("Could not reach Twitch. Check the network and try again.")
    if "no audio" in lower or "audio only" in lower and "video" in lower:
        return ClipForgeError("That link came back without sound. ClipForge needs a VOD with picture and sound.")
    if "ffmpeg is not installed" in lower or "ffmpeg not found" in lower or "ffmpeg was not found" in lower:
        return ClipForgeError(
            "ffmpeg was not found, so that link could not be cut. Install ffmpeg and try again."
        )
    if any(token in lower for token in ("ffmpeg", "mp4", "postprocess", "requested format", "no video")):
        return ClipForgeError(
            "That link did not come back as a video with picture and sound. Check the link and try again."
        )
    return ClipForgeError("Could not download that video. Check the link and your connection.")


def metadata_from_info(parsed: ParsedUrl, info: dict) -> VodMetadata:
    """Map a yt-dlp info dict onto VodMetadata."""
    raw_id = str(info.get("id") or parsed.vod_id or "")
    vod_id = parsed.vod_id
    if parsed.kind == "clip":
        parent = str(info.get("video_id") or info.get("vod_id") or "")
        if parent.startswith("v") and parent[1:].isdigit():
            vod_id = parent[1:]
        elif parent.isdigit():
            vod_id = parent
        else:
            vod_id = parsed.clip_slug
    elif vod_id is None and raw_id.startswith("v") and raw_id[1:].isdigit():
        vod_id = raw_id[1:]
    elif vod_id is None and raw_id.isdigit():
        vod_id = raw_id
    game = ""
    chapters = info.get("chapters") or []
    if len(chapters) == 1:
        game = str(chapters[0].get("title") or "")
    created = None
    if info.get("timestamp"):
        created = str(info.get("upload_date") or info.get("timestamp"))
    return VodMetadata(
        vod_id=vod_id,
        clip_slug=parsed.clip_slug,
        url=parsed.url,
        title=str(info.get("title") or ""),
        game=game,
        duration_s=float(info.get("duration") or 0),
        created_at=created,
        login=str(info.get("uploader_id") or ""),
        display_name=str(info.get("uploader") or ""),
        avatar_url=None,
        viewable="public",
        source="yt-dlp",
        start_hint_s=parsed.start_hint_s,
    )


def metadata_from_url_only(parsed: ParsedUrl) -> VodMetadata:
    """Last-resort metadata when no network info is available."""
    return VodMetadata(
        vod_id=parsed.vod_id,
        clip_slug=parsed.clip_slug,
        url=parsed.url,
        source="url",
        start_hint_s=parsed.start_hint_s,
    )


def fetch_helix(parsed: ParsedUrl, config: AppConfig) -> VodMetadata | None:
    """Fetch Helix video and user records. Return None when keys are missing or the call fails."""
    client_id = os.environ.get("TWITCH_CLIENT_ID", "").strip()
    secret = os.environ.get("TWITCH_CLIENT_SECRET", "").strip()
    if not client_id or not secret or not parsed.vod_id:
        log_event(logger(), "helix_skipped", reason="missing_credentials_or_id")
        return None
    try:
        token = _app_token(config, client_id, secret)
        video = _get_json(
            f"{config.twitch.helix_videos_url}?id={urllib.parse.quote(parsed.vod_id)}",
            client_id,
            token,
        )
    except Exception as exc:
        log_event(logger(), "helix_failed", error=type(exc).__name__)
        return None
    rows = video.get("data") or []
    if not rows:
        raise VodUnavailableError("Twitch has no public video with that id. It may be deleted or still processing.")
    item = rows[0]
    viewable = str(item.get("viewable") or "public")
    if viewable not in {"public", ""}:
        raise VodUnavailableError(
            "This VOD is not public. ClipForge will not bypass a subscriber or private restriction. "
            "If your own account can already watch it, pass a cookies file."
        )
    login = str(item.get("user_login") or "")
    avatar = _avatar(config, client_id, token, str(item.get("user_id") or ""), login)
    return VodMetadata(
        vod_id=str(item.get("id") or parsed.vod_id),
        url=parsed.url,
        title=str(item.get("title") or ""),
        duration_s=parse_helix_duration(str(item.get("duration") or "0s")),
        created_at=item.get("created_at"),
        login=login,
        display_name=str(item.get("user_name") or login),
        avatar_url=avatar,
        viewable=viewable or "public",
        source="helix",
        start_hint_s=parsed.start_hint_s,
    )


def download_avatar(url: str, dest: Path) -> Path | None:
    """Save a profile image. Failure leaves the outro without an avatar."""
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, dest)  # noqa: S310 — user-configured Helix CDN URL
    except Exception:
        log_event(logger(), "avatar_download_failed")
        return None
    return dest


def _app_token(config: AppConfig, client_id: str, secret: str) -> str:
    body = urllib.parse.urlencode(
        {"client_id": client_id, "client_secret": secret, "grant_type": "client_credentials"}
    ).encode()
    request = urllib.request.Request(config.twitch.helix_token_url, data=body, method="POST")
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        payload = json.loads(response.read().decode())
    token = payload.get("access_token")
    if not token:
        raise VodUnavailableError("Twitch did not return an app token. Check the client id and secret.")
    return str(token)


def _get_json(url: str, client_id: str, token: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={"Client-Id": client_id, "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 404}:
            raise VodUnavailableError("Twitch could not find that video, or the API credentials were rejected.") from exc
        raise


def _avatar(config: AppConfig, client_id: str, token: str, user_id: str, login: str) -> str | None:
    if user_id:
        query = f"id={urllib.parse.quote(user_id)}"
    elif login:
        query = f"login={urllib.parse.quote(login)}"
    else:
        return None
    try:
        payload = _get_json(f"{config.twitch.helix_users_url}?{query}", client_id, token)
    except Exception:
        return None
    rows = payload.get("data") or []
    if not rows:
        return None
    return rows[0].get("profile_image_url")
