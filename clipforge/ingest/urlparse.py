"""Parse Twitch VOD and clip URLs. No network."""

from __future__ import annotations

import re
from dataclasses import dataclass

from clipforge.core.errors import ClipForgeError
from clipforge.core.util import parse_twitch_t

_VOD = re.compile(r"(?:https?://)?(?:www\.)?twitch\.tv/videos/(?P<id>\d+)", re.IGNORECASE)
_CLIP = re.compile(
    r"(?:https?://)?(?:www\.)?(?:clips\.twitch\.tv/(?P<slug>[A-Za-z0-9_-]+)|twitch\.tv/[^/?#]+/clip/(?P<slug2>[A-Za-z0-9_-]+))",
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


def parse_twitch_url(url: str) -> ParsedUrl:
    """Parse a VOD or clip URL. Raise if it is not a Twitch video link."""
    text = url.strip()
    start = 0.0
    time_match = _TIME.search(text)
    if time_match:
        start = parse_twitch_t(time_match.group(1))
    vod = _VOD.search(text)
    if vod:
        return ParsedUrl(url=text, kind="vod", vod_id=vod.group("id"), clip_slug=None, start_hint_s=start)
    clip = _CLIP.search(text)
    if clip:
        slug = clip.group("slug") or clip.group("slug2")
        return ParsedUrl(url=text, kind="clip", vod_id=None, clip_slug=slug, start_hint_s=start)
    raise ClipForgeError(
        "That link is not a Twitch VOD or clip URL. Use twitch.tv/videos/<id> or a clip link."
    )
