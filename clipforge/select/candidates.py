"""Turn peaks into windows, score them, and apply filters."""

from __future__ import annotations

import random

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.models import Candidate, ChatLog, MomentJudgement, Transcript
from clipforge.select.boundaries import build_window
from clipforge.select.filters import apply_diversity, drop_overlaps, region_fraction, reject_reason
from clipforge.select.heuristics import categories_for, hashtags_for, hook_title, platform_fits, post_caption
from clipforge.select.scoring import score_window


def length_bounds(config: AppConfig, platforms: list[str], options_min: float | None, options_max: float | None) -> tuple[float, float]:
    """Strictest minimum and maximum across the enabled platforms, inside the user's range."""
    user_min = options_min if options_min is not None else config.selection.clip_min_s
    user_max = options_max if options_max is not None else config.selection.clip_max_s
    mins = [user_min]
    maxs = [user_max]
    for name in platforms:
        preset = config.platforms.get(name)
        if preset is None:
            continue
        mins.append(preset.min_length_s)
        maxs.append(min(preset.max_length_s, preset.hard_max_s))
    shared_min = max(mins)
    shared_max = min(maxs)
    if shared_min > shared_max:
        return user_min, user_max
    return shared_min, shared_max


def select_candidates(
    peaks: list[float],
    features: dict[str, np.ndarray],
    transcript: Transcript,
    chat: ChatLog | None,
    config: AppConfig,
    *,
    duration_s: float,
    platforms: list[str],
    min_len: float,
    max_len: float,
    mute_music: bool,
    sensitivity: float,
    login: str = "streamer",
    seed: int = 0,
) -> tuple[list[Candidate], list[Candidate]]:
    """Build, filter, score, and diversify candidates. Review-only items are the second list."""
    hz = config.sample_rate_hz
    kept: list[Candidate] = []
    review: list[Candidate] = []
    floor = config.selection.min_score / max(sensitivity, 1e-6)
    combo_series = features.get("combo")
    for punchline in peaks:
        window = build_window(punchline, duration_s, transcript.words, config, min_len=min_len, max_len=max_len)
        if window is None:
            continue
        start, end = window
        speech = region_fraction(features.get("speech"), start, end, hz)
        silence = region_fraction(features.get("silence"), start, end, hz)
        music = region_fraction(features.get("music"), start, end, hz)
        static = region_fraction(features.get("visual_static"), start, end, hz)
        audio_z = _max(features.get("audio_loudness"), start, end, hz)
        chat_z = _max(features.get("chat_rate"), start, end, hz)
        visual_z = _max(features.get("visual_motion"), start, end, hz)
        reason = reject_reason(
            static_fraction=static,
            silence_fraction=silence,
            speech_fraction=speech,
            music_fraction=music,
            audio_z=audio_z,
            chat_z=chat_z,
            visual_z=visual_z,
            config=config,
            mute_music=mute_music,
        )
        if reason:
            continue
        combo = False
        if combo_series is not None:
            combo = _max(combo_series, start, end, hz) > 0
        virality = score_window(
            start,
            end,
            punchline,
            features,
            config,
            speech_fraction=speech,
            silence_fraction=silence,
            music_fraction=music,
            combo=combo,
        )
        primary, secondary = categories_for(transcript, chat, start, end, config)
        needs_context = _needs_context(transcript, start, punchline, config)
        hook = hook_title(transcript.words, punchline, config)
        fits = platform_fits(
            hook=virality.score / 10,
            emotion=virality.score / 10,
            standalone=min(1.0, speech / max(config.selection.min_speech_fraction, 1e-6)),
            technical=max(0.0, 1 - silence - music),
            length_s=end - start,
            category=primary,
            presets=config.platforms,
        )
        captions = {}
        tags = {}
        for name in platforms:
            preset = config.platforms.get(name)
            if preset is None:
                continue
            tag_list = hashtags_for(preset, primary, config)
            tags[name] = tag_list
            credit = config.outro.credit_template.format(login=login)
            captions[name] = post_caption(preset.post_caption_style, hook, credit, tag_list)
        judgement = MomentJudgement(
            keep=virality.score >= floor and not needs_context,
            start=start,
            end=end,
            punchline_ts=punchline,
            self_contained=not needs_context,
            needs_context=needs_context,
            primary_category=primary,  # type: ignore[arg-type]
            secondary_categories=secondary,  # type: ignore[arg-type]
            virality=virality,
            platform_fit=fits,
            hook_title=hook,
            post_captions=captions,
            hashtags=tags,
            llm_used=False,
            reject_reason="needs_context" if needs_context else None,
        )
        action = 0.0
        burst = features.get("audio_burst")
        if burst is not None:
            action = _max(burst, start, end, hz)
        candidate = Candidate(
            clip_id=0,
            start=start,
            end=end,
            punchline_ts=punchline,
            score=virality.score,
            action_score=action,
            judgement=judgement,
            review_only=needs_context or virality.score < floor,
            music_fraction=music,
            music_risk=music > 0,
            speech_fraction=speech,
            silence_fraction=silence,
            static_fraction=static,
        )
        if candidate.review_only and virality.score >= config.selection.review_floor:
            review.append(candidate)
        elif not candidate.review_only:
            kept.append(candidate)
    kept = drop_overlaps(kept, config.selection.overlap_iou)
    kept, extra_review = apply_diversity(kept, config)
    review.extend(extra_review)
    limit = config.selection.max_clips
    if limit is not None and len(kept) > limit:
        ranked = vary_rank(kept, lambda item: item.score, config.selection.score_jitter, seed)
        review.extend(item.model_copy(update={"review_only": True}) for item in ranked[limit:])
        kept = sorted(ranked[:limit], key=lambda item: item.punchline_ts)
    elif seed:
        kept = vary_rank(kept, lambda item: item.score, config.selection.score_jitter, seed)
    for index, candidate in enumerate(kept, start=1):
        candidate.clip_id = index
    return kept, review


def vary_rank(items: list, score_of, jitter: float, seed: int) -> list:
    """Order by score, with a small seeded nudge so a rerun can pick a different near-tie."""
    width = max(0.0, jitter)
    if not seed or width == 0:
        return sorted(items, key=score_of, reverse=True)
    rng = random.Random(seed)
    scored = [(score_of(item) + rng.uniform(-width, width), score_of(item), item) for item in items]
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [item for _nudged, _score, item in scored]


def _needs_context(transcript: Transcript, start: float, punchline: float, config: AppConfig) -> bool:
    prior = [word for word in transcript.words if word.end <= start + 0.05]
    if not prior:
        return False
    setup = prior[-1].start
    return punchline - setup > config.selection.needs_context_s


def _max(values: np.ndarray | None, start: float, end: float, hz: float) -> float:
    if values is None or values.size == 0:
        return 0.0
    left = max(0, int(start * hz))
    right = min(values.size, max(left + 1, int(end * hz)))
    return float(np.max(values[left:right]))
