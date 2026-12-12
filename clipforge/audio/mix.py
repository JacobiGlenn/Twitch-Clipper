"""ffmpeg inputs and the sidechain mix. Callers skip this when music is off."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from clipforge.audio.settings import MusicSettings


@dataclass(frozen=True)
class MusicMix:
    """One background track and the gains for this render."""

    path: Path
    duration_s: float
    music_level: float
    source_level: float
    track_id: str
    attribution: str
    attribution_required: bool


def input_args(mix: MusicMix) -> list[str]:
    """Loop the music so a short track still covers the clip."""
    return ["-stream_loop", "-1", "-i", str(mix.path)]


def mix_filters(current: str, mix: MusicMix, settings: MusicSettings, sample_rate: int) -> tuple[list[str], str]:
    """Duck the music under the clip audio and return the new label."""
    duck = settings.duck
    duration = max(0.2, mix.duration_s)
    parts = [
        (
            f"[1:a]atrim=start=0:end={duration:.3f},asetpts=PTS-STARTPTS,"
            f"aresample={sample_rate},aformat=channel_layouts=stereo,"
            f"volume={mix.music_level:.4f}[bgm]"
        ),
        f"[{current}]volume={mix.source_level:.4f},asplit=2[gamebed][gamesc]",
        (
            "[bgm][gamesc]sidechaincompress="
            f"threshold={duck.threshold}:ratio={duck.ratio}:attack={duck.attack_ms}:"
            f"release={duck.release_ms}:makeup={duck.makeup}[bgmduck]"
        ),
        "[gamebed][bgmduck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[amixed]",
    ]
    return parts, "amixed"
