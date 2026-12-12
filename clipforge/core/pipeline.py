"""The one pipeline the CLI and GUI both call."""

from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from clipforge.core.cache import Cache
from clipforge.core.config import AppConfig, config_hash
from clipforge.core.errors import ClipForgeError, TranscriptRequired, ValidationFailed, VodUnavailableError
from clipforge.core.events import EventBus, ProgressEvent
from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.progress import ProgressTracker
from clipforge.core.jobs import JobStore
from clipforge.core.logging import configure_logging, log_event, logger
from clipforge.core.paths import cache_dir
from clipforge.core.models import (
    Candidate,
    ChatLog,
    ClipEdit,
    ClipMetadata,
    EDL,
    JobRequest,
    LayoutPlan,
    MediaProbe,
    RunSummary,
    SignalBundle,
    Transcript,
    VodMetadata,
    WordToken,
)
from clipforge.core.util import file_signature, sha1_text
from clipforge.edit.captions import align_caption_words, chunk_words, default_caption_placement, default_hook_placement, write_ass, write_srt
from clipforge.edit.deadair import silence_spans, trim_cuts
from clipforge.edit.edl import apply_output_trim, apply_word_cuts, guard_window, make_edl, shift_edl
from clipforge.edit.facecam import detect_facecam, load_profile
from clipforge.edit.outro import render_card
from clipforge.edit.reframe import choose_layout
from clipforge.edit.remap import output_to_source, remap_words, source_to_output
from clipforge.edit.sensitive import bleep_ranges, cut_ranges, find_flags, mask_words, resolve_action, term_list
from clipforge.ingest.chat import download_chat_gql, load_chat
from clipforge.ingest.downloader import TwitchDownloaderCLI, YtDlpDownloader
from clipforge.ingest.local_file import ensure_free_space, estimate_bytes, extract_wav
from clipforge.ingest.probe import probe_media
from clipforge.ingest.twitch_meta import download_avatar, fetch_helix, metadata_from_info, metadata_from_url_only
from clipforge.ingest.fast_take import vod_cache_dir
from clipforge.ingest.urlparse import looks_like_twitch_url, normalize_twitch_url, parse_twitch_url
from clipforge.output.metadata import build_metadata, write_clip_files, write_index
from clipforge.output.report import write_reports
from clipforge.render.encode import concat_body_outro, render_body, render_outro_video
from clipforge.render.hw import choose_encoder
from clipforge.render.loudness import correct_loudness
from clipforge.render.validate import validate_output
from clipforge.select.candidates import length_bounds, select_candidates
from clipforge.select.llm import judge_json, make_client
from clipforge.signals.audio import analyze_audio
from clipforge.signals.fights import apply_game, favor_fights, strongest_spans
from clipforge.signals.hud import read_hud_clip, score_hud_clip
from clipforge.signals.chat_signals import chat_series, estimate_lag, shift_earlier
from clipforge.signals.fuse import combo_series, fuse, pick_peaks
from clipforge.signals.series import hold_resample, robust_z, samples_for, to_series
from clipforge.signals.transcript import speech_mask_from_words, transcript_series
from clipforge.signals.visual import visual_series
from clipforge.signals.whisper_backend import transcribe

_STAGE_ORDER = ["ingest", "signals", "select", "edit", "render", "output"]


