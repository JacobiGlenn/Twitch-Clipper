"""Destination layout and clip filenames."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.util import slugify


def run_directory(destination: Path, login: str, vod_id: str, when: datetime | None = None) -> Path:
    """<destination>/<streamer>_<vodId>_<YYYYMMDD>/"""
    stamp = (when or datetime.now()).strftime("%Y%m%d")
    safe_login = "".join(ch if ch.isalnum() else "_" for ch in login) or "streamer"
    safe_vod = "".join(ch if ch.isalnum() else "_" for ch in vod_id) or "local"
    path = destination / f"{safe_login}_{safe_vod}_{stamp}"
    for name in ("tiktok", "instagram_reels", "facebook_reels", "_review", "_work"):
        (path / name).mkdir(parents=True, exist_ok=True)
    return path


def clip_stem(clip_id: int, score: float, category: str, hook: str, suffix: str) -> str:
    """001_s8.6_funny_three-word-hook_TT"""
    return f"{clip_id:03d}_s{score:.1f}_{category}_{slugify(hook)}_{suffix}"


def safe_token(value: str, fallback: str) -> str:
    """Keep letters and digits. Other characters become underscores."""
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in value).strip("_")
    return cleaned or fallback


def source_folder_name(streamer: str, vod_id: str) -> str:
    """One destination folder per source video."""
    return f"{safe_token(streamer, 'streamer')}_stream{safe_token(vod_id, 'vod')}"


def videos_root(destination: Path) -> Path:
    """Folder that holds every finished clip for this destination."""
    return destination / "ClipForge Videos"


def platform_video_dir(destination: Path, platform: str, config: AppConfig) -> Path:
    """Social-media folder inside ClipForge Videos. Existing folders are reused."""
    label = config.output.platform_names.get(platform) or safe_token(platform, "Clip")
    folder = videos_root(destination) / label
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def final_clip_name(config: AppConfig, streamer: str, vod_id: str, platform: str, index: int) -> str:
    """Name one finished clip from the YAML template."""
    label = config.output.platform_names.get(platform) or safe_token(platform, "Clip")
    return config.output.filename.format(
        streamer=safe_token(streamer, "streamer"),
        vod_id=safe_token(vod_id, "vod"),
        platform=safe_token(label, "Clip"),
        n=index,
    )


def unique_output(directory: Path, name: str) -> Path:
    """Return a path that does not overwrite an existing file."""
    path = directory / name
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    index = 2
    while True:
        candidate = directory / f"{stem}_{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1
