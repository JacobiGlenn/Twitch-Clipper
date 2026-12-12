"""First-run checks. The GUI and `clipforge doctor` share this."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

from clipforge.core.config import AppConfig, load_config
from clipforge.core.ffmpeg import encoder_names, resolve_ffmpeg, resolve_ffprobe
from clipforge.core.paths import assets_dir
from clipforge.core.settings import settings_path


def diagnostics(config: AppConfig | None = None) -> dict:
    """Collect a JSON-serializable report. Missing tools are listed, not raised."""
    cfg = config or load_config()
    report: dict[str, object] = {
        "python": platform.python_version(),
        "system": platform.platform(),
    }
    try:
        ffmpeg = resolve_ffmpeg(cfg.tools.ffmpeg)
        report["ffmpeg"] = ffmpeg
        report["ffprobe"] = resolve_ffprobe(ffmpeg, cfg.tools.ffprobe)
        report["encoders"] = sorted(encoder_names(cfg))
    except Exception as exc:
        report["ffmpeg_error"] = str(exc)
    report["twitch_downloader"] = cfg.tools.twitch_downloader or shutil.which("TwitchDownloaderCLI")
    glyph = assets_dir() / "brand" / "twitch_glyph.png"
    report["twitch_glyph"] = str(glyph) if glyph.is_file() else None
    try:
        import faster_whisper  # noqa: F401

        report["faster_whisper"] = True
    except Exception:
        report["faster_whisper"] = False
    report["settings"] = str(settings_path(cfg))
    return report


def write_diagnostics(config: AppConfig | None = None, dest: Path | None = None) -> Path:
    """Write the diagnostics report as JSON."""
    import json

    cfg = config or load_config()
    payload = diagnostics(cfg)
    path = dest or (settings_path(cfg).parent / "diagnostics.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
