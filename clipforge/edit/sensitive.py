"""Detect placeholder and user-listed terms. Logs never include the matched text."""

from __future__ import annotations

import re

from clipforge.core.config import AppConfig
from clipforge.core.logging import log_event, logger
from clipforge.core.models import SensitiveFlag, WordToken


def term_list(config: AppConfig) -> list[str]:
    """Every configured term, for the log redaction filter."""
    terms: list[str] = []
    for tier in config.sensitive_terms.tiers.values():
        terms.extend(tier.terms)
    return terms


def find_flags(words: list[WordToken], config: AppConfig) -> list[SensitiveFlag]:
    """Scan the transcript. Obfuscation covers spaces, leetspeak, and repeated letters."""
    leet = {key.lower(): value.lower() for key, value in config.sensitive_terms.leetspeak.items()}
    needles: list[tuple[str, str, int, str]] = []
    for tier_name, tier in config.sensitive_terms.tiers.items():
        action = _tier_action(tier_name, tier.action, config)
        kind = _kind(tier_name)
        for term in tier.terms:
            folded = _compact(term, leet)
            if folded:
                needles.append((folded, kind, tier.severity, action))
    flags: list[SensitiveFlag] = []
    consumed: set[int] = set()
    max_window = 12
    for width in range(1, max_window + 1):
        for index in range(0, len(words) - width + 1):
            if any(offset in consumed for offset in range(index, index + width)):
                continue
            folded = _compact(" ".join(word.text for word in words[index : index + width]), leet)
            for needle, kind, severity, action in needles:
                if folded != needle and not (len(needle) >= 6 and needle in folded and width > 1):
                    continue
                start = words[index].start
                end = words[index + width - 1].end
                flag = SensitiveFlag(
                    word_index=words[index].index,
                    start=start,
                    end=end,
                    kind=kind,  # type: ignore[arg-type]
                    severity=severity,
                    action=action,  # type: ignore[arg-type]
                )
                flags.append(flag)
                consumed.update(range(index, index + width))
                log_event(
                    logger(),
                    "sensitive_flag",
                    kind=kind,
                    severity=severity,
                    action=action,
                    start=round(start, 3),
                    end=round(end, 3),
                )
                break
    return flags


def resolve_action(flag: SensitiveFlag, clip_length_s: float, min_length_s: float, punchline: float, config: AppConfig) -> str:
    """Drop a slur unless a short span can be cut without losing the punchline or the minimum length."""
    if flag.action != "drop_clip":
        return flag.action
    span = (flag.end - flag.start) + 2 * config.sensitive.cut_pad_s
    covers_punchline = flag.start - 0.2 <= punchline <= flag.end + 0.2
    if span <= config.sensitive.cut_if_shorter_than_s and clip_length_s - span >= min_length_s and not covers_punchline:
        return "cut"
    return "drop_clip"


def mask_words(words: list[WordToken], flags: list[SensitiveFlag], config: AppConfig) -> list[WordToken]:
    """Replace caption text for mask actions. The original transcript object is not mutated."""
    masked_indexes: set[int] = set()
    for flag in flags:
        if flag.action_taken not in {"mask_caption", "bleep_audio"} and flag.action not in {"mask_caption", "bleep_audio"}:
            continue
        if flag.action_taken in {"cut", "drop_clip", "review"} and flag.action_taken != "mask_caption":
            if flag.action_taken != "bleep_audio":
                continue
        for word in words:
            if word.start >= flag.start - 0.02 and word.end <= flag.end + 0.02:
                masked_indexes.add(word.index)
    updated: list[WordToken] = []
    for word in words:
        if word.index in masked_indexes:
            updated.append(word.model_copy(update={"text": config.sensitive.mask_token}))
        else:
            updated.append(word)
    return updated


def bleep_ranges(flags: list[SensitiveFlag]) -> list[tuple[float, float]]:
    """Output-time ranges that should be replaced with a tone."""
    return [(flag.start, flag.end) for flag in flags if flag.action_taken == "bleep_audio"]


def cut_ranges(flags: list[SensitiveFlag], config: AppConfig) -> list[tuple[float, float]]:
    """Source-time ranges to remove. Call this before word remap, with source times."""
    pad = config.sensitive.cut_pad_s
    return [(flag.start - pad, flag.end + pad) for flag in flags if flag.action_taken == "cut"]


def _compact(text: str, leet: dict[str, str]) -> str:
    chars = [leet.get(ch, ch) for ch in text.lower()]
    folded = re.sub(r"[^a-z0-9]", "", "".join(chars))
    return re.sub(r"(.)\1{2,}", r"\1", folded)


def _tier_action(tier_name: str, tier_action: str, config: AppConfig) -> str:
    if tier_name == "slur":
        return config.sensitive.slur_action or tier_action
    if tier_name == "profanity":
        return config.sensitive.profanity_action or tier_action
    if tier_name == "other":
        return config.sensitive.other_action or tier_action
    return tier_action


def _kind(tier_name: str) -> str:
    if tier_name == "slur":
        return "slur"
    if tier_name == "profanity":
        return "profanity"
    return "pii"
