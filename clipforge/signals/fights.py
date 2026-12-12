"""Prefer a gunfight over a stretch of talking.

Medal and Outplayed read the game's own kill events. A VOD does not include that
feed, so a fight here is a short impulsive sound: shots, an ability, a spike.
Steady comms stay quiet in the score. The window after the fight is where the
reaction lands.
"""

from __future__ import annotations

import numpy as np

from clipforge.core.config import AppConfig


def favor_fights(fused: np.ndarray, burst: np.ndarray, speech: np.ndarray | None) -> np.ndarray:
    """Turn the fused score down where the sound is loud but not a burst."""
    if fused.size == 0 or burst.size == 0:
        return fused
    length = min(fused.size, burst.size)
    score = fused[:length].astype(np.float64, copy=True)
    impulse = burst[:length]
    scale = float(np.percentile(impulse, 90))
    gate = np.clip(impulse / max(scale, 1e-6), 0.0, 1.5)
    score *= 0.15 + 0.85 * np.clip(gate, 0.0, 1.0)
    if speech is not None and speech.size >= length:
        talking = (speech[:length] > 0.6) & (gate < 0.3)
        score[talking] *= 0.3
    if fused.size == length:
        return score
    padded = np.zeros_like(fused)
    padded[:length] = score
    return padded


def apply_game(config: AppConfig, name: str | None) -> AppConfig:
    """Copy config and apply a game profile. Unknown names leave the copy unchanged."""
    cfg = config.model_copy(deep=True)
    profile = cfg.games.get(name or "")
    if profile is None:
        return cfg
    profile = cfg.games[name or ""]
    selection = cfg.selection
    for field in (
        "clip_min_s",
        "clip_max_s",
        "lead_s",
        "lead_min_s",
        "lead_max_s",
        "payoff_tail_s",
        "payoff_min_s",
        "payoff_max_s",
        "min_speech_fraction",
        "transcript_pad_s",
        "max_transcript_spans",
    ):
        value = getattr(profile, field)
        if value is not None:
            setattr(selection, field, value)
    selection.favor_fights = profile.favor_fights
    if profile.weights:
        weights = cfg.signals.weights.model_dump()
        weights.update({key: value for key, value in profile.weights.items() if key in weights})
        cfg.signals.weights = type(cfg.signals.weights).model_validate(weights)
    if profile.scoring_weights:
        scored = cfg.scoring.weights.model_dump()
        scored.update({key: value for key, value in profile.scoring_weights.items() if key in scored})
        cfg.scoring.weights = type(cfg.scoring.weights).model_validate(scored)
    if profile.platform_min_s is not None or profile.platform_max_s is not None:
        for preset in cfg.platforms.values():
            if profile.platform_min_s is not None:
                preset.min_length_s = min(preset.min_length_s, profile.platform_min_s)
            if profile.platform_max_s is not None:
                preset.max_length_s = min(preset.max_length_s, profile.platform_max_s)
    if profile.hook_fallback:
        cfg.hook.fallback = profile.hook_fallback
    if profile.caption_y_fraction is not None:
        cfg.captions.y_fraction = profile.caption_y_fraction
    return cfg


def strongest_spans(peaks: list[float], score: np.ndarray, hz: float, limit: int, pad_s: float, duration_s: float) -> list[tuple[float, float]]:
    """Keep the loudest few peaks and merge the padded ranges so Whisper is not run on the whole VOD."""
    if not peaks:
        return []
    ranked = sorted(peaks, key=lambda peak: float(score[min(score.size - 1, int(peak * hz))]) if score.size else 0, reverse=True)
    chosen = sorted(ranked[: max(1, limit)])
    spans = [(max(0.0, peak - pad_s), min(duration_s, peak + pad_s)) for peak in chosen]
    spans.sort()
    merged: list[tuple[float, float]] = [spans[0]]
    for start, end in spans[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged
