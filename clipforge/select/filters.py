"""Rejection filters: dead air, loading screens, music, overlap, and diversity."""

from __future__ import annotations

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.models import Candidate


def region_fraction(mask: np.ndarray | None, start: float, end: float, hz: float) -> float:
    """Mean of a 0/1 mask over a time range."""
    if mask is None or mask.size == 0 or end <= start:
        return 0.0
    left = max(0, int(start * hz))
    right = min(mask.size, max(left + 1, int(end * hz)))
    return float(np.mean(mask[left:right]))


def reject_reason(
    *,
    static_fraction: float,
    silence_fraction: float,
    speech_fraction: float,
    music_fraction: float,
    audio_z: float,
    chat_z: float,
    visual_z: float,
    config: AppConfig,
    mute_music: bool,
) -> str | None:
    """Return a short reason to drop the window, or None to keep it."""
    sel = config.selection
    if (
        static_fraction >= sel.static_max_fraction
        and audio_z <= sel.loading_audio_z_max
        and speech_fraction <= sel.loading_speech_max
    ):
        return "loading_or_menu"
    if silence_fraction >= sel.dead_air_max_fraction and speech_fraction < sel.min_speech_fraction:
        return "dead_air"
    if music_fraction > sel.max_music_fraction and not mute_music:
        return "music"
    if speech_fraction < sel.min_speech_fraction and max(chat_z, visual_z, audio_z) < config.signals.family_z_threshold:
        return "no_speech_or_signal"
    return None


def iou(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Intersection over union of two time ranges."""
    inter = max(0.0, min(a_end, b_end) - max(a_start, b_start))
    union = (a_end - a_start) + (b_end - b_start) - inter
    if union <= 0:
        return 0.0
    return inter / union


def drop_overlaps(candidates: list[Candidate], max_iou: float) -> list[Candidate]:
    """Keep the higher score when two windows overlap more than max_iou."""
    ordered = sorted(candidates, key=lambda item: item.score, reverse=True)
    kept: list[Candidate] = []
    for candidate in ordered:
        if any(iou(candidate.start, candidate.end, other.start, other.end) > max_iou for other in kept):
            continue
        kept.append(candidate)
    kept.sort(key=lambda item: item.start)
    return kept


def apply_diversity(candidates: list[Candidate], config: AppConfig) -> tuple[list[Candidate], list[Candidate]]:
    """Penalize a later clip that sits near a stronger one of the same category."""
    ordered = sorted(candidates, key=lambda item: item.score, reverse=True)
    accepted: list[Candidate] = []
    review: list[Candidate] = []
    floor = config.selection.min_score
    for candidate in ordered:
        score = candidate.score
        for prior in accepted:
            close = abs(candidate.punchline_ts - prior.punchline_ts) < config.selection.diversity_gap_s
            same = candidate.judgement.primary_category == prior.judgement.primary_category
            if close and same:
                score -= config.selection.diversity_penalty
        updated = candidate.model_copy(update={"score": score})
        if score >= floor:
            accepted.append(updated)
        elif score >= config.selection.review_floor:
            review.append(updated.model_copy(update={"review_only": True}))
    accepted.sort(key=lambda item: item.punchline_ts)
    return accepted, review
