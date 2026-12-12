"""Pick one fight without downloading the rest of the VOD.

Medal and Outplayed read live kill events. A VOD does not include that feed, so
this listens to short, spread-out pieces of the soundtrack, keeps the sharpest
burst, and only then pulls that one picture. The kill feed and the minimap
decide whether the picture is actually a fight.
"""

from __future__ import annotations

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from clipforge.core.config import AppConfig, HudConfig
from clipforge.core.errors import ClipForgeError
from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.util import sha1_text
from clipforge.core.logging import log_event, logger
from clipforge.ingest.downloader import YtDlpDownloader, download_cancelled
from clipforge.ingest.local_file import extract_wav
from clipforge.ingest.probe import probe_media
from clipforge.signals.audio import analyze_audio
from clipforge.signals.hud import read_hud_clip, score_hud_clip, watch_names


@dataclass(frozen=True)
class ProbeHit:
    """One listening window and where its loudest burst sits on the VOD clock."""

    start_s: float
    peak_s: float
    score: float
    kill_count: int = 0


@dataclass(frozen=True)
class FastTake:
    """The one section worth rendering, plus the metadata dict used to describe it."""

    path: Path
    offset_s: float
    bytes_written: int
    info: dict
    hud_score: float
    spans: tuple[tuple[float, float, float], ...] = ()


def plan_minutes(duration_s: float, block_s: float, window_s: float, edge_s: float) -> list[tuple[float, float]]:
    """Listen once a minute, off the intro and the ending."""
    if duration_s <= 0 or block_s <= 0 or window_s <= 0:
        return []
    window = min(window_s, duration_s)
    if duration_s <= window + 1:
        return [(0.0, duration_s)]
    edge = min(max(0.0, edge_s), max(0.0, (duration_s - window) / 2))
    windows: list[tuple[float, float]] = []
    start = edge
    limit = duration_s - edge - window
    while start <= limit + 1e-6:
        windows.append((start, start + window))
        start += block_s
    return windows or plan_probes(duration_s, 1, window_s, edge_s)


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
    *,
    count: int = 1,
    cache_dir: Path | None = None,
    score_hud: bool = True,
    seed: int = 0,
) -> FastTake:
    """Download one fight-sized section. The rest of the VOD stays on the server."""
    progress("Listening across the VOD for a fight")
    info = downloader.extract_info(page_url, cookies)
    duration = float(info.get("duration") or 0)
    if duration <= 0:
        raise ClipForgeError("This VOD has no duration, so a clip cannot be chosen.")
    scout = config.scout
    if scout.block_s > 0:
        windows = plan_minutes(duration, scout.block_s, scout.window_s, scout.edge_s)
    else:
        windows = plan_probes(duration, scout.probes, scout.window_s, scout.edge_s)
    audio_url, audio_headers = _stream(info, video=False)
    video_url, video_headers = _stream(info, video=True)
    probe_dir = work / "probes"
    probe_dir.mkdir(parents=True, exist_ok=True)
    hits = _cached_hits(cache_dir, config)
    if hits is None:
        hits = _listen(audio_url, audio_headers, windows, probe_dir, config)
        _store_hits(cache_dir, config, hits)
    else:
        progress("Using the saved listen of this VOD")
    if not hits:
        raise ClipForgeError("Could not listen to that VOD. Check the link and try again.")
    if hud is not None:
        hits = _picture_pass(hits, video_url, video_headers, probe_dir, cache_dir, config, hud, list(names), progress)
    from clipforge.select.candidates import vary_rank

    hits = vary_rank(hits, lambda hit: hit.score, max(hit.score for hit in hits) * config.scout.pick_spread, seed)
    names = streamer_names(info, *names)
    log_event(
        logger(),
        "scout_pick",
        peak=round(hits[0].peak_s, 1),
        score=round(hits[0].score, 2),
        probes=len(hits),
    )
    _check()
    if count > 1:
        return _fetch_several(
            hits,
            count,
            duration,
            video_url,
            video_headers,
            work,
            cache_dir,
            config,
            hud,
            names,
            info,
            progress,
            score_hud,
        )
    best: FastTake | None = None
    tries = hits[: max(1, scout.video_tries)]
    for index, hit in enumerate(tries):
        _check()
        start, end = clip_window(hit.peak_s, duration, scout.clip_s, scout.lead_s)
        dest = _section_path(cache_dir, work, start, end)
        progress("Pulling that one fight")
        if not dest.is_file() or dest.stat().st_size < 1000:
            _copy_span(video_url, video_headers, start, end - start, dest, config)
        else:
            progress("Using the saved fight")
        if dest.stat().st_size > 80_000_000:
            dest.unlink(missing_ok=True)
            raise ClipForgeError("The fight download was much larger than one clip.")
        score = 0.0
        if hud is not None and score_hud:
            progress("Checking the kill feed")
            if hud.sample_s != scout.hud_sample_s:
                hud.sample_s = scout.hud_sample_s
            score = _cached_hud(cache_dir, dest)
            if score is None:
                score = score_hud_clip(dest, hud, names[0] if names else hud.watch_name, config, names=names)
                _store_hud(cache_dir, dest, score)
            log_event(logger(), "scout_hud", score=round(score, 2), start=round(start, 1))
        take = FastTake(
            path=dest,
            offset_s=start,
            bytes_written=dest.stat().st_size,
            info=info,
            hud_score=score,
            spans=((start, 0.0, max(0.1, end - start)),),
        )
        if best is None or score > best.hud_score:
            if best is not None and best.path != dest and cache_dir is None:
                best.path.unlink(missing_ok=True)
            best = take
        elif cache_dir is None:
            dest.unlink(missing_ok=True)
        if score > 0 or not score_hud:
            break
    if best is None:
        raise ClipForgeError("No fight could be downloaded from that VOD.")
    return best


