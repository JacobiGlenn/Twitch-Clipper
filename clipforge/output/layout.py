"""Destination layout and clip filenames."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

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
