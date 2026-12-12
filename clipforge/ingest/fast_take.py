"""Pick one fight without downloading the rest of the VOD.

Medal and Outplayed read live kill events. A VOD does not include that feed, so
this listens to short, spread-out pieces of the soundtrack, keeps the sharpest
burst, and only then pulls that one picture. The kill feed and the minimap
decide whether the picture is actually a fight.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from clipforge.core.config import AppConfig, HudConfig
from clipforge.core.errors import ClipForgeError
from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.logging import log_event, logger
from clipforge.ingest.downloader import YtDlpDownloader, download_cancelled
from clipforge.ingest.local_file import extract_wav
from clipforge.ingest.probe import probe_media
from clipforge.signals.audio import analyze_audio
from clipforge.signals.hud import score_hud_clip, watch_names


@dataclass(frozen=True)
class ProbeHit:
    """One listening window and where its loudest burst sits on the VOD clock."""

    start_s: float
    peak_s: float
    score: float


@dataclass(frozen=True)
class FastTake:
    """The one section worth rendering, plus the metadata dict used to describe it."""

    path: Path
    offset_s: float
    bytes_written: int
    info: dict
    hud_score: float


def plan_probes(duration_s: float, count: int, window_s: float, edge_s: float) -> list[tuple[float, float]]:
    """Spread short listening windows across the VOD, off the intro and the ending."""
    if duration_s <= 0 or count <= 0 or window_s <= 0:
        return []
    window = min(window_s, duration_s)
    if duration_s <= window + 1:
        return [(0.0, duration_s)]
    edge = min(max(0.0, edge_s), max(0.0, (duration_s - window) / 2))
    usable = duration_s - 2 * edge - window
    total = max(1, count)
    if usable <= 0 or total == 1:
        start = max(0.0, (duration_s - window) / 2)
        return [(start, min(duration_s, start + window))]
    step = usable / (total - 1)
    return [(edge + index * step, edge + index * step + window) for index in range(total)]


def clip_window(peak_s: float, duration_s: float, clip_s: float, lead_s: float) -> tuple[float, float]:
    """Put a short lead before the hit and leave the rest for the reaction."""
    length = min(max(clip_s, 1.0), duration_s)
    start = max(0.0, peak_s - max(0.0, lead_s))
    end = start + length
    if end > duration_s:
        end = duration_s
        start = max(0.0, end - length)
    return start, end


def fetch_fast_take(
    downloader: YtDlpDownloader,
    page_url: str,
    work: Path,
    config: AppConfig,
    cookies: Path | None,
    hud: HudConfig | None,
    names: list[str],
    progress,
) -> FastTake:
    """Download one fight-sized section. The rest of the VOD stays on the server."""
    progress("Listening across the VOD for a fight")
    info = downloader.extract_info(page_url, cookies)
    duration = float(info.get("duration") or 0)
    if duration <= 0:
        raise ClipForgeError("This VOD has no duration, so a clip cannot be chosen.")
    scout = config.scout
    windows = plan_probes(duration, scout.probes, scout.window_s, scout.edge_s)
    audio_url, audio_headers = _stream(info, video=False)
    video_url, video_headers = _stream(info, video=True)
    probe_dir = work / "probes"
    probe_dir.mkdir(parents=True, exist_ok=True)
    hits = _listen(audio_url, audio_headers, windows, probe_dir, config)
    if not hits:
        raise ClipForgeError("Could not listen to that VOD. Check the link and try again.")
    hits.sort(key=lambda hit: hit.score, reverse=True)
    names = streamer_names(info, *names)
    log_event(
        logger(),
        "scout_pick",
        peak=round(hits[0].peak_s, 1),
        score=round(hits[0].score, 2),
        probes=len(hits),
    )
    _check()
    best: FastTake | None = None
    tries = hits[: max(1, scout.video_tries)]
    for index, hit in enumerate(tries):
        _check()
        start, end = clip_window(hit.peak_s, duration, scout.clip_s, scout.lead_s)
        dest = work / f"fight_{index}.mp4"
        progress("Pulling that one fight")
        _copy_span(video_url, video_headers, start, end - start, dest, config)
        if dest.stat().st_size > 80_000_000:
            dest.unlink(missing_ok=True)
            raise ClipForgeError("The fight download was much larger than one clip.")
        score = 0.0
        if hud is not None:
            progress("Checking the kill feed")
            if hud.sample_s != scout.hud_sample_s:
                hud.sample_s = scout.hud_sample_s
            score = score_hud_clip(dest, hud, names[0] if names else hud.watch_name, config, names=names)
            log_event(logger(), "scout_hud", score=round(score, 2), start=round(start, 1))
        take = FastTake(
            path=dest,
            offset_s=start,
            bytes_written=dest.stat().st_size,
            info=info,
            hud_score=score,
        )
        if best is None or score > best.hud_score:
            if best is not None and best.path != dest:
                best.path.unlink(missing_ok=True)
            best = take
        else:
            dest.unlink(missing_ok=True)
        if score > 0:
            break
    if best is None:
        raise ClipForgeError("No fight could be downloaded from that VOD.")
    return best


def _listen(
    url: str,
    headers: dict[str, str],
    windows: list[tuple[float, float]],
    probe_dir: Path,
    config: AppConfig,
) -> list[ProbeHit]:
    workers = max(1, min(config.scout.parallel, len(windows)))

    def one(index: int, start: float, end: float) -> ProbeHit | None:
        dest = probe_dir / f"probe_{index:02d}.ts"
        try:
            _copy_span(url, headers, start, end - start, dest, config, audio_only=True)
            return _score(dest, start, config)
        except ClipForgeError as exc:
            if exc.user_message == "Cancelled.":
                raise
            log_event(logger(), "scout_probe_failed", index=index)
            return None
        finally:
            dest.unlink(missing_ok=True)
            dest.with_suffix(".wav").unlink(missing_ok=True)

    hits: list[ProbeHit] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for hit in pool.map(lambda item: one(*item), ((index, start, end) for index, (start, end) in enumerate(windows))):
            if hit is not None and hit.score > 0:
                hits.append(hit)
    return hits


def _score(path: Path, start_s: float, config: AppConfig) -> ProbeHit | None:
    probe = probe_media(path, config, allow_audio_only=True)
    wav = path.with_suffix(".wav")
    extract_wav(path, wav, probe, config, 1)
    raw = analyze_audio(wav, config)
    burst = raw.get("audio_burst")
    if burst is None or len(burst) == 0:
        return None
    index = int(np.argmax(burst))
    local = index / max(config.sample_rate_hz, 1e-6)
    return ProbeHit(start_s=start_s, peak_s=start_s + local, score=float(burst[index]))


def _copy_span(
    url: str,
    headers: dict[str, str],
    start_s: float,
    length_s: float,
    dest: Path,
    config: AppConfig,
    *,
    audio_only: bool = False,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    args: list[str] = []
    if headers:
        blob = "".join(f"{key}: {value}\r\n" for key, value in headers.items())
        args.extend(["-headers", blob])
    args.extend(["-ss", f"{max(0.0, start_s):.3f}", "-i", url, "-t", f"{max(0.5, length_s):.3f}"])
    if audio_only:
        args.extend(["-vn"])
    args.extend(["-c", "copy", str(dest)])
    run_ffmpeg(config, args, timeout=40)
    if not dest.is_file() or dest.stat().st_size < 1000:
        raise ClipForgeError("A section of the VOD came back empty.")


def _stream(info: dict, *, video: bool) -> tuple[str, dict[str, str]]:
    formats = info.get("formats") or []
    chosen = None
    for fmt in formats:
        if not fmt.get("url"):
            continue
        has_video = fmt.get("vcodec") not in (None, "none")
        has_audio = fmt.get("acodec") not in (None, "none")
        if video and has_video and (chosen is None or (fmt.get("height") or 0) > (chosen.get("height") or 0)):
            chosen = fmt
        if not video and has_audio and not has_video and (chosen is None or (fmt.get("tbr") or 0) > (chosen.get("tbr") or 0)):
            chosen = fmt
    if chosen is None:
        raise ClipForgeError("This VOD does not expose a stream that can be clipped.")
    headers = {str(key): str(value) for key, value in (chosen.get("http_headers") or {}).items()}
    return str(chosen["url"]), headers


def _check() -> None:
    if download_cancelled():
        raise ClipForgeError("Cancelled.")


def streamer_names(info: dict, *extra: str | None) -> list[str]:
    """Names worth looking for in the kill feed. The uploader is included."""
    return watch_names(info.get("uploader_id"), info.get("uploader"), *extra)
