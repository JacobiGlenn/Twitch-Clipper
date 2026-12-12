"""Time formatting and hashing helpers."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path


def sha1_text(*parts: str) -> str:
    """Stable SHA1 over the given strings."""
    digest = hashlib.sha1()
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def file_signature(path: Path) -> str:
    """Identity of a local file: path, size, and mtime."""
    stat = path.stat()
    return f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}"


def format_hms(seconds: float) -> str:
    """Format seconds as HH:MM:SS."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_twitch_t(seconds: float) -> str:
    """Format seconds as a Twitch deep-link t= value, for example 1h2m3s."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}h")
    if hours or minutes:
        parts.append(f"{minutes}m")
    parts.append(f"{secs}s")
    return "".join(parts)


def parse_twitch_t(value: str) -> float:
    """Parse 1h2m3s or a bare number of seconds into seconds."""
    text = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    hours = minutes = secs = 0.0
    for amount, unit in re.findall(r"(\d+(?:\.\d+)?)(h|m|s)", text):
        number = float(amount)
        if unit == "h":
            hours = number
        elif unit == "m":
            minutes = number
        else:
            secs = number
    return hours * 3600 + minutes * 60 + secs


def parse_helix_duration(value: str) -> float:
    """Parse a Helix duration such as 1h2m3s into seconds."""
    return parse_twitch_t(value)


def slugify(text: str, max_words: int = 6) -> str:
    """Lowercase hyphenated slug."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words[:max_words]) or "clip"


def ass_timestamp(seconds: float) -> str:
    """Format seconds as ASS H:MM:SS.cc."""
    if seconds < 0:
        seconds = 0
    centis = int(round(seconds * 100))
    hours, rem = divmod(centis, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def srt_timestamp(seconds: float) -> str:
    """Format seconds as SRT HH:MM:SS,mmm."""
    if seconds < 0:
        seconds = 0
    millis = int(round(seconds * 1000))
    hours, rem = divmod(millis, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def ass_escape(text: str) -> str:
    """Escape text for an ASS dialogue line."""
    return (
        text.replace("\\", "\\\\")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("\n", " ")
    )
