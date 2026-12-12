"""Parse Twitch VOD and clip URLs. No network."""

from __future__ import annotations

import re
from dataclasses import dataclass

from clipforge.core.errors import ClipForgeError
from clipforge.core.util import parse_twitch_t

_VOD = re.compile(
    r"(?:https?://)?(?:(?:www|m)\.)?twitch\.tv/(?:videos/(?P<id>\d+)|[^/?#]+/video/(?P<id2>\d+))",
    re.IGNORECASE,
)
_CLIP = re.compile(
    r"(?:https?://)?(?:(?:www|m)\.)?(?:clips\.twitch\.tv/(?P<slug>[A-Za-z0-9_-]+)|twitch\.tv/[^/?#]+/clip/(?P<slug2>[A-Za-z0-9_-]+))",
    re.IGNORECASE,
)
_TIME = re.compile(r"[?&]t=([0-9hms.]+)", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedUrl:
    """A Twitch VOD or clip link."""

    url: str
    kind: str
    vod_id: str | None
    clip_slug: str | None
    start_hint_s: float


def looks_like_twitch_url(url: str) -> bool:
    """True when the text is a Twitch VOD or clip link, with or without a scheme."""
    text = url.strip()
    return bool(_VOD.search(text) or _CLIP.search(text))


def normalize_twitch_url(url: str) -> str:
    """Add https when the user pasted a Twitch link without a scheme."""
    text = url.strip()
    if text.lower().startswith("http://") or text.lower().startswith("https://"):
        return text
    if looks_like_twitch_url(text):
        return "https://" + text.lstrip("/")
    return text


def parse_twitch_url(url: str) -> ParsedUrl:
    """Parse a VOD or clip URL. Raise if it is not a Twitch video link."""
    text = normalize_twitch_url(url)
    start = 0.0
    time_match = _TIME.search(text)
    if time_match:
        start = parse_twitch_t(time_match.group(1))
    vod = _VOD.search(text)
    if vod:
        vod_id = vod.group("id") or vod.group("id2")
        return ParsedUrl(url=text, kind="vod", vod_id=vod_id, clip_slug=None, start_hint_s=start)
    clip = _CLIP.search(text)
    if clip:
        slug = clip.group("slug") or clip.group("slug2")
        return ParsedUrl(url=text, kind="clip", vod_id=None, clip_slug=slug, start_hint_s=start)
    raise ClipForgeError(
        "That link is not a Twitch VOD or clip URL. Use twitch.tv/videos/<id> or a clip link."
    )
