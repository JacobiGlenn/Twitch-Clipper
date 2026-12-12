"""Check the current text of each music source's license page."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from html import unescape
from pathlib import Path

import yaml

from clipforge.core.errors import ConfigError
from clipforge.core.paths import config_dir

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


@dataclass(frozen=True)
class SourceRecord:
    key: str
    name: str
    license_url: str
    license: str
    downloadable: bool
    required_phrases: tuple[str, ...]
    file_required_phrases: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class LicenseCheck:
    key: str
    ok: bool
    missing: tuple[str, ...]
    error: str = ""


def load_sources(path: Path | None = None) -> dict[str, SourceRecord]:
    """Read config/music_sources.yaml."""
    target = path or (config_dir() / "music_sources.yaml")
    if not target.is_file():
        raise ConfigError(f"Missing music sources: {target}")
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    rows = data.get("sources") or {}
    found: dict[str, SourceRecord] = {}
    for key, row in rows.items():
        found[key] = SourceRecord(
            key=key,
            name=str(row.get("name") or key),
            license_url=str(row.get("license_url") or ""),
            license=str(row.get("license") or ""),
            downloadable=bool(row.get("downloadable")),
            required_phrases=tuple(row.get("required_phrases") or ()),
            file_required_phrases=tuple(row.get("file_required_phrases") or ()),
            notes=str(row.get("notes") or ""),
        )
    return found


def fetch_text(url: str, timeout: float = 30) -> str:
    """Download a license page as text. YouTube descriptions come from yt-dlp."""
    if "youtube.com/watch" in url or "youtu.be/" in url:
        return _youtube_description(url)
    request = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "text/html,application/xhtml+xml"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
    return _plain(raw.decode("utf-8", errors="replace"))


def _youtube_description(url: str) -> str:
    """Read the public video description. The watch page HTML often omits it."""
    import yt_dlp

    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "noplaylist": True, "no_warnings": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    return str((info or {}).get("description") or "")


def _plain(html: str) -> str:
    """Drop tags so a phrase split across markup still matches."""
    text = re.sub(r"<script[\s\S]*?</script>", " ", html, flags=re.I)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def check_text(record: SourceRecord, text: str, *, file_page: bool = False) -> LicenseCheck:
    """Return whether every required phrase is still on the page."""
    phrases = record.file_required_phrases if file_page and record.file_required_phrases else record.required_phrases
    missing = tuple(phrase for phrase in phrases if phrase not in text)
    return LicenseCheck(record.key, not missing, missing)


def verify_sources(
    sources: dict[str, SourceRecord] | None = None,
    fetch=fetch_text,
) -> list[LicenseCheck]:
    """Fetch each source page and check its required phrases."""
    records = sources or load_sources()
    results: list[LicenseCheck] = []
    for record in records.values():
        if not record.license_url:
            results.append(LicenseCheck(record.key, False, (), "missing license URL"))
            continue
        try:
            text = fetch(record.license_url)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            results.append(LicenseCheck(record.key, False, (), str(exc)))
            continue
        results.append(check_text(record, text))
    return results


def source_allows_download(record: SourceRecord, check: LicenseCheck) -> bool:
    """A source may be downloaded only when it is marked downloadable and the page still matches."""
    return record.downloadable and check.ok
