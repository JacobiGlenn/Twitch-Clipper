"""Chat rate, dual-window spikes, and lag versus audio energy."""

from __future__ import annotations

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.models import ChatLog


def chat_series(chat: ChatLog, duration_s: float, config: AppConfig) -> dict[str, np.ndarray]:
    """Bin chat into the pipeline sample rate."""
    count = max(1, int(round(duration_s * config.sample_rate_hz)))
    hz = config.sample_rate_hz
    rate = np.zeros(count, dtype=np.float64)
    users: list[set[str]] = [set() for _ in range(count)]
    emotes = np.zeros(count, dtype=np.float64)
    caps = np.zeros(count, dtype=np.float64)
    keywords = np.zeros(count, dtype=np.float64)
    lexicon = {token.lower() for token in config.lexicon.laughter_emotes + config.lexicon.hype_emotes}
    phrases = [phrase.lower() for phrase in config.lexicon.clip_phrases]
    for message in chat.messages:
        index = int(message.t * hz)
        if index < 0 or index >= count:
            continue
        rate[index] += 1
        users[index].add(message.user.lower())
        letters = [ch for ch in message.text if ch.isalpha()]
        if letters:
            caps[index] += sum(ch.isupper() for ch in letters) / len(letters)
        text = message.text.lower()
        emote_hits = sum(text.count(token.lower()) for token in lexicon)
        emote_hits += len(message.emotes)
        emotes[index] += emote_hits
        if any(phrase in text for phrase in phrases):
            keywords[index] += 1
    unique = np.asarray([len(bucket) for bucket in users], dtype=np.float64)
    burst = _window_mean(rate, int(round(config.chat.burst_window_s * hz)))
    sustained = _window_mean(rate, int(round(config.chat.sustained_window_s * hz)))
    return {
        "chat_rate": rate,
        "chat_burst": np.maximum(0, burst - sustained),
        "chat_unique": unique,
        "chat_emote": emotes,
        "chat_caps": caps,
        "chat_keywords": keywords,
    }


def estimate_lag(audio: np.ndarray, chat: np.ndarray, config: AppConfig) -> float:
    """Shift that best aligns chat to audio inside the configured 3–8 s band."""
    hz = config.sample_rate_hz
    best_lag = config.chat.lag_default_s
    best_corr = -1e9
    lag = config.chat.lag_min_s
    while lag <= config.chat.lag_max_s + 1e-9:
        shift = int(round(lag * hz))
        if shift <= 0 or shift >= len(audio) - 5:
            lag += config.chat.lag_step_s
            continue
        left = audio[: len(audio) - shift]
        right = chat[shift : shift + len(left)]
        n = min(len(left), len(right))
        left, right = left[:n], right[:n]
        if float(np.std(left)) < 1e-6 or float(np.std(right)) < 1e-6:
            lag += config.chat.lag_step_s
            continue
        corr = float(np.corrcoef(left, right)[0, 1])
        if np.isnan(corr):
            lag += config.chat.lag_step_s
            continue
        if corr > best_corr:
            best_corr = corr
            best_lag = float(lag)
        lag += config.chat.lag_step_s
    return best_lag


def shift_earlier(values: np.ndarray, lag_s: float, hz: float) -> np.ndarray:
    """Move a delayed chat series back so spikes line up with the event."""
    shift = int(round(lag_s * hz))
    if shift <= 0:
        return values.copy()
    out = np.zeros_like(values)
    if shift < len(values):
        out[: len(values) - shift] = values[shift:]
    return out


def _window_mean(values: np.ndarray, window: int) -> np.ndarray:
    window = max(1, window)
    kernel = np.ones(window, dtype=np.float64) / window
    return np.convolve(values, kernel, mode="same")