class Pipeline:
    """Run every stage, emit progress, and resume from cached artifacts."""

    def __init__(self, config: AppConfig, on_event=None, downloader: YtDlpDownloader | None = None) -> None:
        self.config = config
        self.bus = EventBus(on_event)
        self.downloader = downloader or YtDlpDownloader()
        self._cancel = False
        self._progress = ProgressTracker(config.progress)
        self._job_id = ""
        self._render_done = 0
        self._render_total = 1
        self._vod_shift = 0.0
        self._preset_hud = 0.0
        self._hud_already = False
        self._render_retried = False
        self._render_lock = threading.Lock()
        self._watch_names: list[str] = []
        self._spans: list[tuple[float, float, float]] = []
        self._transcript_cache: Path | None = None
        self._pending_hud = None
        self._encoder_future = None
        self._whisper_future = None
        self._warmup_pool: ThreadPoolExecutor | None = None
        self._destination_before: set[str] | None = None
        self._source_folder: Path | None = None
        self._source_before: set[str] | None = None
        self._run_succeeded = False
        self._resume_job = False
        self._pick_seed = 0

    def _music_mix(self, request: JobRequest, cfg: AppConfig, candidate: Candidate, edl: EDL):
        """Background music for one clip. Off returns before any library scan."""
        if not request.options.background_music:
            return None, ""
        from clipforge.audio.session import choose_mix

        return choose_mix(
            cfg,
            enabled=True,
            duration_s=edl.duration_s,
            game=request.options.game,
            category=candidate.judgement.primary_category,
            hook=candidate.judgement.hook_title,
            music_level=request.options.music_level,
            source_level=request.options.source_audio_level,
            folder=request.options.music_folder,
        )

    def cancel(self) -> None:
        """Ask the current run to stop between stages."""
        self._cancel = True
        from clipforge.core.ffmpeg import kill_running
        from clipforge.ingest.downloader import request_cancel

        request_cancel()
        kill_running()

    def run(self, request: JobRequest, job_id: str | None = None) -> RunSummary:
        """Execute the request. A previous job id resumes that row."""
        destination = Path(request.destination)
        destination.mkdir(parents=True, exist_ok=True)
        from clipforge.core.paths import purge_stale_cache

        purge_stale_cache(self.config.paths.settings_dirname, self.config.paths.cache_keep_s)
        self._destination_before = _listing(destination)
        self._source_folder: Path | None = None
        self._source_before: set[str] | None = None
        self._run_succeeded = False
        self._cache_root = cache_dir(self.config.paths.settings_dirname)
        store = JobStore(self._cache_root / "jobs.sqlite")
        self._resume_job = bool(job_id)
        if job_id:
            existing = store.get(job_id)
            if existing is None:
                raise ClipForgeError(f"No job {job_id} in {destination}.")
            request = JobRequest.model_validate_json(existing.request_json)
            record_id = job_id
        else:
            record_id = store.create(request.model_dump()).id
        from clipforge.ingest.downloader import clear_cancel

        if self._cancel:
            raise ClipForgeError("Cancelled.")
        clear_cancel()
        configure_logging(self._cache_root / "clipforge.log", term_list(self.config))
        summaries: list[RunSummary] = []
        sources = list(request.files)
        if request.url:
            sources = [normalize_twitch_url(request.url), *sources]
        sources = [normalize_twitch_url(source) if looks_like_twitch_url(source) else source for source in sources]
        if not sources:
            raise ClipForgeError("Add a Twitch URL or at least one video file.")
        self._job_id = record_id
        self._progress.reset()
        try:
            for index, source in enumerate(sources):
                self._check()
                self._progress.set_sources(index, len(sources))
                summaries.append(self._run_source(request, source, record_id, store))
            summary = summaries[-1]
            store.update(record_id, status="done", stage="done", result=summary.model_dump())
            self._run_succeeded = True
            return summary
        except Exception as exc:
            log_path = self._cache_root / "clipforge.log"
            message = exc.user_message if isinstance(exc, ClipForgeError) else f"The run failed. The log is {log_path}."
            log_event(logger(), "job_failed", error=type(exc).__name__)
            logger().exception("job failed")
            store.update(record_id, status="error", error=message)
            if isinstance(exc, ClipForgeError):
                raise
            raise ClipForgeError(message) from exc
        finally:
            self._clean_destination(destination, succeeded=self._run_succeeded)

    def _run_source(self, request: JobRequest, source: str, job_id: str, store: JobStore) -> RunSummary:
        started = time.monotonic()
        stage_times: dict[str, float] = {}
        warnings: list[str] = []
        options = request.options
        cfg = apply_game(self.config, options.game)
        if options.sensitivity is not None:
            cfg.selection.sensitivity = options.sensitivity
        if options.test_one:
            cfg.selection.max_clips = 3
            cfg.selection.max_transcript_spans = 3
        elif options.max_clips is not None:
            cfg.selection.max_clips = options.max_clips
        if options.filler_cut is not None:
            cfg.edit.filler_cut_enabled = options.filler_cut
        self._vod_shift = 0.0
        self._preset_hud = 0.0
        self._hud_already = False
        self._render_retried = False
        self._watch_names = []
        self._spans = []
        self._transcript_cache = None
        if cfg.output.shared is not None:
            cfg.platforms = {**cfg.platforms, cfg.output.shared.key: cfg.output.shared}

        t0 = time.monotonic()
        self._emit(job_id, "ingest", "Reading the source", 0.0)
        meta, media_path, probe, chat, downloaded, saved = self._ingest(request, source, cfg, warnings)
        stage_times["ingest"] = time.monotonic() - t0
        login = options.streamer_login or meta.login
        if not login:
            raise ClipForgeError("A streamer username is required for local files so the outro can credit them.")
        meta.login = login
        if not meta.display_name:
            meta.display_name = login
        vod_id = meta.vod_id or f"local-{sha1_text(str(media_path))[:8]}"
        meta.vod_id = vod_id
        from clipforge.output.layout import videos_root

        folder = videos_root(Path(request.destination))
        existed = folder.is_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if self._source_folder is None:
            self._source_folder = folder
            self._source_before = {str(path.relative_to(folder)) for path in folder.rglob("*")} if existed else set()
        run_dir = self._cache_root / "jobs" / job_id
        run_dir.mkdir(parents=True, exist_ok=True)
        self._pick_seed = self._load_seed(run_dir)
        if meta.url and meta.vod_id:
            work = vod_cache_dir(cfg, meta.vod_id) / "work"
        else:
            work = run_dir / "_work"
        work.mkdir(parents=True, exist_ok=True)
        cache = Cache(work, Cache.make_key(file_signature(media_path) if media_path.is_file() else source, config_hash(cfg), options.model_dump_json()))
        store.mark_stage(job_id, "ingest", "done", {"run_dir": str(run_dir)})
        self._emit(job_id, "ingest", "Source is ready", 1.0)

        t0 = time.monotonic()
        self._emit(
            job_id,
            "signals",
            "Finding fights in the sound" if probe.video is None else "Measuring audio, chat, and picture",
            0.0,
        )
        features, transcript, bundle, duration = self._signals(media_path, probe, chat, options, cfg, cache, warnings)
        stage_times["signals"] = time.monotonic() - t0
        self._emit(job_id, "signals", "Signals ready", 1.0, chat_lag=bundle.chat_lag_s)

        t0 = time.monotonic()
        self._emit(job_id, "select", "Choosing moments", 0.0)
        platforms = [cfg.output.shared.key] if cfg.output.shared is not None else (options.platforms or list(cfg.platforms))
        min_len, max_len = length_bounds(cfg, platforms, options.min_length_s, options.max_length_s)
        want = cfg.selection.max_clips or 1
        if not options.test_one:
            cfg.selection.max_clips = want + max(0, cfg.scout.spares)
        kept, review = self._select(features, transcript, chat, cfg, duration, platforms, min_len, max_len, options, login, cache)
        from clipforge.select.blocks import bind_candidates, overlaps, used_ranges

        kept = bind_candidates(kept, self._spans, cfg.scout.block_max_s, min_len)
        review = bind_candidates(review, self._spans, cfg.scout.block_max_s, min_len)
        taken = used_ranges(cfg.paths.settings_dirname, meta.vod_id or "")
        fresh = []
        for candidate in kept:
            start = self._vod_time(candidate.start)
            end = self._vod_time(candidate.end)
            if overlaps(start, end, taken):
                review.append(candidate.model_copy(update={"review_only": True, "reject_reason": "already_clipped"}))
                continue
            fresh.append(candidate)
        kept = fresh
        kept = sorted(
            kept,
            key=lambda item: (item.kill_count, item.hud_score, item.action_score, item.score),
            reverse=True,
        )
        if len(kept) > want:
            review.extend(item.model_copy(update={"review_only": True}) for item in kept[want:])
            kept = sorted(kept[:want], key=lambda item: item.punchline_ts)

        def _used(candidate: Candidate) -> bool:
            return overlaps(self._vod_time(candidate.start), self._vod_time(candidate.end), taken)

        def _kept_overlap(candidate: Candidate, filled: list[Candidate]) -> bool:
            start = self._vod_time(candidate.start)
            end = self._vod_time(candidate.end)
            return any(
                overlaps(start, end, [(self._vod_time(item.start), self._vod_time(item.end))])
                for item in filled
            )

        from clipforge.select.blocks import fill_to_count

        kept = fill_to_count(kept, review, want, overlaps_used=_used, overlaps_kept=_kept_overlap)
        kept = sorted(kept, key=lambda item: item.punchline_ts)
        if not kept and meta.clip_slug and review:
            chosen = max(review, key=lambda item: item.score)
            kept = [
                chosen.model_copy(
                    update={
                        "review_only": False,
                        "judgement": chosen.judgement.model_copy(update={"keep": True, "reject_reason": None}),
                    }
                )
            ]
            warnings.append("That link is already one clip, so it was kept even though the hunt score was low.")
        stage_times["select"] = time.monotonic() - t0
        self._emit(job_id, "select", f"{len(kept)} clips kept", 1.0)

        encoder = self._encoder_name(cfg)
        profile = load_profile(login)
        facecam = profile.facecam or (detect_facecam(media_path, cfg) if probe.video is not None else None)
        layout = choose_layout(probe, facecam, cfg, options.layout or profile.layout)
        for note in layout.warnings:
            warnings.append(note)
        outro_s = self._outro_seconds(options)
        if outro_s > 0:
            cfg.outro.duration_s = outro_s
        rendered: list[ClipMetadata] = []
        thumbs: dict[tuple[int, str], str] = {}
        t0 = time.monotonic()
        tasks = []
        kept_n = max(1, len(kept))
        for index, candidate in enumerate(kept):
            self._emit(job_id, "edit", f"Cutting clip {index + 1} of {len(kept)}", index / kept_n)
            prepared = self._prepare_candidate(candidate, transcript, features, cfg, layout, media_path, work, min_len)
            if prepared is None:
                review.append(candidate.model_copy(update={"review_only": True, "reject_reason": "sensitive_drop"}))
                continue
            tasks.append(prepared)
        if probe.video is None and request.url and tasks:
            self._emit(job_id, "edit", f"Downloading {len(tasks)} fights", 0.5)
            probe = self._attach_fight_video(request, tasks, work, cfg)
            facecam = profile.facecam or detect_facecam(Path(tasks[0]["media"]), cfg)
            layout = choose_layout(probe, facecam, cfg, options.layout or profile.layout)
            for task in tasks:
                task["layout"] = layout
        tasks = self._keep_visible_fights(tasks, options, cfg, job_id)
        self._emit(job_id, "edit", f"Editing {len(tasks)} clips", 1.0)
        workers = cfg.jobs.parallel_renders or max(1, min(4, (os.cpu_count() or 2) // 2))
        self._render_done = 0
        self._render_total = max(1, len(tasks) * max(1, len(platforms)))
        self._emit(job_id, "render", "Rendering the vertical clips", 0.0)

        def _collect(future_result: tuple[list[ClipMetadata], dict[tuple[int, str], str]]) -> None:
            clips, shot = future_result
            rendered.extend(clips)
            thumbs.update(shot)

        self._platform_counts: dict[str, int] = {}
        if workers == 1 or len(tasks) <= 1:
            for task in tasks:
                self._check()
                self._render_task(task, request, meta, cfg, encoder, platforms, outro_s, run_dir, warnings, _collect)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [
                    pool.submit(self._render_one, task, request, meta, cfg, encoder, platforms, outro_s, run_dir)
                    for task in tasks
                ]
                for future in as_completed(futures):
                    self._check()
                    try:
                        _collect(future.result())
                    except ClipForgeError as exc:
                        if exc.user_message == "Cancelled.":
                            raise
                        warnings.append(exc.user_message)
                        log_event(logger(), "clip_failed", error=exc.user_message)
                    except Exception as exc:
                        warnings.append("One clip failed and the rest kept going.")
                        log_event(logger(), "clip_failed", error=type(exc).__name__)
        tried = {(round(task["candidate"].start, 1), round(task["candidate"].end, 1)) for task in tasks}
        while self._finished_clip_count(rendered) < want and not options.test_one:
            nxt = None
            for candidate in sorted(
                review,
                key=lambda item: (item.kill_count, item.hud_score, item.action_score, item.score),
                reverse=True,
            ):
                key = (round(candidate.start, 1), round(candidate.end, 1))
                if key in tried:
                    continue
                start = self._vod_time(candidate.start)
                end = self._vod_time(candidate.end)
                if any(overlaps(start, end, [(item.source_start_s, item.source_end_s)]) for item in rendered):
                    continue
                nxt = candidate.model_copy(update={"review_only": False, "clip_id": len(tried) + 1})
                break
            if nxt is None:
                break
            tried.add((round(nxt.start, 1), round(nxt.end, 1)))
            prepared = self._prepare_candidate(nxt, transcript, features, cfg, layout, media_path, work, min_len)
            if prepared is None:
                continue
            self._render_task(prepared, request, meta, cfg, encoder, platforms, outro_s, run_dir, warnings, _collect)
        if not rendered:
            detail = warnings[-1] if warnings else "No clip could be finished."
            raise ClipForgeError(detail)
        stage_times["render"] = time.monotonic() - t0
        self._emit(job_id, "render", "Renders finished", 1.0)
        self._write_review(review, run_dir)
        if self._vod_shift and meta.duration_s:
            duration = meta.duration_s
        summary = RunSummary(
            job_id=job_id,
            source=meta.url or str(media_path),
            mode=options.mode,
            streamer=login,
            vod_id=meta.vod_id,
            duration_s=duration,
            signals=sorted(bundle.series),
            chat_available=bool(chat.messages),
            llm_provider=options.llm_provider,
            bytes_downloaded=downloaded,
            bytes_saved=saved,
            stage_seconds=stage_times,
            warnings=warnings,
            clips_rendered=len(rendered),
            clips_review=len(review),
        )
        summary.stage_seconds["total"] = time.monotonic() - started
        write_index(run_dir / "index.csv", rendered)
        write_reports(run_dir, summary, rendered, review, thumbs)
        (run_dir / "run_summary.json").write_text(summary.model_dump_json(indent=2) + "\n", encoding="utf-8")
        self._clean_destination(Path(request.destination))
        self._emit(job_id, "output", str(Path(request.destination)), 1.0)
        return summary

    def _attach_fight_video(self, request: JobRequest, tasks: list[dict], work: Path, cfg: AppConfig) -> MediaProbe:
        """Download picture and sound for each chosen fight, not the rest of the VOD."""
        cookies = Path(request.options.cookies_file) if request.options.cookies_file else None
        url = request.url or ""
        pad = cfg.tools.section_render_pad_s
        total = max(1, len(tasks))
        for index, task in enumerate(tasks, start=1):
            self._check()
            edl: EDL = task["edl"]
            start = max(0.0, edl.source_start - pad)
            end = edl.source_end + pad
            expected = estimate_bytes(max(0.1, end - start), cfg.tools.bitrate_fallback_bps, cfg, clips=0)
            dest = work / f"take_{task['candidate'].clip_id}.mp4"

            def _fight_progress(done: float, index=index, total=total) -> None:
                self._emit(
                    self._job_id,
                    "edit",
                    f"Downloading fight {index} of {total}",
                    0.5 + 0.5 * ((index - 1) + done) / total,
                )

            self._emit(self._job_id, "edit", f"Downloading fight {index} of {total}", 0.5 + 0.5 * (index - 1) / total)
            result = self._download_watched(
                url,
                dest,
                fmt=cfg.tools.ytdlp_format_skim_video,
                sections=[(start, end)],
                cookies=cookies,
                config=cfg,
                expected_bytes=expected,
                on_bytes=_fight_progress,
            )
            task["media"] = Path(result.path)
            task["time_offset"] = start
            task["edl"] = shift_edl(edl, start)
            (work / f"edl_{task['candidate'].clip_id}.json").write_text(task["edl"].model_dump_json(indent=2) + "\n", encoding="utf-8")
        return probe_media(Path(tasks[0]["media"]), cfg)

    def _keep_visible_fights(self, tasks: list[dict], options, cfg: AppConfig, job_id: str) -> list[dict]:
        """Prefer a stacked kill feed, a cluster of red minimap dots, or the watched name."""
        profile = cfg.games.get(options.game or "")
        hud = profile.hud if profile is not None else None
        if hud is not None and tasks:
            from clipforge.signals.hud import watch_names

            name = (self._watch_names or watch_names(options.streamer_login, hud.watch_name) or [""])[0]
            extra_names = self._watch_names or watch_names(options.streamer_login, hud.watch_name)
            for task in tasks:
                edl = task["edl"]
                if task.get("time_offset") is not None:
                    start, end = 0.0, None
                else:
                    start, end = float(edl.source_start), float(edl.source_end)
                reading = read_hud_clip(
                    Path(task["media"]), hud, name, cfg, start_s=start, end_s=end, names=extra_names
                )
                task["hud_score"] = reading.score
                task["kill_count"] = reading.kill_count
                task["candidate"] = task["candidate"].model_copy(
                    update={"hud_score": reading.score, "kill_count": reading.kill_count}
                )
            from clipforge.select.candidates import vary_rank

            ranked = vary_rank(
                tasks,
                lambda item: item.get("kill_count", 0) * cfg.scoring.kill_rank_weight
                + item["hud_score"] * cfg.scoring.hud_rank_weight
                + item["candidate"].score,
                cfg.selection.score_jitter,
                getattr(self, "_pick_seed", 0),
            )
            visible = [item for item in ranked if item["hud_score"] > 0 or item.get("kill_count", 0) > 0]
            quiet = [item for item in ranked if item not in visible]
            tasks = visible + quiet if visible else quiet
            best = tasks[0]["hud_score"] if tasks else 0
            if best > 0:
                self._emit(job_id, "select", "Kill feed or minimap shows a fight", 1.0)
            else:
                self._emit(job_id, "select", "No stacked kill feed in these looks. Using the loudest fight.", 1.0)
        if options.test_one:
            tasks = tasks[:1]
        return tasks

    def _ingest_fast(self, request: JobRequest, source: str, parsed, cfg: AppConfig, warnings: list[str]):
        """One fight: short listening windows, then a single picture. The rest of the VOD is not downloaded."""
        from clipforge.ingest.fast_take import fetch_fast_take, streamer_names
        from clipforge.signals.hud import watch_names

        cookies = Path(request.options.cookies_file) if request.options.cookies_file else None
        profile = cfg.games.get(request.options.game or "")
        hud = profile.hud if profile is not None else None
        watch = hud.watch_name if hud is not None else ""
        work = self._cache_root / "incoming"
        work.mkdir(parents=True, exist_ok=True)
        needed = estimate_bytes(cfg.scout.clip_s, cfg.tools.bitrate_fallback_bps, cfg, clips=1)
        ensure_free_space(Path(request.destination), needed, cfg, full_download=False)
        cfg.whisper.beam_size = cfg.scout.beam_size
        cfg.whisper.model = cfg.scout.whisper_model
        self._start_warmup(cfg, request)
        cfg.encode.measure_loudness = cfg.scout.measure_loudness
        cfg.encode.concat_copy = cfg.scout.concat_copy
        shared = cfg.output.shared
        need = (shared.max_length_s if shared is not None else cfg.selection.clip_max_s) + cfg.selection.lead_max_s
        cfg.scout.clip_s = min(cfg.scout.block_max_s, max(cfg.scout.clip_s, need))
        cfg.selection.transcript_pad_s = max(cfg.selection.transcript_pad_s, cfg.scout.clip_s)
        wanted = 1 if request.options.test_one else (request.options.max_clips or cfg.scout.windows)
        cfg.selection.max_transcript_spans = max(1, wanted)
        cfg.selection.max_clips = 1 if request.options.test_one else wanted
        pull = wanted if request.options.test_one else wanted + max(0, cfg.scout.spares)

        seen = {"n": 0}
        parts = cfg.progress.ingest_parts

        def progress(message: str) -> None:
            seen["n"] += 1
            done = min(0.95, seen["n"] / 8)
            self._emit(self._job_id, "ingest", message, parts.meta + parts.download * done)

        vod_dir = vod_cache_dir(cfg, parsed.vod_id or parsed.clip_slug or "vod")
        take = fetch_fast_take(
            self.downloader,
            source,
            work,
            cfg,
            cookies,
            hud,
            watch_names(request.options.streamer_login, watch),
            progress,
            count=pull,
            cache_dir=vod_dir,
            score_hud=False,
            seed=getattr(self, "_pick_seed", 0),
        )
        self._pending_hud = (Path(take.path), hud, list(streamer_names(take.info, request.options.streamer_login, watch)))
        self._vod_shift = take.offset_s
        self._spans = list(take.spans)
        span_key = sha1_text(*(f"{start:.1f}:{length:.1f}" for start, _local, length in take.spans))[:10]
        self._transcript_cache = vod_dir / f"transcript_{span_key}_{wanted}.json"
        self._preset_hud = take.hud_score
        self._hud_already = False
        media = Path(take.path)
        probe = probe_media(media, cfg)
        warnings.extend(probe.warnings)
        warnings.append("Chat replay was too thin to rank fights, so moments came from the soundtrack.")
        meta = metadata_from_info(parsed, take.info)
        self._watch_names = streamer_names(take.info, request.options.streamer_login, watch)
        if request.options.streamer_login:
            meta.login = request.options.streamer_login
        saved = 0
        if meta.duration_s:
            saved = max(0, estimate_bytes(meta.duration_s, cfg.tools.bitrate_fallback_bps, cfg, clips=0) - take.bytes_written)
        return meta, media, probe, ChatLog(source="none"), take.bytes_written, saved

    def _ingest(self, request: JobRequest, source: str, cfg: AppConfig, warnings: list[str]):
        path = Path(source)
        if path.is_file():
            probe = probe_media(path, cfg)
            warnings.extend(probe.warnings)
            needed = estimate_bytes(probe.duration_s, probe.bit_rate, cfg)
            ensure_free_space(Path(request.destination), needed, cfg, full_download=False)
            parts = cfg.progress.ingest_parts
            self._emit(self._job_id, "ingest", "Reading the local file", parts.meta + parts.download)
            chat = self._chat(None, request, cfg, warnings)
            meta = VodMetadata(
                url=None,
                duration_s=probe.duration_s,
                login=request.options.streamer_login or "",
                source="file",
            )
            self._emit(self._job_id, "ingest", "Source file is ready", 1.0)
            return meta, path, probe, chat, 0, 0
        parsed = parse_twitch_url(source)
        source = parsed.url
        if request.options.mode != "full_download":
            try:
                return self._ingest_fast(request, source, parsed, cfg, warnings)
            except ClipForgeError as exc:
                if exc.user_message == "Cancelled." or isinstance(exc, VodUnavailableError):
                    raise
                warnings.append(f"The fast listen failed ({exc.user_message}). Trying the slower path.")
                log_event(logger(), "scout_fallback", error=exc.user_message)
                self._vod_shift = 0.0
                self._spans = []
                self._hud_already = False
                self._transcript_cache = None
        cookies = Path(request.options.cookies_file) if request.options.cookies_file else None
        meta = fetch_helix(parsed, cfg)
        info = None
        if meta is None:
            try:
                info = self.downloader.extract_info(source, cookies)
                meta = metadata_from_info(parsed, info)
            except Exception as exc:
                if isinstance(exc, ClipForgeError):
                    raise
                meta = metadata_from_url_only(parsed)
                warnings.append("Metadata could not be fetched. The outro will only know the username you typed.")
        if request.options.streamer_login:
            meta.login = request.options.streamer_login
        full = request.options.mode == "full_download"
        needed = estimate_bytes(meta.duration_s or 0, cfg.tools.bitrate_fallback_bps, cfg)
        ensure_free_space(Path(request.destination), needed, cfg, full_download=full)
        work = self._cache_root / "incoming"
        work.mkdir(parents=True, exist_ok=True)
        dest = work / ("source.mp4" if full else "analysis.m4a")
        fmt = cfg.tools.ytdlp_format_full if full else cfg.tools.ytdlp_format_skim_audio
        parts = cfg.progress.ingest_parts
        self._emit(self._job_id, "ingest", "Metadata is ready", parts.meta)
        download_message = (
            "Downloading the whole video" if full else "Downloading the sound first. Picture comes back only for the fights."
        )
        expected = estimate_bytes(meta.duration_s or 0, cfg.tools.bitrate_fallback_bps, cfg, clips=0)

        def _download_progress(done: float) -> None:
            self._emit(self._job_id, "ingest", download_message, parts.meta + parts.download * done)

        self._emit(self._job_id, "ingest", download_message, parts.meta)
        try:
            result = self._download_watched(
                source,
                dest,
                fmt=fmt,
                sections=None,
                cookies=cookies,
                config=cfg,
                merge=full,
                expected_bytes=expected,
                on_bytes=_download_progress,
            )
        except Exception as exc:
            if isinstance(exc, ClipForgeError) and exc.user_message == "Cancelled.":
                raise
            secondary = TwitchDownloaderCLI(cfg)
            if parsed.vod_id and secondary.available():
                result = secondary.download_video(parsed.vod_id, dest, quality="source" if full else "worst")
            else:
                raise
        media = Path(result.path)
        self._emit(self._job_id, "ingest", "Checking the download", parts.meta + parts.download)
        probe = probe_media(media, cfg, allow_audio_only=not full)
        warnings.extend(probe.warnings)
        self._emit(self._job_id, "ingest", "Reading chat", parts.meta + parts.download + parts.probe)
        chat = self._chat(parsed.vod_id, request, cfg, warnings)
        saved = 0
        if not full and meta.duration_s:
            saved = max(0, estimate_bytes(meta.duration_s, cfg.tools.bitrate_fallback_bps, cfg, clips=0) - result.bytes_written)
        return meta, media, probe, chat, result.bytes_written, saved

    def _chat(self, vod_id: str | None, request: JobRequest, cfg: AppConfig, warnings: list[str]) -> ChatLog:
        if request.options.test_one and not request.options.chat_path:
            warnings.append("Chat is skipped for the one-clip test.")
            return ChatLog(source="none")
        if request.options.chat_path:
            return load_chat(Path(request.options.chat_path), request.options.chat_offset_s)
        if vod_id:
            secondary = TwitchDownloaderCLI(cfg)
            dest = self._cache_root / "incoming" / "chat.json"
            if secondary.available():
                try:
                    secondary.download_chat(vod_id, dest)
                    return load_chat(dest, request.options.chat_offset_s)
                except Exception:
                    log_event(logger(), "chat_cli_failed")
            gql = download_chat_gql(vod_id, dest, cfg)
            if gql is not None:
                return gql
        warnings.append("Chat was unavailable. Detection used audio and the transcript only.")
        return ChatLog(source="none")

    def _signals(self, media: Path, probe: MediaProbe, chat: ChatLog, options, cfg: AppConfig, cache: Cache, warnings: list[str]):
        signals_path = cache.path("signals.json")
        transcript_path = cache.path("transcript.json")
        if cache.stage_done("signals") and signals_path.is_file() and transcript_path.is_file():
            bundle = SignalBundle.model_validate_json(signals_path.read_text(encoding="utf-8"))
            transcript = Transcript.model_validate_json(transcript_path.read_text(encoding="utf-8"))
            features = {name: np.asarray(series.values, dtype=np.float64) for name, series in bundle.series.items()}
            self._emit(self._job_id, "signals", "Signals ready", 1.0)
            return features, transcript, bundle, bundle.duration_s
        wav = cache.path("audio.wav")
        self._emit(self._job_id, "signals", "Extracting audio", 0.05)
        extract_wav(media, wav, probe, cfg, options.audio_track)
        self._emit(self._job_id, "signals", "Measuring the sound", 0.12)
        raw = analyze_audio(wav, cfg, progress=lambda done: self._emit(self._job_id, "signals", "Measuring the sound", 0.12 + 0.28 * done))
        duration = float(raw.pop("duration_s")[0])
        if probe.video is None:
            count = samples_for(duration, cfg.sample_rate_hz)
            raw.update({name: np.zeros(count) for name in ("visual_motion", "visual_static", "visual_cut")})
            self._emit(self._job_id, "signals", "Picture is skipped for this source", 0.55)
        else:
            self._emit(self._job_id, "signals", "Measuring the picture", 0.40)
            with ThreadPoolExecutor(max_workers=3) as pool:
                visual_future = pool.submit(
                    visual_series,
                    media,
                    duration,
                    cfg,
                    lambda done: self._emit(self._job_id, "signals", "Measuring the picture", 0.40 + 0.20 * done),
                )
                transcript_future = pool.submit(self._transcript, options, wav, raw, duration, cfg, warnings)
                hud_future = pool.submit(self._score_pending_hud, cfg) if self._pending_hud is not None else None
                raw.update(visual_future.result())
                transcript = transcript_future.result()
                if hud_future is not None:
                    hud_future.result()
            if chat.messages:
                chat_raw = chat_series(chat, duration, cfg)
                lag = estimate_lag(raw["audio_loudness"], chat_raw["chat_rate"], cfg)
                for name, values in chat_raw.items():
                    raw[name] = shift_earlier(values, lag, cfg.sample_rate_hz)
            else:
                lag = None
            self._emit(self._job_id, "signals", "Reading speech", 0.62)
            raw.update(transcript_series(transcript, duration, cfg))
            self._emit(self._job_id, "signals", "Combining the signals", 0.94)
            score = fuse({key: value for key, value in raw.items() if key in {
                "audio_loudness", "audio_onset", "audio_shout", "audio_burst", "chat_rate", "chat_burst", "chat_emote",
                "chat_caps", "transcript_excitement", "transcript_rate", "visual_motion", "visual_cut",
            }}, cfg)
            if cfg.selection.favor_fights:
                score = favor_fights(score, raw["audio_burst"], raw.get("speech_energy"))
            raw["fused"] = score
            raw["combo"] = combo_series(raw, cfg)
            features = self._scoring_features(raw, transcript, duration, cfg)
            series = {name: to_series(name, values, cfg.sample_rate_hz) for name, values in features.items()}
            bundle = SignalBundle(duration_s=duration, sample_rate_hz=cfg.sample_rate_hz, series=series, chat_lag_s=lag)
            signals_path.write_text(bundle.model_dump_json(), encoding="utf-8")
            transcript_path.write_text(transcript.model_dump_json(), encoding="utf-8")
            cache.mark("signals")
            return features, transcript, bundle, duration
        if chat.messages:
            chat_raw = chat_series(chat, duration, cfg)
            lag = estimate_lag(raw["audio_loudness"], chat_raw["chat_rate"], cfg)
            for name, values in chat_raw.items():
                raw[name] = shift_earlier(values, lag, cfg.sample_rate_hz)
        else:
            lag = None
        self._emit(self._job_id, "signals", "Reading speech", 0.62)
        transcript = self._transcript(options, wav, raw, duration, cfg, warnings)
        raw.update(transcript_series(transcript, duration, cfg))
        self._emit(self._job_id, "signals", "Combining the signals", 0.94)
        score = fuse({key: value for key, value in raw.items() if key in {
            "audio_loudness", "audio_onset", "audio_shout", "audio_burst", "chat_rate", "chat_burst", "chat_emote",
            "chat_caps", "transcript_excitement", "transcript_rate", "visual_motion", "visual_cut",
        }}, cfg)
        if cfg.selection.favor_fights:
            score = favor_fights(score, raw["audio_burst"], raw.get("speech_energy"))
        raw["fused"] = score
        raw["combo"] = combo_series(raw, cfg)
        features = self._scoring_features(raw, transcript, duration, cfg)
        series = {name: to_series(name, values, cfg.sample_rate_hz) for name, values in features.items()}
        bundle = SignalBundle(duration_s=duration, sample_rate_hz=cfg.sample_rate_hz, series=series, chat_lag_s=lag)
        signals_path.write_text(bundle.model_dump_json(), encoding="utf-8")
        transcript_path.write_text(transcript.model_dump_json(), encoding="utf-8")
        cache.mark("signals")
        return features, transcript, bundle, duration

    def _transcript(self, options, wav: Path, raw: dict, duration: float, cfg: AppConfig, warnings: list[str]) -> Transcript:
        if not self._needs_transcript(options):
            log_event(logger(), "transcript_skipped", reason="captions_off")
            return Transcript(words=[], language=cfg.whisper.language, source="skipped")
        cached = self._transcript_cache
        source_transcript = Path(options.transcript_path) if options.transcript_path else cached
        transcript_ready = source_transcript is not None and source_transcript.is_file()
        if self._whisper_future is not None and not transcript_ready:
            try:
                self._whisper_future.result()
            except Exception:
                log_event(logger(), "whisper_warmup_failed")
        if source_transcript is not None and source_transcript.is_file():
            transcript = Transcript.model_validate_json(source_transcript.read_text(encoding="utf-8"))
            words = [word.model_copy(update={"index": index}) for index, word in enumerate(transcript.words)]
            return transcript.model_copy(update={"words": words})
        if cfg.selection.favor_fights:
            preliminary = fuse({"audio_burst": raw["audio_burst"], "audio_onset": raw["audio_onset"], "audio_shout": raw["audio_shout"]}, cfg)
        else:
            preliminary = fuse({"audio_loudness": raw["audio_loudness"], "audio_shout": raw["audio_shout"], "audio_onset": raw["audio_onset"]}, cfg)
        peaks = pick_peaks(preliminary, cfg)
        spans = strongest_spans(
            peaks,
            preliminary,
            cfg.sample_rate_hz,
            cfg.selection.max_transcript_spans,
            cfg.selection.transcript_pad_s,
            duration,
        ) or None
        if spans is None:
            warnings.append("No energy peaks were found before transcription.")
        try:
            transcript = transcribe(
                wav,
                cfg,
                spans if options.mode == "smart_skim" else None,
                progress=lambda done: self._emit(self._job_id, "signals", "Reading speech", 0.62 + 0.30 * done),
            )
            if cached is not None:
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.write_text(transcript.model_dump_json(), encoding="utf-8")
            return transcript
        except TranscriptRequired:
            raise
        except Exception as exc:
            raise TranscriptRequired(f"Transcription failed: {exc}") from exc

    def _scoring_features(self, raw: dict, transcript: Transcript, duration: float, cfg: AppConfig) -> dict[str, np.ndarray]:
        count = samples_for(duration, cfg.sample_rate_hz)
        window = int(round(cfg.signals.baseline_window_s * cfg.sample_rate_hz))
        features: dict[str, np.ndarray] = {}
        for name in ("audio_loudness", "audio_onset", "audio_shout", "chat_rate", "chat_burst", "transcript_excitement", "visual_motion"):
            if name not in raw:
                continue
            values = hold_resample(raw[name], count)
            features[name] = robust_z(values, window, cfg.signals.mad_scale, cfg.signals.mad_epsilon)
        for name in ("silence", "music", "visual_static"):
            if name in raw:
                features[name] = hold_resample(raw[name], count)
        energy = hold_resample(raw.get("speech_energy", np.zeros(1)), count)
        words = speech_mask_from_words(transcript, duration, cfg.sample_rate_hz)
        speech = np.maximum(energy, hold_resample(words, count))
        features["speech"] = speech
        features["speech_energy"] = speech
        features["combo"] = hold_resample(raw.get("combo", np.zeros(1)), count)
        features["fused"] = hold_resample(raw.get("fused", np.zeros(1)), count)
        if "audio_burst" in raw:
            features["audio_burst"] = hold_resample(raw["audio_burst"], count)
        return features

    def _select(self, features, transcript, chat, cfg, duration, platforms, min_len, max_len, options, login, cache: Cache):
        path = cache.path("candidates.json")
        if self._resume_job and cache.stage_done("select") and path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
            return [Candidate.model_validate(item) for item in payload["kept"]], [Candidate.model_validate(item) for item in payload["review"]]
        peaks = pick_peaks(features["fused"], cfg)
        if options.focus_windows:
            peaks = [peak for peak in peaks if self._in_focus(peak, options.focus_windows)]
        self._emit(self._job_id, "select", "Scoring peaks", 0.2)
        kept, review = select_candidates(
            peaks,
            features,
            transcript,
            chat,
            cfg,
            duration_s=duration,
            platforms=platforms,
            min_len=min_len,
            max_len=max_len,
            mute_music=options.mute_music,
            sensitivity=cfg.selection.sensitivity,
            login=login,
            seed=getattr(self, "_pick_seed", 0),
        )
        client = make_client(options.llm_provider, cfg)
        judged: list[Candidate] = []
        total = max(1, len(kept))
        self._emit(self._job_id, "select", "Choosing moments", 0.45)
        for index, candidate in enumerate(kept):
            self._emit(self._job_id, "select", f"Checking moment {index + 1} of {len(kept)}", 0.45 + 0.50 * index / total)
            if client is None:
                judged.append(candidate)
                continue
            payload = {
                "streamer": login,
                "start": candidate.start,
                "end": candidate.end,
                "punchline": candidate.punchline_ts,
                "transcript": [word.model_dump() for word in transcript.words if candidate.start - 5 <= word.start <= candidate.end + 5],
                "heuristic": candidate.judgement.model_dump(),
            }
            decision = judge_json(payload, candidate.judgement, client, cfg, cache.path("llm"))
            updated = candidate.model_copy(update={"judgement": decision, "score": decision.virality.score if decision.virality else candidate.score})
            if decision.keep:
                judged.append(updated)
            else:
                review.append(updated.model_copy(update={"review_only": True, "reject_reason": decision.reject_reason or "llm_reject"}))
        path.write_text(json.dumps({"kept": [item.model_dump() for item in judged], "review": [item.model_dump() for item in review]}), encoding="utf-8")
        cache.mark("select")
        return judged, review

    def _prepare_candidate(self, candidate, transcript, features, cfg, layout: LayoutPlan, media: Path, work: Path, min_len: float):
        words = [word for word in transcript.words if candidate.start - 0.2 <= word.start <= candidate.end + 0.2]
        flags = find_flags(words, cfg)
        drop = False
        for flag in flags:
            action = resolve_action(flag, candidate.end - candidate.start, min_len, candidate.punchline_ts, cfg)
            flag.action_taken = action
            if action == "drop_clip":
                drop = True
        if drop:
            log_event(logger(), "clip_dropped", clip_id=candidate.clip_id, reason="sensitive")
            return None
        silence = silence_spans(features.get("silence", np.zeros(1)), cfg.sample_rate_hz, cfg.edit.silence_trim_threshold_s)
        cuts = trim_cuts(candidate.start, candidate.end, silence, [candidate.punchline_ts], cfg)
        if cfg.edit.filler_cut_enabled:
            for word in words:
                token = word.text.strip(".,!?").lower()
                if token in cfg.edit.filler_words and word.confidence >= cfg.edit.filler_min_confidence:
                    cuts.append((word.start, word.end))
        for flag in flags:
            if flag.action_taken == "cut":
                cuts.extend(cut_ranges([flag], cfg))
        edl = guard_window(candidate.start, candidate.end, candidate.punchline_ts, cuts, min_len)
        remapped = align_caption_words(remap_words(words, edl), cfg, edl.duration_s)
        output_flags = []
        for flag in flags:
            start = source_to_output(flag.start, edl)
            end = source_to_output(flag.end, edl)
            if start is None or end is None:
                continue
            output_flags.append(flag.model_copy(update={"start": start, "end": end}))
        masked = mask_words(remapped, output_flags, cfg)
        edl_path = work / f"edl_{candidate.clip_id}.json"
        edl_path.write_text(edl.model_dump_json(indent=2), encoding="utf-8")
        (work / f"layout_{candidate.clip_id}.json").write_text(layout.model_dump_json(indent=2), encoding="utf-8")
        return {
            "candidate": candidate,
            "edl": edl,
            "words": masked,
            "flags": output_flags,
            "layout": layout,
            "media": media,
            "probe_path": media,
        }

    def _render_one(self, task, request, meta, cfg, encoder, platforms, outro_s, run_dir) -> tuple[list[ClipMetadata], dict[tuple[int, str], str]]:
        candidate: Candidate = task["candidate"]
        edl: EDL = task["edl"]
        layout: LayoutPlan = task["layout"]
        probe = probe_media(task["media"], cfg)
        rendered: list[ClipMetadata] = []
        thumbs: dict[tuple[int, str], str] = {}
        bleeps = bleep_ranges(task["flags"])
        for platform in platforms:
            fit = candidate.judgement.platform_fit.get(platform)
            preset = cfg.platforms.get(platform)
            explicit_clip = bool(meta.clip_slug)
            if preset is None or (not explicit_clip and (fit is None or fit.score < preset.fit_threshold)):
                continue
            if request.options.render_review is False and candidate.review_only:
                continue
            style_name = request.options.caption_style or preset.caption_style
            style = cfg.caption_styles[style_name]
            caption_words = task["words"] if request.options.captions_enabled else []
            chunks = chunk_words(caption_words, preset.max_words_per_chunk, preset.max_lines, cfg.captions.max_chars_per_line)
            folder = run_dir / platform
            from clipforge.output.metadata import build_metadata, write_clip_files

            shown = candidate.model_copy(
                update={
                    "start": self._vod_time(candidate.start),
                    "end": self._vod_time(candidate.end),
                    "punchline_ts": self._vod_time(candidate.punchline_ts),
                }
            )
            metadata = build_metadata(
                shown,
                platform,
                meta,
                cfg,
                layout=layout.layout,
                outro_s=outro_s,
                flags=task["flags"],
                low_source=layout.low_source_quality,
                files={},
                words=task["words"],
                clip_length_s=edl.duration_s,
                captions_enabled=request.options.captions_enabled,
            )
            with self._render_lock:
                self._platform_counts[platform] = self._platform_counts.get(platform, 0) + 1
                paths = write_clip_files(
                    folder,
                    candidate,
                    platform,
                    cfg,
                    metadata,
                    "",
                    destination=self._clip_destination(request, meta, platform),
                    streamer=meta.display_name or meta.login,
                    vod_id=meta.vod_id or "vod",
                    index=self._platform_counts[platform],
                )
            write_srt(chunks, paths["srt"])
            write_ass(chunks, paths["srt"].with_suffix(".ass"), style, preset, cfg, candidate.judgement.hook_title)
            work = run_dir / "_work"
            work.mkdir(parents=True, exist_ok=True)
            body = work / f"clip_{candidate.clip_id}_{round(candidate.start * 10)}_{platform}_body.mp4"
            reused = self._reuse_clip(request, meta, shown, platform, edl, paths)
            if reused:
                thumb = self._thumb_path(run_dir, paths["mp4"])
                cached_thumb = self._cached_thumb(meta, shown, platform, edl, request)
                if cached_thumb is not None:
                    import shutil

                    shutil.copyfile(cached_thumb, thumb)
                thumbs[(candidate.clip_id, platform)] = thumb.name
                metadata.files = {key: str(path) for key, path in paths.items()}
                metadata.files["source"] = str(task["media"])
                paths["json"].write_text(metadata.model_dump_json(indent=2) + "\n", encoding="utf-8")
                from clipforge.select.blocks import remember_clip

                remember_clip(cfg.paths.settings_dirname, meta.vod_id or "vod", shown.start, shown.end, paths["mp4"])
                rendered.append(metadata)
                self._emit(
                    meta.vod_id or meta.login,
                    "render",
                    f"Rendered {paths['mp4'].name}",
                    0.8,
                    kind="clip_ready",
                    file=str(paths["mp4"]),
                    thumb=str(thumb),
                    clip_id=candidate.clip_id,
                    start_s=shown.start,
                )
                continue
            music, music_note = self._music_mix(request, cfg, candidate, edl)
            if music_note:
                log_event(logger(), "music_skipped", reason=music_note)
            render_body(
                task["media"],
                body,
                edl,
                probe,
                layout,
                paths["srt"].with_suffix(".ass"),
                cfg,
                encoder,
                audio_index=request.options.audio_track - 1,
                bleeps=bleeps,
                music=music,
            )
            if outro_s > 0:
                card = body.with_suffix(".png")
                last = body.with_name(body.stem + "_last.png")
                run_ffmpeg(cfg, ["-sseof", "-0.08", "-i", str(body), "-frames:v", "1", str(last)])
                avatar = Path(request.options.avatar_path) if request.options.avatar_path else None
                if avatar is None and meta.avatar_url:
                    downloaded = download_avatar(meta.avatar_url, run_dir / "_work" / "avatar.png")
                    avatar = downloaded
                render_card(card, cfg, preset, login=meta.login, game=meta.game, last_frame=last, avatar=avatar)
                outro = body.with_name(body.stem + "_outro.mp4")
                render_outro_video(card, outro, cfg, encoder)
                concat_body_outro(body, outro, paths["mp4"], cfg, encoder)
            else:
                body.replace(paths["mp4"])
            correct_loudness(paths["mp4"], cfg)
            problems = validate_output(
                paths["mp4"],
                cfg,
                preset,
                body_s=edl.duration_s,
                outro_s=outro_s,
                words=(task.get("words") or []) if request.options.captions_enabled else None,
                skip_captions=not request.options.captions_enabled,
            )
            if problems:
                text = "; ".join(problems)
                fast = (not cfg.encode.measure_loudness) or cfg.encode.concat_copy
                fixable = any(token in text for token in ("loudness", "duration", "drift", "fps", "no video stream"))
                if "no video stream" in text and not task.get("_video_retried"):
                    task["_video_retried"] = True
                    paths["mp4"].unlink(missing_ok=True)
                    log_event(logger(), "render_retry")
                    return self._render_one(task, request, meta, cfg, encoder, platforms, outro_s, run_dir)
                if fast and fixable and not task.get("_render_retried"):
                    task["_render_retried"] = True
                    cfg.encode.measure_loudness = True
                    cfg.encode.concat_copy = False
                    log_event(logger(), "render_retry")
                    return self._render_one(task, request, meta, cfg, encoder, platforms, outro_s, run_dir)
                paths["mp4"].unlink(missing_ok=True)
                raise ValidationFailed(text)
            thumb = self._thumb_path(run_dir, paths["mp4"])
            punch = source_to_output(candidate.punchline_ts - float(task.get("time_offset") or 0), edl) or 0.5
            run_ffmpeg(cfg, ["-ss", f"{max(0.1, punch):.3f}", "-i", str(paths["mp4"]), "-frames:v", "1", str(thumb)])
            thumbs[(candidate.clip_id, platform)] = thumb.name
            metadata.files = {key: str(path) for key, path in paths.items()}
            metadata.files["source"] = str(task["media"])
            metadata.files["edl"] = str(work / f"edl_{candidate.clip_id}.json")
            metadata.files["layout"] = str(work / f"layout_{candidate.clip_id}.json")
            if music is not None:
                metadata.music_track = music.track_id
                metadata.music_attribution = music.attribution if music.attribution_required else ""
                metadata.files["music"] = str(music.path)
                if music.attribution_required and music.attribution:
                    post = paths["post"]
                    existing = post.read_text(encoding="utf-8") if post.is_file() else ""
                    if music.attribution not in existing:
                        post.write_text(existing.rstrip() + "\n\n" + music.attribution + "\n", encoding="utf-8")
            paths["json"].write_text(metadata.model_dump_json(indent=2) + "\n", encoding="utf-8")
            self._store_clip(request, meta, shown, platform, edl, paths, thumb)
            from clipforge.select.blocks import remember_clip

            remember_clip(cfg.paths.settings_dirname, meta.vod_id or "vod", shown.start, shown.end, paths["mp4"])
            rendered.append(metadata)
            self._render_done += 1
            self._emit(
                self._job_id,
                "render",
                f"Rendered {paths['mp4'].name}",
                min(1.0, self._render_done / max(1, self._render_total)),
                kind="clip_ready",
                file=str(paths["mp4"]),
                thumb=str(thumb),
                clip_id=candidate.clip_id,
                start_s=shown.start,
            )
        return rendered, thumbs

    def _needs_transcript(self, options) -> bool:
        """Whisper is required for burned captions, a provided file is handled separately, and the LLM reads speech."""
        if options.transcript_path:
            return True
        if options.captions_enabled:
            return True
        if (options.llm_provider or "off") != "off":
            return True
        return False

    def _start_warmup(self, cfg: AppConfig, request: JobRequest | None = None) -> None:
        """Load Whisper and prove the encoder while the VOD is being listened to."""
        from clipforge.signals.whisper_backend import warm_whisper

        if self._warmup_pool is None:
            self._warmup_pool = ThreadPoolExecutor(max_workers=2)
        wants_whisper = request is None or self._needs_transcript(request.options)
        if wants_whisper and self._whisper_future is None:
            self._whisper_future = self._warmup_pool.submit(warm_whisper, cfg)
        if self._encoder_future is None:
            self._encoder_future = self._warmup_pool.submit(choose_encoder, cfg)

    def _encoder_name(self, cfg: AppConfig) -> str:
        if self._encoder_future is not None:
            try:
                return self._encoder_future.result()
            except Exception:
                log_event(logger(), "encoder_warmup_failed")
        return choose_encoder(cfg)

    def _score_pending_hud(self, cfg: AppConfig) -> None:
        """Score the kill feed while audio and picture signals are measured."""
        pending = self._pending_hud
        if pending is None:
            return
        media, hud, names = pending
        if hud is None:
            self._hud_already = True
            return
        try:
            if hud.sample_s != cfg.scout.hud_sample_s:
                hud.sample_s = cfg.scout.hud_sample_s
            self._preset_hud = score_hud_clip(media, hud, names[0] if names else hud.watch_name, cfg, names=names)
        except Exception as exc:
            self._preset_hud = 0.0
            log_event(logger(), "hud_failed", error=type(exc).__name__)
        self._hud_already = True
        self._pending_hud = None

    def _render_task(self, task, request, meta, cfg, encoder, platforms, outro_s, run_dir, warnings, collect) -> None:
        try:
            collect(self._render_one(task, request, meta, cfg, encoder, platforms, outro_s, run_dir))
        except ClipForgeError as exc:
            if exc.user_message == "Cancelled.":
                raise
            warnings.append(exc.user_message)
            log_event(logger(), "clip_failed", error=exc.user_message)
        except Exception as exc:
            warnings.append("One clip failed and the rest kept going.")
            log_event(logger(), "clip_failed", error=type(exc).__name__)

    def _finished_clip_count(self, rendered: list[ClipMetadata]) -> int:
        """Count clips whose finished file is still on disk."""
        live = set()
        for item in rendered:
            path = Path((item.files or {}).get("mp4") or "")
            if path.is_file():
                live.add((round(item.source_start_s, 1), round(item.source_end_s, 1)))
        return len(live)

    def _load_seed(self, run_dir: Path) -> int:
        """Reuse the seed when this job is resumed. A new run gets a new seed."""
        import secrets

        path = run_dir / "seed.txt"
        if self._resume_job and path.is_file():
            try:
                return int(path.read_text(encoding="utf-8").strip())
            except ValueError:
                pass
        seed = secrets.randbits(31) or 1
        path.write_text(f"{seed}\n", encoding="utf-8")
        log_event(logger(), "pick_seed", seed=seed)
        return seed

    def _clip_destination(self, request: JobRequest, meta: VodMetadata, platform: str) -> Path:
        """Folder that receives every finished mp4."""
        from clipforge.output.layout import videos_root

        folder = videos_root(Path(request.destination))
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _clean_destination(self, destination: Path, *, succeeded: bool = True) -> None:
        """Remove what this job created. Files that were already in the folder stay."""
        import shutil

        if not destination.is_dir():
            return
        if self._destination_before is None:
            for name in ("_incoming", "_work", ".clipforge", "thumbs"):
                path = destination / name
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
            for path in destination.iterdir():
                if not path.is_file():
                    continue
                suffix = path.suffix.lower()
                hidden_check = path.name.startswith(".") and suffix in {".png", ".jpg", ".jpeg"}
                partial = path.name.endswith(".part") or path.name.endswith(".ytdl") or suffix in {".part", ".ytdl"}
                if hidden_check or partial:
                    path.unlink(missing_ok=True)
            return
        before = self._destination_before
        if before is None:
            before = set()
        from clipforge.output.layout import videos_root

        keep = videos_root(destination).name
        for path in list(destination.iterdir()):
            if path.name in before:
                continue
            if path.name == keep:
                continue
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        folder = videos_root(destination)
        if not folder.is_dir() or not succeeded:
            return
        previous = self._source_before or set()
        for path in list(folder.rglob("*")):
            if not path.exists():
                continue
            relative = str(path.relative_to(folder))
            if relative in previous:
                continue
            if path.is_file() and path.suffix.lower() == ".mp4":
                continue
            if path.is_dir():
                continue
            path.unlink(missing_ok=True)

    def _thumb_path(self, run_dir: Path, video: Path) -> Path:
        folder = run_dir / "thumbs"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{video.stem}.jpg"

    def _cached_thumb(self, meta: VodMetadata, shown: Candidate, platform: str, edl: EDL, request: JobRequest) -> Path | None:
        folder = vod_cache_dir(self.config, meta.vod_id or "vod") / "clips"
        thumb = folder / f"{self._clip_cache_key(request, shown, platform, edl)}.jpg"
        return thumb if thumb.is_file() else None

    def _write_review(self, review: list[Candidate], run_dir: Path) -> None:
        folder = run_dir / "_review"
        folder.mkdir(parents=True, exist_ok=True)
        for index, candidate in enumerate(review, start=1):
            (folder / f"review_{index:03d}.json").write_text(candidate.model_dump_json(indent=2) + "\n", encoding="utf-8")

    def _outro_seconds(self, options) -> float:
        enabled = self.config.outro.enabled if options.outro_enabled is None else options.outro_enabled
        if not enabled:
            return 0.0
        duration = options.outro_duration_s if options.outro_duration_s is not None else self.config.outro.duration_s
        return float(min(self.config.outro.max_s, max(self.config.outro.min_s, duration)))

    def _clip_cache_key(self, request: JobRequest, shown: Candidate, platform: str, edl: EDL) -> str:
        return sha1_text(f"{shown.start:.2f}", platform, request.options.model_dump_json(), f"{edl.duration_s:.2f}")[:16]

    def _reuse_clip(self, request: JobRequest, meta: VodMetadata, shown: Candidate, platform: str, edl: EDL, paths: dict) -> bool:
        """Copy a clip this VOD already rendered. A changed option misses the cache."""
        import shutil

        folder = vod_cache_dir(self.config, meta.vod_id or "vod") / "clips"
        key = self._clip_cache_key(request, shown, platform, edl)
        source = folder / f"{key}.mp4"
        thumb = folder / f"{key}.jpg"
        if not source.is_file() or source.stat().st_size < 1000 or not thumb.is_file():
            return False
        shutil.copyfile(source, paths["mp4"])
        return True

    def _store_clip(
        self,
        request: JobRequest,
        meta: VodMetadata,
        shown: Candidate,
        platform: str,
        edl: EDL,
        paths: dict,
        thumb: Path,
    ) -> None:
        import shutil

        folder = vod_cache_dir(self.config, meta.vod_id or "vod") / "clips"
        folder.mkdir(parents=True, exist_ok=True)
        key = self._clip_cache_key(request, shown, platform, edl)
        shutil.copyfile(paths["mp4"], folder / f"{key}.mp4")
        if thumb.is_file():
            shutil.copyfile(thumb, folder / f"{key}.jpg")

    def _in_focus(self, peak: float, windows: list[list[float]]) -> bool:
        """True when a local peak falls inside one of the user's VOD ranges."""
        when = self._vod_time(peak)
        return any(float(start) <= when <= float(end) for start, end in windows)

    def _vod_time(self, local_s: float) -> float:
        """Map a time on the downloaded section back onto the VOD clock."""
        for vod_start, local_start, length in self._spans:
            if local_start - 0.05 <= local_s <= local_start + length + 0.05:
                return vod_start + (local_s - local_start)
        return local_s + self._vod_shift

    def _emit(self, job_id: str, stage: str, message: str, fraction: float, **payload) -> None:
        self._check()
        kind = str(payload.pop("kind", "progress"))
        snap = self._progress.note(stage, fraction)
        payload = {
            **payload,
            "stage_fractions": snap.stage_fractions,
            "ui_step": snap.ui_step,
            "ui_status": snap.ui_status,
        }
        self.bus.emit(
            ProgressEvent(
                job_id=job_id or self._job_id,
                stage=stage,
                message=message,
                fraction=max(0.0, min(1.0, fraction)),
                overall=snap.overall,
                eta_seconds=snap.eta_seconds,
                eta_label=snap.eta_label,
                payload=payload,
                kind=kind,
            )
        )

    def _download_watched(
        self,
        url: str,
        dest: Path,
        *,
        fmt: str,
        sections: list[tuple[float, float]] | None,
        cookies: Path | None,
        config: AppConfig,
        expected_bytes: int,
        on_bytes,
        merge: bool = True,
    ):
        """Watch bytes on disk while the downloader runs. The download module itself is unchanged."""
        stop = threading.Event()
        expected = max(1, int(expected_bytes))

        def watch() -> None:
            while not stop.wait(config.progress.eta.watch_interval_s):
                written = _bytes_on_disk(dest)
                on_bytes(min(0.99, written / expected))

        watcher = threading.Thread(target=watch, name="clipforge-download-watch", daemon=True)
        watcher.start()
        try:
            result = self.downloader.download(
                url, dest, fmt=fmt, sections=sections, cookies=cookies, config=config, merge=merge
            )
            on_bytes(1.0)
            return result
        finally:
            stop.set()
            watcher.join(timeout=1.0)

    def _check(self) -> None:
        if self._cancel:
            raise ClipForgeError("Cancelled.")


def _listing(folder: Path) -> set[str]:
    """Names already in a folder. A missing folder counts as empty."""
    if not folder.is_dir():
        return set()
    return {path.name for path in folder.iterdir()}


def _bytes_on_disk(dest: Path) -> int:
    """Count the destination and any in-progress sidecar files."""
    total = 0
    if dest.is_file():
        total += dest.stat().st_size
    if dest.parent.is_dir():
        for match in dest.parent.glob(dest.stem + ".*"):
            if match == dest:
                continue
            if match.is_file():
                total += match.stat().st_size
    return total


def rerender_words(config: AppConfig, metadata_path: Path, words: list[WordToken]) -> Path:
    """Burn edited caption words again without transcribing."""
    metadata = ClipMetadata.model_validate_json(metadata_path.read_text(encoding="utf-8"))
    metadata.words = words
    metadata_path.write_text(metadata.model_dump_json(indent=2) + "\n", encoding="utf-8")
    rendered = rerender_clip(config, metadata_path)
    return rendered[0] if rendered else metadata_path.with_suffix(".srt")


def sibling_clip_json(metadata_path: Path, clip_id: int) -> list[Path]:
    """JSON files for the same clip id in other platform folders."""
    run_dir = metadata_path.parent.parent
    found: list[Path] = []
    if not run_dir.is_dir():
        return [metadata_path]
    for folder in sorted(run_dir.iterdir()):
        if not folder.is_dir() or folder.name.startswith("_"):
            continue
        for path in sorted(folder.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if payload.get("clip_id") == clip_id and payload.get("files", {}).get("mp4"):
                found.append(path)
    return found or [metadata_path]


def _source_words(words: list[WordToken], edl: EDL) -> list[WordToken]:
    """Map remapped output words back onto source time for a fresh cut."""
    restored: list[WordToken] = []
    for word in words:
        start = output_to_source(word.start, edl)
        end = output_to_source(word.end, edl)
        if start is None or end is None:
            continue
        restored.append(word.model_copy(update={"start": start, "end": end}))
    return restored


def apply_clip_edit(config: AppConfig, metadata: ClipMetadata, edl: EDL, layout: LayoutPlan) -> tuple[ClipMetadata, EDL, LayoutPlan]:
    """Apply stored editor overrides to EDL, layout, captions, and the hook."""
    edit = metadata.edit or ClipEdit()
    source_words = _source_words(metadata.words, edl)
    if edit.trim_start_s is not None or edit.trim_end_s is not None:
        start = 0.0 if edit.trim_start_s is None else edit.trim_start_s
        end = edl.duration_s if edit.trim_end_s is None else edit.trim_end_s
        if end - start >= config.editor.min_trim_s:
            edl = apply_output_trim(edl, start, end)
    pad = config.editor.word_cut_pad_s
    spans: list[tuple[float, float]] = []
    for index in edit.cut_word_indices:
        if index < 0 or index >= len(source_words):
            continue
        word = source_words[index]
        spans.append((max(0.0, word.start - pad), word.end + pad))
    if spans:
        edl = apply_word_cuts(edl, spans)
    metadata.words = align_caption_words(remap_words(source_words, edl), config, edl.duration_s)
    if edit.hook_title:
        metadata.hook_title = edit.hook_title
    if edit.layout:
        layout = layout.model_copy(update={"layout": edit.layout})
        if edit.layout == "stack" and layout.facecam is None:
            layout = layout.model_copy(update={"layout": "blur_fill"})
    layout = layout.model_copy(update={"zoom": edit.zoom, "pan_fraction": edit.pan_fraction})
    metadata.layout = layout.layout
    metadata.clip_length_s = round(edl.duration_s, 3)
    metadata.source_start_s = edl.source_start
    metadata.source_end_s = edl.source_end
    return metadata, edl, layout


def rerender_clip(config: AppConfig, metadata_path: Path) -> list[Path]:
    """Re-encode one clip from saved source and EDL."""
    if config.output.shared is not None:
        config.platforms = {**config.platforms, config.output.shared.key: config.output.shared}
    seed = ClipMetadata.model_validate_json(metadata_path.read_text(encoding="utf-8"))
    edit = seed.edit or ClipEdit()
    wanted = set(edit.platforms) if edit.platforms else {seed.platform}
    outputs: list[Path] = []
    for path in sibling_clip_json(metadata_path, seed.clip_id):
        metadata = ClipMetadata.model_validate_json(path.read_text(encoding="utf-8"))
        if metadata.platform not in wanted:
            continue
        metadata.words = seed.words
        metadata.edit = seed.edit
        metadata.hook_title = seed.hook_title
        outputs.append(_rerender_one(config, path, metadata))
    return outputs


def export_clip_files(metadata_path: Path, dest_dir: Path) -> list[Path]:
    """Copy the selected platform mp4s into dest_dir."""
    import shutil

    seed = ClipMetadata.model_validate_json(metadata_path.read_text(encoding="utf-8"))
    edit = seed.edit or ClipEdit()
    wanted = set(edit.platforms) if edit.platforms else {seed.platform}
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    for path in sibling_clip_json(metadata_path, seed.clip_id):
        metadata = ClipMetadata.model_validate_json(path.read_text(encoding="utf-8"))
        if metadata.platform not in wanted:
            continue
        mp4 = Path(metadata.files.get("mp4") or path.with_suffix(".mp4"))
        if not mp4.is_file():
            continue
        target = dest_dir / mp4.name
        shutil.copy2(mp4, target)
        copied.append(target)
    return copied


def _rerender_one(config: AppConfig, metadata_path: Path, metadata: ClipMetadata) -> Path:
    """Encode a single platform file for one clip."""
    source = metadata.files.get("source")
    edl_path = metadata.files.get("edl")
    layout_path = metadata.files.get("layout")
    mp4 = metadata.files.get("mp4")
    if not (source and edl_path and layout_path and mp4 and Path(source).is_file()):
        raise ClipForgeError("This clip is missing the source, edit list, or layout needed to re-render.")
    edl = EDL.model_validate_json(Path(edl_path).read_text(encoding="utf-8"))
    layout = LayoutPlan.model_validate_json(Path(layout_path).read_text(encoding="utf-8"))
    metadata, edl, layout = apply_clip_edit(config, metadata, edl, layout)
    Path(edl_path).write_text(edl.model_dump_json(indent=2) + "\n", encoding="utf-8")
    Path(layout_path).write_text(layout.model_dump_json(indent=2) + "\n", encoding="utf-8")
    srt = metadata_path.with_suffix(".srt")
    preset = config.platforms[metadata.platform]
    style = config.caption_styles[preset.caption_style]
    captions_on = metadata.captions_enabled
    if metadata.edit is not None and metadata.edit.captions_enabled is not None:
        captions_on = bool(metadata.edit.captions_enabled)
    caption_words = metadata.words if captions_on else []
    chunks = chunk_words(caption_words, preset.max_words_per_chunk, preset.max_lines, config.captions.max_chars_per_line)
    write_srt(chunks, srt)
    ass_path = srt.with_suffix(".ass")
    caption = metadata.edit.caption if metadata.edit and metadata.edit.caption else default_caption_placement(config)
    hook_place = metadata.edit.hook if metadata.edit and metadata.edit.hook else default_hook_placement(config)
    write_ass(chunks, ass_path, style, preset, config, metadata.hook_title, caption=caption, hook_place=hook_place)
    cfg = config.model_copy(deep=True)
    if metadata.outro_length_s > 0:
        cfg.outro.duration_s = metadata.outro_length_s
    probe = probe_media(Path(source), cfg)
    encoder = choose_encoder(cfg)
    dest = Path(mp4)
    work = metadata_path.parent.parent / "_work"
    work.mkdir(parents=True, exist_ok=True)
    body = work / f"{dest.stem}_body.mp4"
    edit = metadata.edit or ClipEdit()
    music = None
    if edit.background_music:
        from clipforge.audio.session import choose_mix

        music, _note = choose_mix(
            cfg,
            enabled=True,
            duration_s=edl.duration_s,
            game="",
            category=metadata.primary_category,
            hook=metadata.hook_title,
            music_level=edit.music_level,
            source_level=edit.source_audio_level,
        )
    render_body(
        Path(source),
        body,
        edl,
        probe,
        layout,
        ass_path,
        cfg,
        encoder,
        audio_index=0,
        bleeps=bleep_ranges(metadata.flags),
        music=music,
    )
    if music is not None:
        metadata.music_track = music.track_id
        metadata.music_attribution = music.attribution if music.attribution_required else ""
    if metadata.outro_length_s > 0:
        card = body.with_suffix(".png")
        last = body.with_name(body.stem + "_last.png")
        run_ffmpeg(cfg, ["-sseof", "-0.08", "-i", str(body), "-frames:v", "1", str(last)])
        render_card(card, cfg, preset, login=metadata.streamer, game="", last_frame=last, avatar=None)
        outro = body.with_name(body.stem + "_outro.mp4")
        render_outro_video(card, outro, cfg, encoder)
        concat_body_outro(body, outro, dest, cfg, encoder)
    else:
        body.replace(dest)
    problems = validate_output(
        dest,
        cfg,
        preset,
        body_s=edl.duration_s,
        outro_s=metadata.outro_length_s,
        caption_y_fraction=caption.y_fraction,
        words=metadata.words if captions_on else None,
        skip_captions=not captions_on,
    )
    if problems:
        raise ValidationFailed("; ".join(problems))
    if metadata.edit:
        metadata.edit = metadata.edit.model_copy(update={"trim_start_s": None, "trim_end_s": None, "cut_word_indices": []})
    metadata_path.write_text(metadata.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return dest
