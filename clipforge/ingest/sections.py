"""Merge padded download windows so overlapping ranges are fetched once."""

from __future__ import annotations


def plan_sections(
    windows: list[tuple[float, float]],
    *,
    pad_s: float,
    duration_s: float,
    merge_gap_s: float,
) -> list[tuple[float, float]]:
    """Pad each window, clamp to the VOD, and merge ranges that touch or overlap."""
    padded: list[tuple[float, float]] = []
    for start, end in windows:
        left = max(0.0, start - pad_s)
        right = end + pad_s
        if duration_s > 0:
            right = min(duration_s, right)
        if right - left > 0.05:
            padded.append((left, right))
    if not padded:
        return []
    padded.sort()
    merged: list[tuple[float, float]] = [padded[0]]
    for start, end in padded[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + merge_gap_s:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def format_ytdlp_section(start_s: float, end_s: float) -> str:
    """yt-dlp time-range section. The star marks a timestamp, not a chapter."""

    def stamp(seconds: float) -> str:
        total = max(0, int(seconds))
        hours, rem = divmod(total, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    return f"*{stamp(start_s)}-{stamp(end_s)}"


def format_td_time(seconds: float) -> str:
    """TwitchDownloaderCLI duration. Bare numbers are rejected; use a seconds suffix."""
    return f"{max(0.0, seconds):.3f}s"
