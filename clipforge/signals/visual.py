"""Motion energy, static stretches, and ffmpeg scdet scene cuts."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.logging import log_event, logger


def visual_series(path: Path, duration_s: float, config: AppConfig, progress=None) -> dict[str, np.ndarray]:
    """Downscaled frame-difference motion plus scene-cut impulses."""
    motion, static = _motion(path, duration_s, config, progress=progress)
    cuts = scene_cuts(path, duration_s, config)
    if progress is not None:
        progress(1.0)
    return {"visual_motion": motion, "visual_static": static, "visual_cut": cuts}


def _motion(path: Path, duration_s: float, config: AppConfig, progress=None) -> tuple[np.ndarray, np.ndarray]:
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        count = max(1, int(round(duration_s * config.sample_rate_hz)))
        return np.zeros(count), np.zeros(count)
    fps = capture.get(cv2.CAP_PROP_FPS) or config.signals.visual_sample_hz
    step = max(1, int(round(fps / config.signals.visual_sample_hz)))
    width = config.signals.visual_proxy_width
    total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    prev = None
    values: list[float] = []
    index = 0
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        if index % step == 0:
            small = cv2.resize(frame, (width, max(1, int(width * frame.shape[0] / frame.shape[1]))))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
            values.append(0.0 if prev is None else float(np.mean(np.abs(gray - prev))))
            prev = gray
            if progress is not None and total > 0 and index % (step * 8) == 0:
                progress(min(0.95, index / total))
        index += 1
    capture.release()
    sampled = np.asarray(values, dtype=np.float64) if values else np.zeros(1)
    target = max(1, int(round(duration_s * config.sample_rate_hz)))
    from clipforge.signals.series import hold_resample

    motion = hold_resample(sampled, target)
    static = (motion < config.signals.static_motion_max).astype(np.float64)
    return motion, static


def scene_cuts(path: Path, duration_s: float, config: AppConfig) -> np.ndarray:
    """Parse lavfi.scd.score from ffmpeg scdet. Missing data yields an empty series."""
    count = max(1, int(round(duration_s * config.sample_rate_hz)))
    series = np.zeros(count, dtype=np.float64)
    meta = path.parent / f"{path.stem}_scdet.txt"
    try:
        run_ffmpeg(
            config,
            [
                "-i",
                str(path),
                "-filter:v",
                f"scdet=threshold={config.signals.scene_cut_threshold},metadata=print:file={meta}",
                "-an",
                "-f",
                "null",
                "-",
            ],
        )
    except Exception:
        log_event(logger(), "scdet_failed", path=path.name)
        return series
    if not meta.is_file():
        return series
    time_s = 0.0
    score = 0.0
    for line in meta.read_text(encoding="utf-8", errors="replace").splitlines():
        if "pts_time:" in line:
            try:
                time_s = float(line.split("pts_time:")[-1].strip())
            except ValueError:
                time_s = 0.0
        if "lavfi.scd.score" in line:
            try:
                score = float(line.split("=")[-1])
            except ValueError:
                score = 0.0
            if score >= config.signals.scene_cut_threshold:
                index = int(time_s * config.sample_rate_hz)
                if 0 <= index < count:
                    series[index] = 1.0
    return series
