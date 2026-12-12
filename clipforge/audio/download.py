"""Download catalog tracks only after the source license page still matches."""

from __future__ import annotations

import urllib.request
from pathlib import Path

from clipforge.audio.library import library_dir
from clipforge.audio.licenses import check_text, fetch_text, load_sources, verify_sources
from clipforge.audio.manifest import load_manifest, usable_track
from clipforge.audio.settings import load_music_settings
from clipforge.core.config import AppConfig
from clipforge.core.errors import ClipForgeError

_UA = "ClipForge-license-check/0.1 (local verification)"


def download_verified(config: AppConfig, dest: Path | None = None) -> list[Path]:
    """Fetch downloadable catalog files into the music folder."""
    settings = load_music_settings()
    sources = load_sources()
    checks = {item.key: item for item in verify_sources(sources)}
    folder = dest or library_dir(config, settings)
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for track in load_manifest():
        if not track.downloadable or not usable_track(track, sources):
            continue
        source = sources.get(track.license_source)
        check = checks.get(track.license_source)
        if source is None or check is None or not source.downloadable or not check.ok:
            continue
        if source.file_required_phrases:
            try:
                page = fetch_text(track.source_url)
            except OSError as exc:
                raise ClipForgeError(f"Could not verify {track.title}: {exc}") from exc
            if not check_text(source, page, file_page=True).ok:
                continue
        target = folder / track.filename
        if target.is_file() and target.stat().st_size > 0:
            written.append(target)
            continue
        request = urllib.request.Request(track.download_url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(request, timeout=120) as response:
            target.write_bytes(response.read())
        written.append(target)
    if not written:
        raise ClipForgeError("No verified track could be downloaded. Check the license pages and try again.")
    return written
