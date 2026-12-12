"""Two-pass EBU loudness measurement via ffmpeg loudnorm."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.ffmpeg import run_ffmpeg


def measure(path: Path, config: AppConfig) -> dict[str, str]:
    """First loudnorm pass. Returns the measured_* values for the second pass."""
    enc = config.encode
    proc = run_ffmpeg(
        config,
        [
            "-i",
            str(path),
            "-af",
            f"loudnorm=I={enc.loudness_lufs}:TP={enc.true_peak_dbtp}:LRA={enc.loudness_lra}:print_format=json",
            "-f",
            "null",
            "-",
        ],
    )
    match = re.search(r"\{[\s\S]*\}", proc.stderr or "")
    if not match:
        return {}
    payload = json.loads(match.group(0))
    return {
        "measured_I": str(payload.get("input_i", enc.loudness_lufs)),
        "measured_TP": str(payload.get("input_tp", enc.true_peak_dbtp)),
        "measured_LRA": str(payload.get("input_lra", enc.loudness_lra)),
        "measured_thresh": str(payload.get("input_thresh", "-30")),
        "offset": str(payload.get("target_offset", "0")),
    }


def usable_measurement(measured: dict[str, str] | None) -> dict[str, str] | None:
    """Drop a loudnorm reading that ffmpeg will reject, including a silent -inf pass."""
    if not measured:
        return None
    try:
        values = [float(measured[key]) for key in ("measured_I", "measured_TP", "measured_LRA", "measured_thresh", "offset")]
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(value) for value in values):
        return None
    if not -99.0 <= values[0] <= 0.0:
        return None
    return measured


def loudnorm_filter(config: AppConfig, measured: dict[str, str] | None = None) -> str:
    """Second-pass filter when measured values exist, otherwise a single pass."""
    enc = config.encode
    base = f"loudnorm=I={enc.loudness_lufs}:TP={enc.true_peak_dbtp}:LRA={enc.loudness_lra}"
    measured = usable_measurement(measured)
    if not measured:
        return base
    return (
        f"{base}:measured_I={measured['measured_I']}:measured_TP={measured['measured_TP']}:"
        f"measured_LRA={measured['measured_LRA']}:measured_thresh={measured['measured_thresh']}:"
        f"offset={measured['offset']}:linear=true"
    )


def correct_loudness(path: Path, config: AppConfig) -> None:
    """Nudge a finished file toward the target when peaks kept loudnorm short.

    Gunfire has a high crest factor, so a true-peak limit can leave the clip
    several LU quiet. A short gain-and-limit remux keeps the picture and brings
    the integrated level back inside the validator.
    """
    target = config.encode.loudness_lufs
    tolerance = config.encode.loudness_tolerance_lu
    for _attempt in range(4):
        current = integrated_lufs(path, config)
        if current is None or abs(current - target) <= tolerance:
            return
        gain = target - current
        if gain > 0:
            gain *= 1.7
        tmp = path.with_name(path.stem + ".loud.mp4")
        run_ffmpeg(
            config,
            [
                "-i",
                str(path),
                "-c:v",
                "copy",
                "-af",
                f"volume={gain:.2f}dB,alimiter=limit=0.84:level=disabled",
                "-c:a",
                "aac",
                "-b:a",
                config.encode.audio_bitrate,
                "-ar",
                str(config.encode.audio_rate),
                "-ac",
                str(config.encode.audio_channels),
                "-movflags",
                "+faststart",
                str(tmp),
            ],
        )
        tmp.replace(path)


def integrated_lufs(path: Path, config: AppConfig) -> float | None:
    """Read input_i from a print-only pass. None if ffmpeg could not measure."""
    try:
        measured = measure(path, config)
    except Exception:
        return None
    raw = measured.get("measured_I")
    if raw is None or raw in {"-inf", "inf"}:
        return None
    try:
        return float(raw)
    except ValueError:
        return None
