"""Heuristic virality score. Used when the LLM is off and when the LLM reply is unusable."""

from __future__ import annotations

import math

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.models import Virality


def score_window(
    start: float,
    end: float,
    punchline: float,
    features: dict[str, np.ndarray],
    config: AppConfig,
    *,
    speech_fraction: float,
    silence_fraction: float,
    music_fraction: float,
    combo: bool,
) -> Virality:
    """Map measurable features onto the 1–10 rubric."""
    hz = config.sample_rate_hz
    hook_end = start + config.selection.hook_window_s
    hook_audio = _squash(_peak(features.get("audio_loudness"), start, hook_end, hz))
    hook_speech = _region_mean(features.get("speech_energy"), start, hook_end, hz)
    hook = _clip01(0.55 * max(hook_speech, 1.0 if speech_fraction > 0.15 else 0.0) + 0.45 * hook_audio)
    payoff = _squash(_peak(features.get("audio_loudness"), punchline - 1.0, punchline + config.selection.payoff_max_s, hz))
    emotion_parts = [
        _squash(_peak(features.get(name), start, end, hz))
        for name in ("audio_shout", "chat_rate", "transcript_excitement")
        if name in features
    ]
    emotion = float(np.mean(emotion_parts)) if emotion_parts else payoff
    standalone = _clip01(speech_fraction / max(config.selection.min_speech_fraction, 1e-6))
    rewatch = _clip01(0.6 * emotion + (0.4 if combo else 0.0))
    technical = _clip01(1 - silence_fraction - music_fraction)
    burst = _squash(_peak(features.get("audio_burst"), start, end, hz))
    motion = _squash(_peak(features.get("visual_motion"), start, end, hz))
    action = _clip01(max(burst, 0.65 * motion, 0.55 * payoff if burst >= config.scoring.action_burst_floor else 0.0))
    parts = {
        "hook": hook,
        "payoff": payoff,
        "emotion": emotion,
        "standalone": standalone,
        "rewatch": rewatch,
        "technical": technical,
        "action": action,
    }
    weights = config.scoring.weights
    total = sum(getattr(weights, name, 0.0) * value for name, value in parts.items())
    if action < config.scoring.action_burst_floor and speech_fraction >= max(config.selection.min_speech_fraction, 0.2):
        total *= config.scoring.commentary_only_scale
    score = 1 + 9 * _clip01(total)
    ranked = sorted(parts.items(), key=lambda item: item[1], reverse=True)
    reasons = [_reason(name, value) for name, value in ranked if value >= 0.45][:4]
    if len(reasons) < 2:
        reasons = [_reason(name, value) for name, value in ranked[:2]]
    weakest = min(parts.items(), key=lambda item: item[1])[0]
    return Virality(
        score=round(score, 2),
        reasons=reasons[:4],
        biggest_retention_risk=_risk(weakest),
        confidence="heuristic",
    )


def _peak(values: np.ndarray | None, start: float, end: float, hz: float) -> float:
    if values is None or values.size == 0 or end <= start:
        return 0.0
    left = max(0, int(start * hz))
    right = min(values.size, max(left + 1, int(end * hz)))
    return float(np.max(values[left:right]))


def _region_mean(values: np.ndarray | None, start: float, end: float, hz: float) -> float:
    if values is None or values.size == 0 or end <= start:
        return 0.0
    left = max(0, int(start * hz))
    right = min(values.size, max(left + 1, int(end * hz)))
    return float(np.mean(values[left:right]))


def _squash(value: float) -> float:
    return _clip01(math.tanh(max(0.0, value) / 2.5))


def _clip01(value: float) -> float:
    return float(max(0.0, min(1.0, value)))


def _reason(name: str, value: float) -> str:
    text = {
        "hook": "The opening seconds give a cold viewer something to hold onto.",
        "payoff": "The punchline lands on a clear energy peak.",
        "emotion": "Audio, chat, or speech energy spikes with the moment.",
        "standalone": "There is enough speech for the moment to stand alone.",
        "rewatch": "More than one signal agrees, which helps a rewatch.",
        "technical": "The window is mostly free of dead air and music.",
        "action": "Gunfire or on-screen motion marks a fight, not just talking.",
    }[name]
    if value < 0.45:
        return text.replace("lands", "only partly lands").replace("enough", "limited")
    return text


def _risk(name: str) -> str:
    return {
        "hook": "The first seconds may not stop a scroll.",
        "payoff": "The punchline may feel soft without the stream's context.",
        "emotion": "The energy peak is mild, so people may swipe early.",
        "standalone": "A cold viewer may miss who or what this is about.",
        "rewatch": "There is little reason to replay or share it.",
        "technical": "Dead air or a noisy stretch may make people leave.",
        "action": "The window is mostly talk, so a fight clip may beat it.",
    }[name]
