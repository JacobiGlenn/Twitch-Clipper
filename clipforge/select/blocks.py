"""Keep each clip inside one short stretch of the VOD, and skip moments already saved."""

from __future__ import annotations

import json
from pathlib import Path

from clipforge.core.models import Candidate
from clipforge.core.paths import cache_dir, user_dir


def fit_block(
    start: float,
    end: float,
    punch: float,
    spans: list[tuple[float, float, float]],
    max_block_s: float,
    min_len: float,
) -> tuple[float, float] | None:
    """Clamp a window to the joined span that holds the punchline.

    A clip never crosses a join, and never covers more than max_block_s.
    """
    if spans:
        bounds = None
        for _vod_start, local, length in spans:
            if local - 0.05 <= punch <= local + length + 0.05:
                bounds = (local, local + length)
                break
        if bounds is None:
            return None
        low, high = bounds
    else:
        low, high = 0.0, start + max(max_block_s, end - start) + 1.0
        if end > start:
            high = max(high, end)
    start = max(start, low)
    end = min(end, high)
    if end - start > max_block_s:
        half = max_block_s / 2
        start = max(low, punch - half)
        end = min(high, start + max_block_s)
        start = max(low, end - max_block_s)
    if end - start < min_len:
        need = min_len - (end - start)
        start = max(low, start - need / 2)
        end = min(high, start + min_len)
        start = max(low, end - min_len)
    if punch < start - 0.05 or punch > end + 0.05:
        return None
    if end - start < min(min_len, high - low) - 0.05:
        return None
    if end - start < 1:
        return None
    return start, end


def overlaps(start: float, end: float, used: list[tuple[float, float]], slack_s: float = 8) -> bool:
    """True when this VOD range covers a moment that is already saved."""
    for used_start, used_end in used:
        if start < used_end + slack_s and end > used_start - slack_s:
            return True
    return False


def _used_path(dirname: str, vod_id: str) -> Path:
    safe = "".join(ch if ch.isalnum() else "_" for ch in vod_id) or "vod"
    folder = user_dir(dirname) / "used"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{safe}.json"


def used_ranges(dirname: str, vod_id: str) -> list[tuple[float, float]]:
    """Ranges whose finished mp4 is still in the clip folder."""
    ranges: list[tuple[float, float]] = []
    path = _used_path(dirname, vod_id)
    if path.is_file():
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            rows = []
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                saved = Path(str(row.get("file") or ""))
                if saved.is_file():
                    ranges.append((float(row["start"]), float(row["end"])))
    jobs = cache_dir(dirname) / "jobs"
    if jobs.is_dir():
        for meta in jobs.rglob("*.json"):
            try:
                payload = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict) or payload.get("vod_id") != vod_id:
                continue
            if "source_start_s" not in payload:
                continue
            files = payload.get("files") or {}
            mp4 = Path(str(files.get("mp4") or ""))
            if mp4.is_file():
                ranges.append((float(payload["source_start_s"]), float(payload.get("source_end_s") or payload["source_start_s"])))
    return ranges


def remember_clip(dirname: str, vod_id: str, start: float, end: float, mp4: Path) -> None:
    """Record a finished clip so the next run can skip this moment."""
    path = _used_path(dirname, vod_id)
    rows: list[dict] = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            loaded = []
        if isinstance(loaded, list):
            rows = [row for row in loaded if isinstance(row, dict)]
    rows.append({"start": start, "end": end, "file": str(mp4)})
    path.write_text(json.dumps(rows), encoding="utf-8")


def fill_to_count(
    kept: list[Candidate],
    review: list[Candidate],
    want: int,
    *,
    overlaps_used,
    overlaps_kept,
) -> list[Candidate]:
    """Promote the next-best review windows until the requested count is met."""
    if want <= 0 or len(kept) >= want:
        return kept
    filled = list(kept)
    for candidate in sorted(
        review,
        key=lambda item: (item.kill_count, item.hud_score, item.action_score, item.score),
        reverse=True,
    ):
        if len(filled) >= want:
            break
        if overlaps_used(candidate) or overlaps_kept(candidate, filled):
            continue
        filled.append(candidate.model_copy(update={"review_only": False}))
    return filled


def bind_candidates(
    items: list[Candidate],
    spans: list[tuple[float, float, float]],
    max_block_s: float,
    min_len: float,
) -> list[Candidate]:
    """Drop or shrink windows that would leave their own VOD block."""
    bound: list[Candidate] = []
    for item in items:
        fitted = fit_block(item.start, item.end, item.punchline_ts, spans, max_block_s, min_len)
        if fitted is None:
            continue
        start, end = fitted
        bound.append(item.model_copy(update={"start": start, "end": end}))
    return bound
