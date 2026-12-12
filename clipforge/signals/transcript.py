"""Transcript-derived series: excitement, questions, and speaking rate."""

from __future__ import annotations

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.models import Transcript


def transcript_series(transcript: Transcript, duration_s: float, config: AppConfig) -> dict[str, np.ndarray]:
    """Bin words onto the pipeline rate."""
    count = max(1, int(round(duration_s * config.sample_rate_hz)))
    hz = config.sample_rate_hz
    excitement = np.zeros(count, dtype=np.float64)
    rate = np.zeros(count, dtype=np.float64)
    questions = np.zeros(count, dtype=np.float64)
    tokens = {word.lower() for word in config.lexicon.laughter_tokens + config.lexicon.exclamation_tokens}
    for word in transcript.words:
        index = int(word.start * hz)
        if index < 0 or index >= count:
            continue
        text = word.text.lower().strip()
        rate[index] += 1
        if text.endswith("?") or "?" in text:
            questions[index] += 1
        if any(token in text for token in tokens) or text.endswith("!"):
            excitement[index] += 1
    return {"transcript_excitement": excitement, "transcript_rate": rate, "transcript_questions": questions}


def speech_mask_from_words(transcript: Transcript, duration_s: float, hz: float) -> np.ndarray:
    """1 where a word is active."""
    count = max(1, int(round(duration_s * hz)))
    mask = np.zeros(count, dtype=np.float64)
    for word in transcript.words:
        start = max(0, int(word.start * hz))
        end = min(count, int(np.ceil(word.end * hz)))
        mask[start:end] = 1
    return mask
