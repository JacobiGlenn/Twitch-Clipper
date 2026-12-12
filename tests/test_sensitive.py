"""Placeholder tokens are masked, cut, or dropped, and never written to the log."""

from __future__ import annotations

import logging

from clipforge.core.logging import configure_logging
from clipforge.core.models import WordToken
from clipforge.edit.sensitive import find_flags, mask_words, resolve_action


def _word(text: str, start: float, index: int = 0) -> WordToken:
    return WordToken(text=text, start=start, end=start + 0.3, index=index)


def test_tiers_and_log_redaction(app_config, caplog) -> None:
    configure_logging(terms=["badword1", "badword2", "badword3"])
    words = [
        _word("hello", 1.0, 0),
        _word("badword2", 2.0, 1),
        _word("b4dw0rd1", 10.0, 2),
        _word("badword3", 12.0, 3),
    ]
    with caplog.at_level(logging.INFO, logger="clipforge"):
        flags = find_flags(words, app_config)
    kinds = {flag.kind for flag in flags}
    assert "profanity" in kinds
    assert "slur" in kinds
    blob = caplog.text
    assert "badword1" not in blob
    assert "badword2" not in blob
    assert "b4dw0rd1" not in blob
    profanity = next(flag for flag in flags if flag.kind == "profanity")
    profanity.action_taken = "mask_caption"
    masked = mask_words(words, [profanity], app_config)
    assert masked[1].text == "****"
    slur = next(flag for flag in flags if flag.kind == "slur")
    action = resolve_action(slur, 30, 20, 20, app_config)
    assert action in {"cut", "drop_clip"}
    covering = resolve_action(slur.model_copy(update={"start": 19.9, "end": 20.2}), 30, 20, 20, app_config)
    assert covering == "drop_clip"
