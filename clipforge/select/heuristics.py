"""Categories, three-word hooks, platform fit, and post captions without an LLM."""

from __future__ import annotations

from clipforge.core.config import AppConfig, PlatformPreset
from clipforge.core.models import Category, ChatLog, PlatformFitScore, Transcript, WordToken


def categories_for(
    transcript: Transcript,
    chat: ChatLog | None,
    start: float,
    end: float,
    config: AppConfig,
) -> tuple[Category, list[Category]]:
    """Pick one primary category and up to two secondary labels."""
    text = " ".join(word.text.lower() for word in transcript.words if start <= word.start <= end)
    chat_text = ""
    if chat is not None:
        chat_text = " ".join(msg.text.lower() for msg in chat.messages if start <= msg.t <= end)
    blob = f"{text} {chat_text}"
    lexicon = config.lexicon
    hits: list[str] = []
    checks = [
        ("funny", lexicon.laughter_tokens + [e.lower() for e in lexicon.laughter_emotes]),
        ("clutch_skill", lexicon.clutch_tokens),
        ("fail_rage", lexicon.fail_tokens + lexicon.rage_tokens),
        ("shock_surprise", lexicon.shock_tokens + lexicon.exclamation_tokens),
        ("story_hot_take", lexicon.story_tokens),
        ("wholesome", lexicon.wholesome_tokens),
        ("educational_critique", lexicon.educational_tokens),
        ("chat_interaction", lexicon.chat_tokens + lexicon.clip_phrases),
        ("drama_controversial", lexicon.drama_tokens),
    ]
    for name, tokens in checks:
        if any(token.lower() in blob for token in tokens):
            hits.append(name)
    ordered = [name for name in config.categories.priority if name in hits]
    if not ordered:
        ordered = [config.categories.fallback]
    primary = ordered[0]
    secondary = ordered[1:3]
    return primary, secondary  # type: ignore[return-value]


def hook_title(words: list[WordToken], punchline: float, config: AppConfig) -> str:
    """Three words from the punchline neighborhood, or the configured fallback."""
    stop = {word.lower() for word in config.hook.stopwords}
    nearby = [word for word in words if abs(word.start - punchline) <= 6]
    chosen: list[str] = []
    for word in nearby:
        token = "".join(ch for ch in word.text if ch.isalnum())
        if len(token) < 3 or token.lower() in stop:
            continue
        chosen.append(token[:1].upper() + token[1:].lower())
        if len(chosen) == config.hook.words:
            break
    if len(chosen) != config.hook.words:
        return config.hook.fallback
    return " ".join(chosen)


def platform_fits(
    *,
    hook: float,
    emotion: float,
    standalone: float,
    technical: float,
    length_s: float,
    category: str,
    presets: dict[str, PlatformPreset],
) -> dict[str, PlatformFitScore]:
    """Tunable fit scores. These are not claims about any platform's ranking system."""
    fits: dict[str, PlatformFitScore] = {}
    tight = 1.0 if length_s <= 45 else 0.75
    values = {
        "tiktok": 10 * _clip(0.4 * hook + 0.4 * emotion + 0.2 * tight),
        "instagram_reels": 10 * _clip(0.35 * technical + 0.35 * hook + 0.3 * standalone),
        "facebook_reels": 10 * _clip(0.5 * standalone + 0.3 * emotion + 0.2 * technical),
    }
    if category in {"drama_controversial", "chat_interaction"}:
        values["facebook_reels"] = max(0.0, values["facebook_reels"] - 1.5)
    values["shared"] = max(values.values())
    notes = {
        "tiktok": "Hook and energy in a short vertical clip.",
        "instagram_reels": "Clean picture and a rewatchable beat.",
        "facebook_reels": "Readable to someone who does not watch the channel.",
        "shared": "One vertical file for every app.",
    }
    for key, score in values.items():
        if key not in presets:
            continue
        fits[key] = PlatformFitScore(score=round(score, 2), note=notes[key])
    return fits


def post_caption(style: str, hook: str, credit: str, hashtags: list[str]) -> str:
    """Caption file body for one platform."""
    if style == "story":
        line = f"{hook}. Taken from the stream."
    elif style == "hook_first":
        line = hook
    else:
        line = hook
    tags = " ".join(f"#{tag}" for tag in hashtags)
    parts = [line, credit]
    if tags:
        parts.append(tags)
    return "\n".join(parts)


def hashtags_for(preset: PlatformPreset, category: str, config: AppConfig) -> list[str]:
    """Hashtags within the preset's min and max counts."""
    tags = list(preset.hashtags)
    extra = config.categories.hashtags.get(category)
    if extra and extra not in tags:
        tags.append(extra)
    if preset.hashtag_max <= 0:
        return []
    tags = tags[: preset.hashtag_max]
    while len(tags) < preset.hashtag_min and preset.hashtags:
        for tag in preset.hashtags:
            if tag not in tags:
                tags.append(tag)
            if len(tags) >= preset.hashtag_min:
                break
        else:
            break
    return tags[: preset.hashtag_max]


def _clip(value: float) -> float:
    return float(max(0.0, min(1.0, value)))
