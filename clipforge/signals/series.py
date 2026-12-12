"""Robust-z normalization and resampling onto the pipeline rate."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import median_filter

from clipforge.core.models import TimeSeries


def robust_z(values: np.ndarray, window: int, mad_scale: float, epsilon: float) -> np.ndarray:
    """Rolling median/MAD z-score. A quiet VOD and a loud one land on the same scale."""
    data = np.asarray(values, dtype=np.float64)
    if data.size == 0:
        return data
    size = int(window)
    if size % 2 == 0:
        size += 1
    size = max(3, min(size, data.size if data.size % 2 else data.size - 1))
    if data.size < 3 or size < 3:
        med = float(np.median(data))
        mad = float(np.median(np.abs(data - med)))
        return (data - med) / (mad_scale * max(mad, epsilon))
    med = median_filter(data, size=size, mode="nearest")
    mad = median_filter(np.abs(data - med), size=size, mode="nearest")
    return (data - med) / (mad_scale * np.maximum(mad, epsilon))


def hold_resample(values: np.ndarray, count: int) -> np.ndarray:
    """Stretch or shrink a series to count samples by holding nearest values."""
    data = np.asarray(values, dtype=np.float64)
    if count <= 0:
        return np.zeros(0, dtype=np.float64)
    if data.size == 0:
        return np.zeros(count, dtype=np.float64)
    if data.size == 1:
        return np.full(count, float(data[0]))
    positions = np.linspace(0, data.size - 1, count)
    left = np.floor(positions).astype(int)
    return data[np.clip(left, 0, data.size - 1)]


def samples_for(duration_s: float, hz: float) -> int:
    """Number of samples covering duration at hz, at least one when duration is positive."""
    if duration_s <= 0:
        return 0
    return max(1, int(round(duration_s * hz)))


def to_series(name: str, values: np.ndarray, hz: float, t0: float = 0) -> TimeSeries:
    """Pack a numpy series into the JSON model."""
    return TimeSeries(name=name, sample_rate_hz=hz, t0=t0, values=[float(v) for v in values])


def as_array(series: TimeSeries) -> np.ndarray:
    """Unpack a series."""
    return np.asarray(series.values, dtype=np.float64)
