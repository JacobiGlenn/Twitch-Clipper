"""Find a stable overlay rectangle and remember it on the streamer profile."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.models import FaceRect, StreamerProfile
from clipforge.core.paths import profiles_dir, user_dir


def load_profile(login: str) -> StreamerProfile:
    """Load a profile from the user directory, then the repo, else an empty one."""
    for directory in (user_dir(".clipforge") / "profiles", profiles_dir()):
        path = directory / f"{login}.json"
        if path.is_file():
            return StreamerProfile.model_validate_json(path.read_text(encoding="utf-8"))
    return StreamerProfile(login=login)


def save_profile(profile: StreamerProfile) -> Path:
    """Write the profile into the user profiles directory."""
    directory = user_dir(".clipforge") / "profiles"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{profile.login}.json"
    path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    return path


def detect_facecam(path: Path, config: AppConfig) -> FaceRect | None:
    """Sample frames. Prefer a face that stays put, else a stable overlay box."""
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return None
    total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    samples = max(2, config.reframe.facecam_sample_frames)
    indexes = np.linspace(0, max(0, total - 1), samples).astype(int) if total else np.arange(samples)
    frames: list[np.ndarray] = []
    for index in indexes:
        capture.set(cv2.CAP_PROP_POS_FRAMES, int(index))
        ok, frame = capture.read()
        if ok:
            frames.append(frame)
    capture.release()
    if len(frames) < 2:
        return None
    face = _haar_stable(frames, config)
    if face is not None:
        return face
    return _stable_overlay(frames, config)


def _haar_stable(frames: list[np.ndarray], config: AppConfig) -> FaceRect | None:
    import cv2

    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    if not Path(cascade_path).is_file():
        return None
    cascade = cv2.CascadeClassifier(cascade_path)
    boxes: list[tuple[int, int, int, int]] = []
    for frame in frames:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        found = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4)
        for x, y, w, h in found:
            boxes.append((int(x), int(y), int(w), int(h)))
    if len(boxes) < max(2, len(frames) // 2):
        return None
    xs, ys, ws, hs = zip(*boxes, strict=True)
    if float(np.std(xs)) > 40 or float(np.std(ys)) > 40:
        return None
    return FaceRect(x=int(np.median(xs)), y=int(np.median(ys)), w=int(np.median(ws)), h=int(np.median(hs)))


def _stable_overlay(frames: list[np.ndarray], config: AppConfig) -> FaceRect | None:
    import cv2

    small = [cv2.resize(frame, (160, 90)) for frame in frames]
    stack = np.stack(small).astype(np.float32)
    variance = stack.var(axis=0).mean(axis=2)
    quiet = variance < float(np.percentile(variance, 25))
    height, width = quiet.shape
    visited = np.zeros_like(quiet, dtype=bool)
    best: tuple[int, int, int, int] | None = None
    best_area = 0
    frame_area = height * width
    for y in range(height):
        for x in range(width):
            if visited[y, x] or not quiet[y, x]:
                continue
            rect = _flood(quiet, visited, x, y)
            area = rect[2] * rect[3]
            fraction = area / frame_area
            if config.reframe.facecam_min_area_fraction <= fraction <= config.reframe.facecam_max_area_fraction and area > best_area:
                best = rect
                best_area = area
    if best is None:
        return None
    scale_x = frames[0].shape[1] / width
    scale_y = frames[0].shape[0] / height
    return FaceRect(
        x=int(best[0] * scale_x),
        y=int(best[1] * scale_y),
        w=max(2, int(best[2] * scale_x)),
        h=max(2, int(best[3] * scale_y)),
    )


def _flood(mask: np.ndarray, visited: np.ndarray, x: int, y: int) -> tuple[int, int, int, int]:
    height, width = mask.shape
    stack = [(x, y)]
    min_x = max_x = x
    min_y = max_y = y
    while stack:
        cx, cy = stack.pop()
        if cx < 0 or cy < 0 or cx >= width or cy >= height or visited[cy, cx] or not mask[cy, cx]:
            continue
        visited[cy, cx] = True
        min_x, max_x = min(min_x, cx), max(max_x, cx)
        min_y, max_y = min(min_y, cy), max(max_y, cy)
        stack.extend(((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)))
    return min_x, min_y, max_x - min_x + 1, max_y - min_y + 1
