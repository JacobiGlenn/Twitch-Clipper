"""Synthetic peaks land within a second, and dead stretches are not peaks."""

from __future__ import annotations

import json

import numpy as np

from clipforge.core.models import ChatLog
from clipforge.signals.audio import analyze_audio
from clipforge.signals.chat_signals import chat_series, estimate_lag, shift_earlier
from clipforge.signals.fuse import fuse, pick_peaks
from tests.media_builder import build_signal_fixture


def test_audio_and_chat_peaks(tmp_path, app_config) -> None:
    paths = build_signal_fixture(tmp_path, app_config)
    raw = analyze_audio(paths["wav"], app_config)
    duration = float(raw.pop("duration_s")[0])
    chat = ChatLog.model_validate(json.loads(paths["chat"].read_text(encoding="utf-8")))
    chat_raw = chat_series(chat, duration, app_config)
    lag = estimate_lag(raw["audio_loudness"], chat_raw["chat_rate"], app_config)
    assert abs(lag - 5.0) <= 1.0
    for name, values in chat_raw.items():
        raw[name] = shift_earlier(values, lag, app_config.sample_rate_hz)
    score = fuse(
        {
            "audio_loudness": raw["audio_loudness"],
            "audio_shout": raw["audio_shout"],
            "audio_onset": raw["audio_onset"],
            "chat_rate": raw["chat_rate"],
            "chat_burst": raw["chat_burst"],
        },
        app_config,
    )
    peaks = pick_peaks(score, app_config)
    for truth in (20.0, 70.0, 130.0):
        assert any(abs(peak - truth) <= 1.0 for peak in peaks), peaks
    for peak in peaks:
        assert not (90 <= peak <= 110)
        assert not (150 <= peak <= 170)


def test_loading_and_dead_air_masks(tmp_path, app_config) -> None:
    paths = build_signal_fixture(tmp_path, app_config)
    raw = analyze_audio(paths["wav"], app_config)
    hz = app_config.sample_rate_hz
    silence = raw["silence"]
    dead = silence[int(150 * hz) : int(170 * hz)]
    live = silence[int(20 * hz) : int(30 * hz)]
    assert float(np.mean(dead)) > 0.8
    assert float(np.mean(live)) < 0.2