def _picture_pass(
    hits: list[ProbeHit],
    url: str,
    headers: dict[str, str],
    probe_dir: Path,
    cache_dir: Path | None,
    config: AppConfig,
    hud: HudConfig,
    names: list[str],
    progress,
) -> list[ProbeHit]:
    """Look at the kill feed, the map, and kill skulls once each minute."""
    cached = _cached_pictures(cache_dir, config)
    if cached is not None and len(cached) == len(hits):
        progress("Using the saved look at each minute")
        return cached
    progress("Checking the kill feed and the map each minute")
    sample = max(0.8, config.scout.picture_s, min(config.scout.window_s, config.scout.kill_window_s))
    workers = max(1, min(config.scout.parallel, len(hits)))

    def one(index: int, hit: ProbeHit) -> ProbeHit:
        dest = probe_dir / f"minute_{index:03d}.mp4"
        start = max(0.0, hit.peak_s - sample / 2)
        try:
            if not dest.is_file() or dest.stat().st_size < 1000:
                _copy_span(url, headers, start, sample, dest, config)
            reading = read_hud_clip(dest, hud, names[0] if names else hud.watch_name, config, names=names)
            hud_score = reading.score
            kill_count = reading.kill_count
        except ClipForgeError as exc:
            if exc.user_message == "Cancelled.":
                raise
            hud_score = 0.0
            kill_count = 0
        scout = config.scout
        return ProbeHit(
            hit.start_s,
            hit.peak_s,
            hit.score + hud_score * scout.hud_weight + float(kill_count) * scout.kill_weight,
            kill_count=kill_count,
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        looked = list(pool.map(lambda pair: one(*pair), enumerate(hits)))
    ranked = _rank_kill_windows(looked, config)
    _store_pictures(cache_dir, config, ranked)
    return ranked


def _rank_kill_windows(hits: list[ProbeHit], config: AppConfig) -> list[ProbeHit]:
    """Add kill counts from neighboring minutes inside the 3-minute window."""
    window = max(0.0, config.scout.kill_window_s)
    weight = config.scout.kill_weight
    ranked: list[ProbeHit] = []
    for hit in hits:
        nearby = sum(
            other.kill_count
            for other in hits
            if abs(other.peak_s - hit.peak_s) <= window / 2 + 1e-6
        )
        ranked.append(
            ProbeHit(
                hit.start_s,
                hit.peak_s,
                hit.score + float(nearby) * weight,
                kill_count=hit.kill_count,
            )
        )
    return ranked


def _cached_pictures(cache_dir: Path | None, config: AppConfig) -> list[ProbeHit] | None:
    if cache_dir is None:
        return None
    path = cache_dir / "pictures.json"
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("key") != _probe_key(config):
        return None
    return [
        ProbeHit(
            float(item["start_s"]),
            float(item["peak_s"]),
            float(item["score"]),
            kill_count=int(item.get("kill_count") or 0),
        )
        for item in payload.get("hits", [])
    ]


def _store_pictures(cache_dir: Path | None, config: AppConfig, hits: list[ProbeHit]) -> None:
    if cache_dir is None:
        return
    payload = {
        "key": _probe_key(config),
        "hits": [
            {"start_s": hit.start_s, "peak_s": hit.peak_s, "score": hit.score, "kill_count": hit.kill_count}
            for hit in hits
        ],
    }
    (cache_dir / "pictures.json").write_text(json.dumps(payload), encoding="utf-8")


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
        unknown = fmt.get("vcodec") is None and fmt.get("acodec") is None
        if video and (has_video or unknown) and (chosen is None or (fmt.get("height") or 0) > (chosen.get("height") or 0)):
            chosen = fmt
        if not video and ((has_audio and not has_video) or unknown) and (
            chosen is None or (fmt.get("height") or fmt.get("tbr") or 0) > (chosen.get("height") or chosen.get("tbr") or 0)
        ):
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


def vod_cache_dir(config: AppConfig, vod_id: str) -> Path:
    """Stable folder for one VOD, outside the user's clip folder."""
    from clipforge.core.paths import cache_dir

    safe = "".join(ch if ch.isalnum() else "_" for ch in vod_id) or "vod"
    path = cache_dir(config.paths.settings_dirname) / "vod" / safe
    path.mkdir(parents=True, exist_ok=True)
    return path


def _section_path(cache_dir: Path | None, work: Path, start: float, end: float) -> Path:
    name = f"section_{start:.0f}_{end:.0f}.mp4"
    if cache_dir is None:
        return work / name
    return cache_dir / name


def _probe_key(config: AppConfig) -> str:
    scout = config.scout
    return sha1_text(
        str(scout.probes),
        str(scout.window_s),
        str(scout.edge_s),
        str(scout.block_s),
        str(scout.picture_s),
        str(scout.kill_window_s),
        str(scout.hud_weight),
        str(scout.kill_weight),
        str(config.sample_rate_hz),
    )


def _cached_hits(cache_dir: Path | None, config: AppConfig) -> list[ProbeHit] | None:
    if cache_dir is None:
        return None
    path = cache_dir / "probes.json"
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("key") != _probe_key(config):
        return None
    return [ProbeHit(float(item["start_s"]), float(item["peak_s"]), float(item["score"])) for item in payload.get("hits", [])]


def _cached_hud(cache_dir: Path | None, section: Path) -> float | None:
    if cache_dir is None:
        return None
    path = cache_dir / f"{section.stem}.hud"
    if not path.is_file() or not section.is_file():
        return None
    try:
        return float(path.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def _store_hud(cache_dir: Path | None, section: Path, score: float) -> None:
    if cache_dir is None:
        return
    (cache_dir / f"{section.stem}.hud").write_text(f"{score:.3f}\n", encoding="utf-8")


def _store_hits(cache_dir: Path | None, config: AppConfig, hits: list[ProbeHit]) -> None:
    if cache_dir is None:
        return
    payload = {
        "key": _probe_key(config),
        "hits": [{"start_s": hit.start_s, "peak_s": hit.peak_s, "score": hit.score} for hit in hits],
    }
    (cache_dir / "probes.json").write_text(json.dumps(payload), encoding="utf-8")


def _fetch_several(
    hits: list[ProbeHit],
    count: int,
    duration: float,
    video_url: str,
    video_headers: dict[str, str],
    work: Path,
    cache_dir: Path | None,
    config: AppConfig,
    hud: HudConfig | None,
    names: list[str],
    info: dict,
    progress,
    score_hud: bool = True,
) -> FastTake:
    """Pull the top separate fights at the same time, then join them for selection."""
    scout = config.scout
    chosen: list[tuple[float, float]] = []
    for hit in hits:
        start, end = clip_window(hit.peak_s, duration, scout.clip_s, scout.lead_s)
        if any(start < kept_end and end > kept_start for kept_start, kept_end in chosen):
            continue
        chosen.append((start, end))
        if len(chosen) >= count:
            break
    if not chosen:
        raise ClipForgeError("No fight windows were far enough apart to clip.")
    progress(f"Pulling {len(chosen)} fights")

    def pull(window: tuple[float, float]) -> Path | None:
        start, end = window
        dest = _section_path(cache_dir, work, start, end)
        try:
            if not dest.is_file() or dest.stat().st_size < 1000:
                _copy_span(video_url, video_headers, start, end - start, dest, config)
            return dest
        except ClipForgeError as exc:
            if exc.user_message == "Cancelled.":
                raise
            log_event(logger(), "scout_window_failed", start=round(start, 1))
            return None

    with ThreadPoolExecutor(max_workers=min(len(chosen), scout.parallel)) as pool:
        pulled = list(pool.map(pull, chosen))
    kept_windows = [(window, path) for window, path in zip(chosen, pulled, strict=True) if path is not None]
    if not kept_windows:
        raise ClipForgeError("No fight windows could be downloaded from that VOD.")
    chosen = [window for window, _path in kept_windows]
    paths = [path for _window, path in kept_windows]
    scored: list[tuple[float, float, Path, float]] = []
    for (start, end), path in zip(chosen, paths, strict=True):
        score = 0.0
        if hud is not None and score_hud:
            score = score_hud_clip(path, hud, names[0] if names else hud.watch_name, config, names=names)
        scored.append((start, end, path, score))
    picked = sorted(scored, key=lambda item: (item[3] > 0, item[3]), reverse=True)
    spans: list[tuple[float, float, float]] = []
    local = 0.0
    kept_paths: list[Path] = []
    best_hud = 0.0
    for start, end, path, score in picked:
        best_hud = max(best_hud, score)
        length = max(0.1, end - start)
        spans.append((start, local, length))
        local += length
        kept_paths.append(path)
    joined = (cache_dir or work) / "shortlist.mp4"
    _join(kept_paths, joined, config)
    return FastTake(
        path=joined,
        offset_s=spans[0][0],
        bytes_written=sum(path.stat().st_size for path in kept_paths),
        info=info,
        hud_score=best_hud,
        spans=tuple(spans),
    )


def _join(paths: list[Path], dest: Path, config: AppConfig) -> None:
    if len(paths) == 1:
        if paths[0] != dest:
            shutil.copyfile(paths[0], dest)
        return
    args: list[str] = []
    for path in paths:
        args.extend(["-i", str(path)])
    count = len(paths)
    joined = "".join(f"[{index}:v][{index}:a]" for index in range(count))
    graph = f"{joined}concat=n={count}:v=1:a=1[v][a]"
    run_ffmpeg(
        config,
        [
            *args,
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(dest),
        ],
        timeout=180,
    )
