"""Valorant scoring keeps a burst ahead of steady talking, and the profile shortens clips."""

from __future__ import annotations

import numpy as np

from clipforge.signals.fights import apply_game, favor_fights


def test_a_burst_outranks_talking() -> None:
    fused = np.ones(80)
    burst = np.zeros(80)
    burst[40:46] = 8
    speech = np.ones(80)
    shaped = favor_fights(fused, burst, speech)
    assert shaped[42] > shaped[10] * 2


def test_valorant_profile_does_not_pad_to_a_monologue(app_config) -> None:
    cfg = apply_game(app_config, "valorant")
    assert cfg.selection.favor_fights is True
    assert cfg.selection.clip_min_s == 8
    assert cfg.selection.lead_s == 2
    assert cfg.signals.weights.audio_burst > cfg.signals.weights.transcript_excitement
    assert cfg.scoring.weights.action > cfg.scoring.weights.standalone
    assert cfg.scoring.weights.action > cfg.scoring.weights.hook
    assert cfg.platforms["facebook_reels"].min_length_s == 8
    assert 0.70 <= cfg.captions.y_fraction < 0.76
    assert apply_game(app_config, "general").captions.y_fraction == app_config.captions.y_fraction
    plain = apply_game(app_config, "general")
    assert plain.selection.favor_fights is False
    assert plain.platforms["facebook_reels"].min_length_s == 25
