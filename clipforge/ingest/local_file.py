"""Local media helpers: extract analysis audio and estimate disk need."""

from __future__ import annotations

import shutil
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import DiskSpaceError
from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.models import MediaProbe
from clipforge.ingest.probe import select_audio_index


def extract_wav(source: Path, dest: Path, probe: MediaProbe, config: AppConfig, track_number: int) -> Path:
    """Write mono PCM audio at the analysis sample rate."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    index = select_audio_index(probe, track_number)
    rate = config.signals.analysis_sample_rate
    run_ffmpeg(
        config,
        [
            "-i",
            str(source),
            "-map",
            f"0:a:{index}",
            "-ac",
            "1",
            "-ar",
            str(rate),
            "-c:a",
            "pcm_s16le",
            str(dest),
        ],
    )
    return dest


def estimate_bytes(duration_s: float, bit_rate: int, config: AppConfig, clips: int | None = None) -> int:
    """Rough byte estimate for a download or for rendered outputs."""
    rate = bit_rate or config.tools.bitrate_fallback_bps
    download = int(duration_s * rate / 8)
    count = clips if clips is not None else config.disk.assumed_clips_if_unknown
    rendered = int(count * config.disk.assumed_clip_s * config.disk.output_bits_per_sec / 8)
    return download + rendered


def ensure_free_space(dest: Path, needed_bytes: int, config: AppConfig, *, full_download: bool) -> None:
    """Refuse to start when the destination cannot hold the estimate."""
    dest.mkdir(parents=True, exist_ok=True)
    if not os_access_write(dest):
        raise DiskSpaceError(f"Cannot write to {dest}.")
    free = shutil.disk_usage(dest).free
    required = int(needed_bytes * (1 + config.disk.safety_margin_fraction))
    if full_download:
        required = max(required, config.disk.min_free_bytes)
    if free < required:
        raise DiskSpaceError(
            f"Not enough free space in {dest}. Need about {required // 1_000_000} MB and "
            f"{free // 1_000_000} MB is free."
        )


def os_access_write(dest: Path) -> bool:
    """True when a small probe file can be created."""
    probe = dest / ".clipforge_write_test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError:
        return False
    return True
