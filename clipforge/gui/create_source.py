"""Classify a Create-screen source before a run starts. No network."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from clipforge.core.config import AppConfig
from clipforge.ingest.urlparse import looks_like_twitch_url, normalize_twitch_url


@dataclass(frozen=True)
class SourceCheck:
    """A source that can start, or a reason it cannot."""

    ok: bool
    source: str | None
    is_url: bool
    reason: str
    next_action: str


def check_create_source(
    text: str,
    file_paths: list[str],
    config: AppConfig,
    *,
    destination_ready: bool,
) -> SourceCheck:
    """Accept a Twitch VOD or clip link, or a local video. Reject everything else with a next step."""
    if not destination_ready:
        return SourceCheck(
            False,
            None,
            False,
            "Clips need a folder before a run can start.",
            "Choose a folder, then paste a Twitch link or drop a video.",
        )
    raw = text.strip()
    files = [path for path in file_paths if path]
    if not raw and not files:
        return SourceCheck(
            False,
            None,
            False,
            "The start box is empty.",
            "Paste a Twitch VOD link or drop a video file.",
        )
    candidate = raw or files[0]
    if _looks_like_url(candidate):
        return _check_url(candidate)
    return _check_file(candidate, config)


def _looks_like_url(text: str) -> bool:
    lower = text.lower()
    return lower.startswith("http://") or lower.startswith("https://") or looks_like_twitch_url(text)


def _check_url(text: str) -> SourceCheck:
    normalized = normalize_twitch_url(text)
    if looks_like_twitch_url(normalized):
        return SourceCheck(True, normalized, True, "", "")
    host = (urlparse(normalized).netloc or "").lower()
    path = (urlparse(normalized).path or "").lower()
    if "twitch.tv" in host:
        if path.strip("/") and "/videos/" not in path and "/clip/" not in path and "clips.twitch.tv" not in host:
            return SourceCheck(
                False,
                None,
                True,
                "That Twitch link is a channel page, not a VOD.",
                "Paste a link like twitch.tv/videos/123456789, or drop a video file.",
            )
        return SourceCheck(
            False,
            None,
            True,
            "That Twitch link is not a VOD or clip.",
            "Use twitch.tv/videos/<id> or a clip link, then press Find clips.",
        )
    return SourceCheck(
        False,
        None,
        True,
        "That link is not a Twitch VOD or clip.",
        "Paste a Twitch VOD link, or drop a video file from this Mac.",
    )


def _check_file(text: str, config: AppConfig) -> SourceCheck:
    path = Path(text).expanduser()
    if not path.exists():
        return SourceCheck(
            False,
            None,
            False,
            f"There is no file at {path.name or text}.",
            "Drop a video file, or paste a Twitch VOD link.",
        )
    if path.is_dir():
        return SourceCheck(
            False,
            None,
            False,
            f"{path.name} is a folder, not a video.",
            "Drop a video file, or paste a Twitch VOD link.",
        )
    suffixes = {item.lower() if item.startswith(".") else f".{item.lower()}" for item in config.gui.video_suffixes}
    if path.suffix.lower() not in suffixes:
        listed = ", ".join(sorted(suffixes))
        return SourceCheck(
            False,
            None,
            False,
            f"{path.name} is not a video ClipForge can open.",
            f"Drop a video file ({listed}), or paste a Twitch VOD link.",
        )
    return SourceCheck(True, str(path), False, "", "")
