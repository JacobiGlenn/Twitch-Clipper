"""yt-dlp primary downloader and an optional TwitchDownloaderCLI backend."""

from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import ClipForgeError
from clipforge.core.logging import log_event, logger
from clipforge.core.models import DownloadResult
from clipforge.ingest.sections import format_td_time, format_ytdlp_section
from clipforge.ingest.twitch_meta import classify_download_error


_cancel = threading.Event()


def request_cancel() -> None:
    """Ask the current download to stop."""
    _cancel.set()


def clear_cancel() -> None:
    """Allow the next download to run."""
    _cancel.clear()


def download_cancelled() -> bool:
    """True after Cancel, until the next run clears it."""
    return _cancel.is_set()


def _progress_hook(_status: dict) -> None:
    if _cancel.is_set():
        raise ClipForgeError("Cancelled.")


class YtDlpDownloader:
    """Download with the yt-dlp Python API."""

    name = "yt-dlp"

    def available(self) -> bool:
        """yt-dlp is a required dependency, so this is true when the import works."""
        try:
            import yt_dlp  # noqa: F401
        except ImportError:
            return False
        return True

    def extract_info(self, url: str, cookies: Path | None = None) -> dict:
        """Metadata only. No file is written."""
        from yt_dlp import YoutubeDL

        from clipforge.ingest.urlparse import normalize_twitch_url

        url = normalize_twitch_url(url)
        opts = self._base_opts(cookies, download=False)
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:
            raise classify_download_error(str(exc)) from exc
        if not isinstance(info, dict):
            raise ClipForgeError("yt-dlp did not return metadata for that URL.")
        return info

    def download(
        self,
        url: str,
        dest: Path,
        *,
        fmt: str,
        sections: list[tuple[float, float]] | None,
        cookies: Path | None,
        config: AppConfig,
        merge: bool = True,
    ) -> DownloadResult:
        """Download the full video or the given time ranges."""
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import download_range_func

        from clipforge.ingest.urlparse import normalize_twitch_url

        url = normalize_twitch_url(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        opts = self._base_opts(cookies, download=True)
        opts["format"] = fmt
        opts["outtmpl"] = str(dest.with_suffix("")) + ".%(ext)s"
        if merge:
            opts["merge_output_format"] = "mp4"
        opts["progress_hooks"] = [_progress_hook]
        if sections:
            ranges = [(start, end) for start, end in sections]
            opts["download_ranges"] = download_range_func(None, ranges)
            opts["force_keyframes_at_cuts"] = True
            log_event(
                logger(),
                "ytdlp_sections",
                ranges=",".join(format_ytdlp_section(a, b) for a, b in sections),
            )
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Exception as exc:
            raise classify_download_error(str(exc)) from exc
        written = dest if dest.is_file() else _find_output(dest)
        if written is None:
            raise ClipForgeError("yt-dlp finished without writing a file.")
        return DownloadResult(
            path=str(written),
            bytes_written=written.stat().st_size,
            backend=self.name,
            source_start_s=sections[0][0] if sections else 0,
            source_end_s=sections[-1][1] if sections else 0,
        )

    def _base_opts(self, cookies: Path | None, *, download: bool) -> dict:
        opts: dict = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "retries": 3,
            "continuedl": True,
            "skip_download": not download,
        }
        try:
            from clipforge.core.ffmpeg import resolve_ffmpeg

            opts["ffmpeg_location"] = str(Path(resolve_ffmpeg()).parent)
        except Exception:
            pass
        if cookies is not None:
            if not cookies.is_file():
                raise ClipForgeError(f"Cookies file not found: {cookies}")
            opts["cookiefile"] = str(cookies)
            log_event(logger(), "cookies_enabled", path=str(cookies))
        return opts


class TwitchDownloaderCLI:
    """Secondary backend. Flags were verified against upstream source, not a local --help."""

    name = "TwitchDownloaderCLI"

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def available(self) -> bool:
        """True when the CLI is on PATH or set in config."""
        return self.binary() is not None

    def binary(self) -> str | None:
        """Resolve the executable."""
        explicit = self.config.tools.twitch_downloader
        if explicit and Path(explicit).is_file():
            return explicit
        return shutil.which("TwitchDownloaderCLI")

    def download_video(
        self,
        vod_id: str,
        dest: Path,
        *,
        quality: str,
        start_s: float | None = None,
        end_s: float | None = None,
    ) -> DownloadResult:
        """videodownload. Times use a unit suffix because bare seconds are rejected."""
        binary = self.binary()
        if binary is None:
            raise ClipForgeError("TwitchDownloaderCLI is not installed.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        cmd = [binary, "videodownload", "--id", vod_id, "--output", str(dest), "--quality", quality, "--ffmpeg-path", "ffmpeg"]
        if start_s is not None:
            cmd.extend(["--beginning", format_td_time(start_s)])
        if end_s is not None:
            cmd.extend(["--ending", format_td_time(end_s)])
        self._run(cmd)
        if not dest.is_file():
            raise ClipForgeError("TwitchDownloaderCLI did not write the video.")
        return DownloadResult(
            path=str(dest),
            bytes_written=dest.stat().st_size,
            backend=self.name,
            source_start_s=start_s or 0,
            source_end_s=end_s or 0,
        )

    def download_chat(self, vod_id: str, dest: Path) -> Path:
        """chatdownload to JSON."""
        binary = self.binary()
        if binary is None:
            raise ClipForgeError("TwitchDownloaderCLI is not installed.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        self._run([binary, "chatdownload", "--id", vod_id, "--output", str(dest), "--compression", "None"])
        if not dest.is_file():
            raise ClipForgeError("TwitchDownloaderCLI did not write chat.")
        return dest

    def _run(self, cmd: list[str]) -> None:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise classify_download_error((proc.stderr or proc.stdout or "TwitchDownloaderCLI failed")[-500:])


def _find_output(dest: Path) -> Path | None:
    if dest.is_file():
        return dest
    matches = sorted(dest.parent.glob(dest.stem + ".*"))
    for match in matches:
        if match.suffix.lower() in {".mp4", ".mkv", ".webm", ".m4a", ".ts"}:
            return match
    return None
