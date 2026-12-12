"""Music-dominant stretches from the spectral music mask."""

from __future__ import annotations

import numpy as np


def music_fraction(mask: np.ndarray, start_s: float, end_s: float, hz: float) -> float:
    """Fraction of samples inside the window marked as music."""
    if end_s <= start_s or mask.size == 0:
        return 0.0
    start = max(0, int(start_s * hz))
    end = min(mask.size, int(end_s * hz))
    if end <= start:
        return 0.0
    return float(np.mean(mask[start:end]))


def music_ranges(mask: np.ndarray, hz: float) -> list[tuple[float, float]]:
    """Contiguous music stretches in seconds."""
    ranges: list[tuple[float, float]] = []
    start = None
    for index, flag in enumerate(mask.tolist()):
        if flag >= 0.5 and start is None:
            start = index
        elif flag < 0.5 and start is not None:
            ranges.append((start / hz, index / hz))
            start = None
    if start is not None:
        ranges.append((start / hz, len(mask) / hz))
    return ranges
