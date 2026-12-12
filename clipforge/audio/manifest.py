"""Licensed track records. A track without a verified source is not used."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from clipforge.audio.licenses import SourceRecord, load_sources
from clipforge.core.errors import ConfigError
from clipforge.core.paths import config_dir


class TrackRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    artist: str
    source_url: str
    download_url: str = ""
    filename: str
    license: str
    license_source: str
    attribution: str = ""
    attribution_required: bool
    commercial_use: bool
    social_platform_use: bool
    bpm: float = 0
    energy: float = Field(ge=0, le=1)
    tags: list[str] = Field(default_factory=list)
    downloadable: bool = False
    notes: str = ""
    path: str = ""


def load_manifest(path: Path | None = None) -> list[TrackRecord]:
    """Read the shipped catalog."""
    target = path or (config_dir() / "music_manifest.yaml")
    return _read_tracks(target)


def load_folder_manifest(folder: Path) -> list[TrackRecord]:
    """Read a user folder's manifest.yaml. Missing file means no licensed tracks."""
    target = folder / "manifest.yaml"
    if not target.is_file():
        return []
    return _read_tracks(target)


def usable_track(track: TrackRecord, sources: dict[str, SourceRecord] | None = None) -> bool:
    """Reject a row whose license source is unknown or whose use flags are false."""
    records = sources if sources is not None else load_sources()
    source = records.get(track.license_source)
    if source is None:
        return False
    if not track.commercial_use or not track.social_platform_use:
        return False
    if track.attribution_required and not track.attribution.strip():
        return False
    if not track.license.strip() or not track.source_url.strip():
        return False
    return True


def _read_tracks(path: Path) -> list[TrackRecord]:
    if not path.is_file():
        raise ConfigError(f"Missing music manifest: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rows = data.get("tracks") or []
    tracks: list[TrackRecord] = []
    for row in rows:
        tracks.append(TrackRecord.model_validate(row))
    return tracks
