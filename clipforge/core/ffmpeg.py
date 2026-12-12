"""Locate ffmpeg and run it. Prefers a build that can burn ASS subtitles."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import ClipForgeError, MissingToolError

_EXTRA_FFMPEG = (
    "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg",
    "/usr/local/opt/ffmpeg-full/bin/ffmpeg",
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
)


def _is_this_app(path: str) -> bool:
    """True when a candidate is the frozen ClipForge executable."""
    try:
        return Path(path).resolve() == Path(sys.executable).resolve()
    except OSError:
        return False


def child_env() -> dict[str, str] | None:
    """Environment for a helper started by a frozen app. ffmpeg is a different binary."""
    if not getattr(sys, "frozen", False):
        return None
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _has_filter(binary: str, name: str) -> bool:
    if _is_this_app(binary):
        return False
    try:
        proc = subprocess.run(
            [binary, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            env=child_env(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == name:
            return True
    return False


@lru_cache(maxsize=8)
def resolve_ffmpeg(explicit: str | None = None) -> str:
    """Return an ffmpeg binary that includes the ass filter."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("CLIPFORGE_FFMPEG")
    if env:
        candidates.append(env)
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(found)
    candidates.extend(_EXTRA_FFMPEG)
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if _is_this_app(candidate):
            continue
        if Path(candidate).is_file() and _has_filter(candidate, "ass"):
            return candidate
    raise MissingToolError(
        "ffmpeg with the ass subtitle filter was not found. "
        "On macOS, install the ffmpeg-full formula. On Windows and Linux, install a build with libass."
    )


def expose_ffmpeg(explicit: str | None = None) -> str:
    """Put the chosen ffmpeg directory on PATH.

    yt-dlp's partial downloader checks PATH and ignores ffmpeg_location.
    A Finder launch has no Homebrew directory on PATH, so a VOD section cut
    otherwise fails even when ffmpeg-full is installed.
    """
    binary = resolve_ffmpeg(explicit)
    folder = str(Path(binary).resolve().parent)
    current = os.environ.get("PATH", "")
    parts = current.split(os.pathsep) if current else []
    if folder not in parts:
        os.environ["PATH"] = folder + (os.pathsep + current if current else "")
    _forget_bare_ffmpeg_miss()
    return binary


def _forget_bare_ffmpeg_miss() -> None:
    """Drop yt-dlp's cached miss for the bare ffmpeg name.

    FFmpegFD checks PATH and remembers that check. A miss recorded before
    this directory was added would keep the partial download from starting.
    """
    try:
        from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
    except Exception:
        return
    for name in ("ffmpeg", "ffprobe"):
        if FFmpegPostProcessor._version_cache.get(name) is False:
            FFmpegPostProcessor._version_cache.pop(name, None)
            FFmpegPostProcessor._features_cache.pop(name, None)


def resolve_ffprobe(ffmpeg_path: str, explicit: str | None = None) -> str:
    """Return ffprobe next to the chosen ffmpeg, or on PATH."""
    if explicit and Path(explicit).is_file():
        return explicit
    sibling = Path(ffmpeg_path).with_name("ffprobe")
    if sibling.is_file():
        return str(sibling)
    found = shutil.which("ffprobe")
    if found:
        return found
    raise MissingToolError("ffprobe was not found next to ffmpeg.")


def tools(config: AppConfig) -> tuple[str, str]:
    """Resolve ffmpeg and ffprobe using config overrides when set."""
    ffmpeg_path = resolve_ffmpeg(config.tools.ffmpeg)
    return ffmpeg_path, resolve_ffprobe(ffmpeg_path, config.tools.ffprobe)


_running: list[subprocess.Popen] = []
_running_lock = threading.Lock()


def kill_running() -> None:
    """Stop every ffmpeg process this app started. Used by Cancel."""
    with _running_lock:
        procs = list(_running)
    for proc in procs:
        if proc.poll() is None:
            proc.kill()


def run_ffmpeg(config: AppConfig, args: list[str], *, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    """Run ffmpeg. Raise ClipForgeError with the tail of stderr on failure."""
    binary, _ = tools(config)
    proc = subprocess.Popen(
        [binary, "-y", "-hide_banner", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=child_env(),
    )
    with _running_lock:
        _running.append(proc)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise ClipForgeError("ffmpeg took too long and was stopped.") from None
    finally:
        with _running_lock:
            if proc in _running:
                _running.remove(proc)
    if proc.returncode != 0:
        tail = (stderr or stdout or "").strip()[-2000:]
        if proc.returncode < 0:
            raise ClipForgeError("Cancelled.")
        raise ClipForgeError(f"ffmpeg failed: {tail}")
    return subprocess.CompletedProcess(proc.args, proc.returncode or 0, stdout, stderr)


def run_ffmpeg_bytes(config: AppConfig, args: list[str], *, timeout: float | None = None) -> bytes:
    """Run ffmpeg and return stdout bytes. Used for raw video frames."""
    binary, _ = tools(config)
    proc = subprocess.Popen(
        [binary, "-y", "-hide_banner", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=child_env(),
    )
    with _running_lock:
        _running.append(proc)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise ClipForgeError("ffmpeg took too long and was stopped.") from None
    finally:
        with _running_lock:
            if proc in _running:
                _running.remove(proc)
    if proc.returncode != 0:
        if proc.returncode < 0:
            raise ClipForgeError("Cancelled.")
        tail = (stderr or b"").decode("utf-8", "replace").strip()[-500:]
        raise ClipForgeError(f"ffmpeg failed: {tail}")
    return stdout or b""


def run_ffprobe(config: AppConfig, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ffprobe and return the completed process."""
    ffmpeg_path, ffprobe = tools(config)
    del ffmpeg_path
    proc = subprocess.run(
        [ffprobe, "-hide_banner", *args],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=child_env(),
    )
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip()[-1500:]
        raise ClipForgeError(f"ffprobe failed: {tail}")
    return proc


def escape_filter_path(path: Path) -> str:
    """Escape a path for an ffmpeg filter argument."""
    text = path.resolve().as_posix()
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def encoder_names(config: AppConfig) -> set[str]:
    """Return encoder names reported by ffmpeg -encoders."""
    binary, _ = tools(config)
    proc = subprocess.run(
        [binary, "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        env=child_env(),
    )
    names: set[str] = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1])
    return names
