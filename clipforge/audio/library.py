"""Find local audio files that already have a license record."""

from __future__ import annotations

from pathlib import Path

from clipforge.audio.licenses import load_sources
from clipforge.audio.manifest import TrackRecord, load_folder_manifest, load_manifest, usable_track
from clipforge.audio.settings import MusicSettings
from clipforge.core.config import AppConfig
from clipforge.core.paths import user_dir


def library_dir(config: AppConfig, settings: MusicSettings) -> Path:
    """Downloaded tracks live under the ClipForge settings folder."""
    return user_dir(config.paths.settings_dirname) / settings.library_dirname


def available_tracks(
    config: AppConfig,
    settings: MusicSettings,
    *,
    folder: Path | None = None,
) -> list[TrackRecord]:
    """Return catalog and user-folder tracks whose audio file is present and licensed."""
    sources = load_sources()
    found: list[TrackRecord] = []
    roots = [library_dir(config, settings)]
    if folder is not None:
        roots.append(folder)
    catalog = {track.filename: track for track in load_manifest() if usable_track(track, sources)}
    for root in roots:
        if not root.is_dir():
            continue
        user_rows = {track.filename: track for track in load_folder_manifest(root) if usable_track(track, sources)}
        for path in sorted(root.iterdir()):
            if not path.is_file() or path.suffix.lower() not in {ext.lower() for ext in settings.extensions}:
                continue
            track = user_rows.get(path.name) or catalog.get(path.name)
            if track is None:
                continue
            found.append(track.model_copy(update={"path": str(path)}))
    return found
