"""Choose a mix for one clip. Disabled jobs return immediately."""

from __future__ import annotations

from pathlib import Path

from clipforge.audio.library import available_tracks
from clipforge.audio.manifest import TrackRecord
from clipforge.audio.match import choose_track
from clipforge.audio.mix import MusicMix
from clipforge.audio.settings import MusicSettings, load_music_settings
from clipforge.core.config import AppConfig


def choose_mix(
    config: AppConfig,
    *,
    enabled: bool,
    duration_s: float,
    game: str,
    category: str,
    hook: str = "",
    music_level: float | None = None,
    source_level: float | None = None,
    folder: str | None = None,
    settings: MusicSettings | None = None,
) -> tuple[MusicMix | None, str]:
    """Return a mix and a short warning. Off means no library scan."""
    if not enabled:
        return None, ""
    music = settings or load_music_settings()
    tracks = available_tracks(config, music, folder=Path(folder).expanduser() if folder else None)
    track = choose_track(tracks, music, game=game, category=category, hook=hook)
    if track is None:
        return None, "Background music is on, but no licensed track is in the music folder."
    mix = MusicMix(
        path=Path(track.path),
        duration_s=duration_s,
        music_level=music.music_level if music_level is None else music_level,
        source_level=music.source_audio_level if source_level is None else source_level,
        track_id=track.id,
        attribution=track.attribution,
        attribution_required=track.attribution_required,
    )
    return mix, ""


def credit_line(track: TrackRecord) -> str:
    """Attribution to show when the license requires it."""
    if not track.attribution_required:
        return ""
    return track.attribution.strip()
