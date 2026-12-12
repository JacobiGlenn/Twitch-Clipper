"""Read the Valorant kill feed and the red dots on the minimap.

Both corners are checked, so a feed on the left and a map on the right still
count if the layout is flipped. A stack of kill-feed rows, or two or three red
dots, marks a fight. The watched name is a bonus when it shows up in the feed.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from clipforge.core.config import AppConfig, HudConfig
from clipforge.core.ffmpeg import run_ffmpeg_bytes
from clipforge.core.logging import log_event, logger

_CROP_W = 160
_CROP_H = 120


@dataclass(frozen=True)
class HudReading:
    """Kill-feed reading for one clip or minute sample."""

    score: float
    kill_count: int
    peak_skulls: int
    peak_rows: int


def count_skulls(image: np.ndarray) -> int:
    """Count compact bright marks in the kill feed. Valorant shows a skull on a kill."""
    import cv2

    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    bright = (gray > 190).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(bright, connectivity=8)
    skulls = 0
    for index in range(1, count):
        _x, _y, width, height, area = stats[index]
        if 6 <= width <= 28 and 6 <= height <= 28 and 20 <= area <= 280:
            skulls += 1
    return skulls


def count_text_rows(image: np.ndarray) -> int:
    """Count bright horizontal bands. A busy kill feed has several at once."""
    import cv2

    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    bright = gray > 175
    density = bright.mean(axis=1)
    runs = 0
    height = 0
    for hot in density > 0.06:
        if hot:
            height += 1
            continue
        if height >= 2:
            runs += 1
        height = 0
    if height >= 2:
        runs += 1
    return runs


def count_red_dots(image: np.ndarray, *, area_min: float, area_max: float) -> int:
    """Count filled red marks. Enemy dots on the minimap are round and solid."""
    import cv2

    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    low = cv2.inRange(hsv, (0, 140, 90), (12, 255, 255))
    high = cv2.inRange(hsv, (168, 140, 90), (180, 255, 255))
    mask = cv2.bitwise_or(low, high)
    contours, _hierarchy = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    frame_area = max(1, image.shape[0] * image.shape[1])
    found = 0
    for contour in contours:
        area = float(cv2.contourArea(contour))
        fraction = area / frame_area
        if fraction < area_min or fraction > area_max:
            continue
        _x, _y, width, height = cv2.boundingRect(contour)
        if width < 2 or height < 2:
            continue
        ratio = width / height
        if 0.55 <= ratio <= 1.8:
            found += 1
    return found


def watch_names(*raw: str | None) -> list[str]:
    """Unique names, first occurrence wins. Empty strings are dropped."""
    names: list[str] = []
    for item in raw:
        text = (item or "").strip()
        if text and text.lower() not in {name.lower() for name in names}:
            names.append(text)
    return names


def name_in_image(image: np.ndarray, name: str) -> bool:
    """True when Tesseract reads the watched name. Missing Tesseract is a miss, not an error."""
    if not name:
        return False
    return _name_hit(_ocr_text(image), name)


def _ocr_text(image: np.ndarray) -> str:
    if shutil.which("tesseract") is None:
        return ""
    import cv2

    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        return ""
    try:
        proc = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "6"],
            input=encoded.tobytes(),
            capture_output=True,
            check=False,
            timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.decode("utf-8", "ignore").lower()


def _name_hit(text: str, name: str) -> bool:
    import difflib

    wanted = name.lower().strip()
    if not wanted:
        return False
    if wanted in text:
        return True
    for word in text.replace("|", " ").split():
        token = "".join(ch for ch in word if ch.isalnum())
        if len(token) < 4:
            continue
        if difflib.SequenceMatcher(None, wanted, token).ratio() >= 0.8:
            return True
    return False


def read_hud_clip(
    path: Path,
    hud: HudConfig,
    watch_name: str,
    config: AppConfig,
    *,
    start_s: float = 0,
    end_s: float | None = None,
    names: list[str] | None = None,
) -> HudReading:
    """Read skulls, kill-feed rows, and a fight score across the sampled frames."""
    wanted = watch_names(*(names if names is not None else [watch_name]))
    try:
        raw = _read_corners(path, hud, config, start_s=start_s, end_s=end_s)
    except Exception:
        log_event(logger(), "hud_read_failed", path=path.name)
        return HudReading(0.0, 0, 0, 0)
    best = 0.0
    best_feed: np.ndarray | None = None
    busiest = -1
    peak_skulls = 0
    peak_rows = 0
    kill_count = 0
    previous_skulls = 0
    named = False
    frame_bytes = _CROP_W * 2 * _CROP_H * 3
    for offset in range(0, len(raw) - frame_bytes + 1, frame_bytes):
        frame = np.frombuffer(raw[offset : offset + frame_bytes], dtype=np.uint8).reshape(_CROP_H, _CROP_W * 2, 3)
        left = frame[:, :_CROP_W]
        right = frame[:, _CROP_W:]
        left_rows = count_text_rows(left)
        right_rows = count_text_rows(right)
        rows = max(left_rows, right_rows)
        reds = max(
            count_red_dots(left, area_min=hud.red_area_min, area_max=hud.red_area_max),
            count_red_dots(right, area_min=hud.red_area_min, area_max=hud.red_area_max),
        )
        skulls = max(count_skulls(left), count_skulls(right))
        if skulls > previous_skulls:
            kill_count += skulls - previous_skulls
        previous_skulls = skulls
        peak_skulls = max(peak_skulls, skulls)
        peak_rows = max(peak_rows, rows)
        score = 0.0
        if rows >= hud.kill_rows_min:
            score += float(rows)
        if skulls >= hud.skull_min:
            score += float(skulls) * hud.skull_bonus
        if reds >= hud.red_dots_min:
            score += float(reds) * 1.5
        if score > best:
            best = score
        if rows > busiest:
            busiest = rows
            best_feed = left if left_rows >= right_rows else right
    best += float(kill_count) * hud.kill_event_bonus
    if peak_skulls >= 2 or peak_rows >= 3:
        best += hud.multi_kill_bonus
    if peak_skulls >= 5 or peak_rows >= 5:
        best += hud.ace_bonus
    if best_feed is not None and wanted:
        text = _ocr_text(np.ascontiguousarray(best_feed))
        if any(_name_hit(text, item) for item in wanted):
            named = True
            best += hud.name_bonus
            log_event(logger(), "hud_name", matched=True)
    if named and (peak_skulls >= 1 or peak_rows >= hud.kill_rows_min):
        best += hud.clutch_bonus
    return HudReading(best, kill_count, peak_skulls, peak_rows)


def score_hud_clip(
    path: Path,
    hud: HudConfig,
    watch_name: str,
    config: AppConfig,
    *,
    start_s: float = 0,
    end_s: float | None = None,
    names: list[str] | None = None,
) -> float:
    """Highest fight score in the clip. Rows, skulls, kill count, then the name bonus."""
    return read_hud_clip(
        path, hud, watch_name, config, start_s=start_s, end_s=end_s, names=names
    ).score


def _read_corners(path: Path, hud: HudConfig, config: AppConfig, *, start_s: float, end_s: float | None) -> bytes:
    kill = hud.kill_feed
    mini = hud.minimap
    step = max(0.25, hud.sample_s)
    video_filter = (
        f"split[a][b];"
        f"[a]crop=iw*{kill.w}:ih*{kill.h}:iw*{kill.x}:ih*{kill.y},scale={_CROP_W}:{_CROP_H}[k];"
        f"[b]crop=iw*{mini.w}:ih*{mini.h}:iw*{mini.x}:ih*{mini.y},scale={_CROP_W}:{_CROP_H}[m];"
        f"[k][m]hstack,fps={1 / step:.4f},format=bgr24"
    )
    args = ["-ss", f"{max(0.0, start_s):.3f}"]
    if end_s is not None and end_s > start_s:
        args.extend(["-to", f"{end_s:.3f}"])
    args.extend(["-i", str(path), "-an", "-vf", video_filter, "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"])
    return run_ffmpeg_bytes(config, args, timeout=120)
