"""Snap clip edges to sentence and word boundaries. Never start mid-word."""

from __future__ import annotations

from clipforge.core.config import AppConfig
from clipforge.core.models import WordToken


def sentence_ends(words: list[WordToken], gap_s: float) -> list[float]:
    """Times where a sentence ends: punctuation, or a gap before the next word."""
    ends: list[float] = []
    for index, word in enumerate(words):
        text = word.text.strip()
        gap = False
        if index + 1 < len(words):
            gap = words[index + 1].start - word.end >= gap_s
        if text.endswith((".", "!", "?")) or gap:
            ends.append(word.end)
    return ends


def build_window(
    punchline: float,
    duration_s: float,
    words: list[WordToken],
    config: AppConfig,
    *,
    min_len: float,
    max_len: float,
) -> tuple[float, float] | None:
    """Return a start and end that lead the punchline by 5–10 s and stay inside the length bounds."""
    sel = config.selection
    earliest = max(0.0, punchline - sel.lead_max_s)
    latest = max(earliest, punchline - sel.lead_min_s)
    preferred = min(max(punchline - sel.lead_s, earliest), latest)
    start = _avoid_mid_word(preferred, words, earliest, latest)
    if start is None:
        return None
    boundaries = [bound for bound in sentence_ends(words, sel.sentence_gap_s) if earliest <= bound <= start + 1e-6]
    if boundaries:
        snapped = _avoid_mid_word(max(boundaries), words, earliest, latest)
        if snapped is not None:
            start = snapped
    if start > latest:
        start = latest
    end = min(duration_s, punchline + sel.payoff_tail_s)
    end = _end_after_word(end, words)
    later = [
        bound
        for bound in sentence_ends(words, sel.sentence_gap_s)
        if end <= bound <= start + max_len
    ]
    if later:
        end = min(later)
        end = _end_after_word(end, words)
    if end - start < min_len:
        end = min(duration_s, start + min_len)
        end = _end_after_word(end, words)
    if end - start < min_len:
        start = max(earliest, end - min_len)
        start = _avoid_mid_word(start, words, earliest, latest) or start
        end = min(duration_s, start + min_len)
    if end - start > max_len:
        extra = (end - start) - max_len
        if end - punchline > punchline - start:
            end -= extra
        else:
            start += extra
        start = _avoid_mid_word(start, words, max(0.0, punchline - sel.lead_max_s), punchline) or start
        end = _end_after_word(end, words)
    if end > duration_s:
        end = duration_s
    if end - start < min_len or not (start < punchline < end):
        return None
    if punchline - start < sel.lead_min_s - 0.05 or punchline - start > sel.lead_max_s + 0.05:
        # Keep the lead window even after length clamping when the media is long enough.
        fixed = min(max(punchline - sel.lead_s, earliest), latest)
        fixed = _avoid_mid_word(fixed, words, earliest, latest)
        if fixed is not None and punchline - fixed <= sel.lead_max_s + 0.05:
            start = fixed
            if end - start < min_len:
                end = min(duration_s, start + min_len)
            if end - start > max_len:
                end = start + max_len
    if end - start < min_len or end <= start or not (start <= punchline <= end):
        return None
    if _inside_word(start, words):
        return None
    return start, end


def _inside_word(time_s: float, words: list[WordToken]) -> bool:
    return any(word.start + 1e-3 < time_s < word.end - 1e-3 for word in words)


def _avoid_mid_word(time_s: float, words: list[WordToken], earliest: float, latest: float) -> float | None:
    for word in words:
        if word.start + 1e-3 < time_s < word.end - 1e-3:
            if word.start >= earliest - 1e-6:
                return word.start
            if word.end <= latest + 1e-6:
                return word.end
            return None
    return min(max(time_s, earliest), latest)


def _end_after_word(time_s: float, words: list[WordToken]) -> float:
    for word in words:
        if word.start + 1e-3 < time_s < word.end - 1e-3:
            return word.end
    return time_s
