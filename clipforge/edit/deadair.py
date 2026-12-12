"""Shrink long silences, but keep the pause before a laugh or a spike."""

from __future__ import annotations

import numpy as np

from clipforge.core.config import AppConfig


def silence_spans(mask: np.ndarray, hz: float, min_duration_s: float) -> list[tuple[float, float]]:
    """Contiguous silent stretches at least min_duration_s long."""
    spans: list[tuple[float, float]] = []
    start: int | None = None
    for index, flag in enumerate(mask.tolist()):
        if flag >= 0.5 and start is None:
            start = index
        elif flag < 0.5 and start is not None:
            if (index - start) / hz >= min_duration_s:
                spans.append((start / hz, index / hz))
            start = None
    if start is not None and (len(mask) - start) / hz >= min_duration_s:
        spans.append((start / hz, len(mask) / hz))
    return spans


def trim_cuts(
    window_start: float,
    window_end: float,
    spans: list[tuple[float, float]],
    protect_times: list[float],
    config: AppConfig,
) -> list[tuple[float, float]]:
    """Return source ranges to remove. A protected pause is left intact."""
    cuts: list[tuple[float, float]] = []
    keep = config.edit.silence_keep_s
    protect = config.edit.comedy_protect_s
    for start, end in spans:
        start = max(start, window_start)
        end = min(end, window_end)
        if end - start <= config.edit.silence_trim_threshold_s:
            continue
        if any(peak - protect <= end <= peak for peak in protect_times):
            continue
        cut_start = start + keep
        if end - cut_start > 0.05:
            cuts.append((cut_start, end))
    return cuts
