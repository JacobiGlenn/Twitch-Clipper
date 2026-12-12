"""Weighted fusion and the combo bonus when two families spike together."""

from __future__ import annotations

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.signals.series import as_array, robust_z


def fuse(series: dict[str, np.ndarray], config: AppConfig) -> np.ndarray:
    """S(t) = sum of weights times robust-z series, plus a combo bonus."""
    hz = config.sample_rate_hz
    length = max((values.size for values in series.values()), default=0)
    if length == 0:
        return np.zeros(0)
    window = int(round(config.signals.baseline_window_s * hz))
    weights = config.signals.weights
    score = np.zeros(length, dtype=np.float64)
    z_map: dict[str, np.ndarray] = {}
    for name, values in series.items():
        weight = float(getattr(weights, name, 0) or 0)
        aligned = values
        if aligned.size < length:
            aligned = np.pad(aligned, (0, length - aligned.size))
        elif aligned.size > length:
            aligned = aligned[:length]
        z_values = robust_z(aligned, window, config.signals.mad_scale, config.signals.mad_epsilon)
        z_map[name] = z_values
        if weight:
            score += weight * z_values
    score += _combo(z_map, config)
    return score


def _combo(z_map: dict[str, np.ndarray], config: AppConfig) -> np.ndarray:
    families = {
        "audio": _max_family(z_map, ["audio_loudness", "audio_onset", "audio_shout"]),
        "chat": _max_family(z_map, ["chat_rate", "chat_burst"]),
        "speech": _max_family(z_map, ["transcript_excitement", "transcript_rate"]),
    }
    present = [values for values in families.values() if values is not None]
    if not present:
        return np.zeros(0)
    length = present[0].size
    threshold = config.signals.family_z_threshold
    radius = int(round(config.signals.combo_window_s * config.sample_rate_hz))
    dilated = []
    for values in present:
        hot = values >= threshold
        if radius > 0:
            kernel = np.ones(radius * 2 + 1, dtype=np.float64)
            hot = np.convolve(hot.astype(np.float64), kernel, mode="same") > 0
        dilated.append(hot)
    hits = np.sum(np.stack(dilated), axis=0)
    bonus = np.zeros(length, dtype=np.float64)
    bonus[hits >= 2] = config.signals.combo_bonus
    return bonus


def _max_family(z_map: dict[str, np.ndarray], names: list[str]) -> np.ndarray | None:
    chosen = [z_map[name] for name in names if name in z_map]
    if not chosen:
        return None
    return np.max(np.stack(chosen), axis=0)


def combo_series(series: dict[str, np.ndarray], config: AppConfig) -> np.ndarray:
    """1 where at least two of audio, chat, and speech exceed the family threshold."""
    length = max((values.size for values in series.values()), default=0)
    if length == 0:
        return np.zeros(0)
    window = int(round(config.signals.baseline_window_s * config.sample_rate_hz))
    z_map: dict[str, np.ndarray] = {}
    for name, values in series.items():
        aligned = values[:length] if values.size >= length else np.pad(values, (0, length - values.size))
        z_map[name] = robust_z(aligned, window, config.signals.mad_scale, config.signals.mad_epsilon)
    bonus = _combo(z_map, config)
    if bonus.size == 0:
        return np.zeros(length)
    return (bonus > 0).astype(np.float64)


def combo_series(series: dict[str, np.ndarray], config: AppConfig) -> np.ndarray:
    """1 where at least two of audio, chat, and speech exceed the family threshold."""
    length = max((values.size for values in series.values()), default=0)
    if length == 0:
        return np.zeros(0)
    window = int(round(config.signals.baseline_window_s * config.sample_rate_hz))
    z_map: dict[str, np.ndarray] = {}
    for name, values in series.items():
        aligned = values[:length] if values.size >= length else np.pad(values, (0, length - values.size))
        z_map[name] = robust_z(aligned, window, config.signals.mad_scale, config.signals.mad_epsilon)
    bonus = _combo(z_map, config)
    if bonus.size == 0:
        return np.zeros(length)
    return (bonus > 0).astype(np.float64)


def pick_peaks(score: np.ndarray, config: AppConfig) -> list[float]:
    """Local maxima above peak_min_z, separated by peak_min_distance_s."""
    if score.size < 3:
        return []
    hz = config.sample_rate_hz
    min_dist = max(1, int(round(config.signals.peak_min_distance_s * hz)))
    threshold = config.signals.peak_min_z / max(config.selection.sensitivity, 1e-6)
    candidates = []
    for index in range(1, score.size - 1):
        if score[index] >= threshold and score[index] >= score[index - 1] and score[index] > score[index + 1]:
            candidates.append(index)
    candidates.sort(key=lambda index: float(score[index]), reverse=True)
    kept: list[int] = []
    for index in candidates:
        if all(abs(index - other) >= min_dist for other in kept):
            kept.append(index)
    kept.sort()
    return [index / hz for index in kept]
