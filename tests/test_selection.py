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


def test_near_ties_can_change_order_with_the_seed() -> None:
    from clipforge.select.candidates import vary_rank

    items = [("high", 8.0), ("near", 7.7), ("low", 4.0)]
    orders = {tuple(name for name, _score in vary_rank(items, lambda item: item[1], 0.8, seed)) for seed in range(1, 40)}
    assert len(orders) > 1
    assert vary_rank(items, lambda item: item[1], 0.8, 7) == vary_rank(items, lambda item: item[1], 0.8, 7)
    assert [name for name, _score in vary_rank(items, lambda item: item[1], 0.8, 0)] == ["high", "near", "low"]


def test_start_is_not_mid_word(app_config) -> None:
    words = _words([("word", 41.6, 42.4), ("haha", 50.0, 50.4)])
    window = build_window(50.0, 120.0, words, app_config, min_len=20, max_len=60)
    assert window is not None
    start, _end = window
    assert not (41.6 < start < 42.4)
    assert 5 <= 50 - start <= 10
