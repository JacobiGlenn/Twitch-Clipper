"""Fail loudly when an output file does not match the preset."""

from __future__ import annotations

import json
from pathlib import Path

from clipforge.core.config import AppConfig, PlatformPreset
from clipforge.core.ffmpeg import run_ffmpeg, run_ffprobe
from clipforge.render.loudness import integrated_lufs


def validate_output(
    path: Path,
    config: AppConfig,
    preset: PlatformPreset,
    *,
    body_s: float,
    outro_s: float,
    caption_y_fraction: float | None = None,
    words: list | None = None,
    skip_captions: bool = False,
) -> list[str]:
    """Return human-readable failures. An empty list means the file passed."""
    proc = run_ffprobe(config, ["-print_format", "json", "-show_format", "-show_streams", str(path)])
    payload = json.loads(proc.stdout or "{}")
    errors: list[str] = []
    video = next((s for s in payload.get("streams") or [] if s.get("codec_type") == "video"), None)
    audio = next((s for s in payload.get("streams") or [] if s.get("codec_type") == "audio"), None)
    if video is None:
        return [f"{path.name}: no video stream"]
    if audio is None:
        errors.append(f"{path.name}: no audio stream")
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    if width != config.encode.width or height != config.encode.height:
        errors.append(f"{path.name}: resolution {width}x{height}, expected {config.encode.width}x{config.encode.height}")
    fps = _fps(video.get("avg_frame_rate"))
    if abs(fps - config.encode.fps) > 0.5:
        errors.append(f"{path.name}: fps {fps:.2f}, expected {config.encode.fps}")
    duration = float((payload.get("format") or {}).get("duration") or 0)
    expected = body_s + outro_s
    tolerance = config.encode.duration_frame_tolerance / max(config.encode.fps, 1) * 8
    if abs(duration - expected) > max(tolerance, 0.2):
        errors.append(f"{path.name}: duration {duration:.3f}s, expected about {expected:.3f}s")
    if body_s < preset.min_length_s - tolerance or body_s > preset.hard_max_s + tolerance:
        errors.append(
            f"{path.name}: clip body {body_s:.2f}s is outside {preset.min_length_s:.0f}–{preset.hard_max_s:.0f}s"
        )
    if audio is not None:
        audio_duration = float(audio.get("duration") or duration)
        video_duration = float(video.get("duration") or duration)
        if abs(audio_duration - video_duration) > config.encode.av_drift_max_s:
            errors.append(
                f"{path.name}: A/V drift {abs(audio_duration - video_duration) * 1000:.0f} ms exceeds the limit"
            )
    if path.stat().st_size > config.disk.output_size_warn_bytes:
        errors.append(f"{path.name}: larger than the configured size warning")
    loudness = integrated_lufs(path, config)
    if loudness is None:
        errors.append(f"{path.name}: loudness could not be measured")
    elif abs(loudness - config.encode.loudness_lufs) > config.encode.loudness_tolerance_lu:
        errors.append(
            f"{path.name}: loudness {loudness:.2f} LUFS is outside "
            f"{config.encode.loudness_lufs} ± {config.encode.loudness_tolerance_lu}"
        )
    errors.extend(_frames(path, config, preset, body_s, caption_y_fraction, words, skip_captions))
    return errors


def _fps(value: str | None) -> float:
    if not value or "/" not in value:
        return float(value or 0)
    num, den = value.split("/", 1)
    denom = float(den)
    return float(num) / denom if denom else 0.0


def _frames(
    path: Path,
    config: AppConfig,
    preset: PlatformPreset,
    body_s: float,
    caption_y_fraction: float | None = None,
    words: list | None = None,
    skip_captions: bool = False,
) -> list[str]:
    errors: list[str] = []
    y_fraction = config.captions.y_fraction if caption_y_fraction is None else caption_y_fraction
    y = int(config.encode.height * y_fraction)
    band = 160
    y0 = max(0, y - band // 2)
    checked = 0
    for fraction in config.encode.caption_sample_fractions:
        if skip_captions:
            break
        timestamp = max(0.1, body_s * fraction)
        if words and not _caption_due(words, timestamp):
            continue
        checked += 1
        frame = path.parent / f".{path.stem}_{fraction:.2f}.png"
        run_ffmpeg(config, ["-ss", f"{timestamp:.3f}", "-i", str(path), "-frames:v", "1", str(frame)])
        bright = _bright_count(frame, y0, band, preset.safe_left, preset.safe_right, config)
        frame.unlink(missing_ok=True)
        if bright < config.encode.caption_bright_min_pixels:
            errors.append(f"{path.name}: captions not visible around {timestamp:.2f}s")
            break
    if words and checked == 0 and words:
        errors.append(f"{path.name}: captions were never on screen at a sampled moment")
    head = path.parent / f".{path.stem}_head.png"
    tail = path.parent / f".{path.stem}_tail.png"
    run_ffmpeg(config, ["-ss", "0", "-i", str(path), "-frames:v", "1", str(head)])
    run_ffmpeg(config, ["-sseof", "-0.05", "-i", str(path), "-frames:v", "1", str(tail)])
    for label, frame in (("start", head), ("end", tail)):
        luma = _mean_luma(frame)
        frame.unlink(missing_ok=True)
        if luma < config.encode.black_luma_max:
            errors.append(f"{path.name}: {label} frame looks black (luma {luma:.1f})")
    return errors


def _caption_due(words: list, timestamp: float) -> bool:
    """A caption should be visible when a spoken word covers this moment."""
    for word in words:
        start = float(getattr(word, "start", 0.0))
        end = float(getattr(word, "end", start))
        if start - 0.05 <= timestamp <= end + 0.15:
            return True
    return False


def _bright_count(path: Path, y0: int, band: int, left: int, right: int, config: AppConfig) -> int:
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        return 0
    height, width = image.shape[:2]
    x0 = min(left, width - 1)
    x1 = max(x0 + 1, width - right)
    y1 = min(height, y0 + band)
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return 0
    luma = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return int((luma >= config.encode.caption_bright_luma).sum())


def _mean_luma(path: Path) -> float:
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        return 0.0
    return float(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).mean())
