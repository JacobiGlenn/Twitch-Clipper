"""Windows start before the punchline and never mid-word."""

from __future__ import annotations

from clipforge.core.models import WordToken
from clipforge.select.boundaries import build_window


def _words(spans: list[tuple[str, float, float]]) -> list[WordToken]:
    return [WordToken(text=text, start=start, end=end, index=index) for index, (text, start, end) in enumerate(spans)]


def test_lead_snaps_to_sentence(app_config) -> None:
    words = _words([("setup", 30.0, 30.4), ("ready.", 31.6, 32.0), ("then", 33.0, 33.4), ("haha", 40.0, 40.4)])
    window = build_window(40.0, 120.0, words, app_config, min_len=20, max_len=60)
    assert window is not None
    start, end = window
    assert 5 <= 40 - start <= 10
    assert abs(start - 32.0) < 0.05
    assert end - start >= 20


def test_start_is_not_mid_word(app_config) -> None:
    words = _words([("word", 41.6, 42.4), ("haha", 50.0, 50.4)])
    window = build_window(50.0, 120.0, words, app_config, min_len=20, max_len=60)
    assert window is not None
    start, _end = window
    assert not (41.6 < start < 42.4)
    assert 5 <= 50 - start <= 10
