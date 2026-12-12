"""Summarize recent ratings and suggest config changes in plain language."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from clipforge.core.config import AppConfig
from clipforge.feedback.models import ClipFeedback
from clipforge.feedback.store import FeedbackStore, parse_time


class RatedClip(BaseModel):
    """One clip cited in the high/low lists."""

    clip_key: str
    rating: int
    notes: str
    hook_title: str
    streamer: str
    category: str
    score: float
    platform: str


class FeedbackReport(BaseModel):
    """Last-N-days summary used by the CLI and the GUI."""

    days: int
    clip_count: int
    average_rating: float | None = None
    by_signal: dict[str, float] = Field(default_factory=dict)
    by_category: dict[str, float] = Field(default_factory=dict)
    by_streamer: dict[str, float] = Field(default_factory=dict)
    by_game: dict[str, float] = Field(default_factory=dict)
    top_tags: list[tuple[str, int]] = Field(default_factory=list)
    lowest: list[RatedClip] = Field(default_factory=list)
    highest: list[RatedClip] = Field(default_factory=list)
    corr_score: float | None = None
    corr_padding: float | None = None
    corr_duration: float | None = None
    suggestions: list[str] = Field(default_factory=list)


def recent_records(store: FeedbackStore, days: int, now: datetime | None = None) -> list[ClipFeedback]:
    """Ratings whose timestamps fall inside the window."""
    moment = now or datetime.now(timezone.utc)
    start = moment - timedelta(days=days)
    chosen: list[ClipFeedback] = []
    for record in store.load_all():
        try:
            rated = parse_time(record.rated_at)
        except ValueError:
            continue
        if rated >= start:
            chosen.append(record)
    return chosen


def build_report(store: FeedbackStore, days: int | None = None, now: datetime | None = None) -> FeedbackReport:
    """Aggregate ratings from the last N days."""
    config = store.config
    window = days if days is not None else config.feedback.report_days
    records = recent_records(store, window, now)
    report = FeedbackReport(days=window, clip_count=len(records))
    if not records:
        report.suggestions = ["No ratings in this window yet. Rate a few clips in the editor, then run the review again."]
        return report
    ratings = [record.rating for record in records]
    report.average_rating = round(sum(ratings) / len(ratings), 2)
    report.by_category = _averages(records, lambda item: item.snapshot.category or "unknown")
    report.by_streamer = _averages(records, lambda item: item.snapshot.streamer or "unknown")
    report.by_game = _averages(records, lambda item: item.snapshot.game or "unknown")
    report.by_signal = _signal_averages(records)
    tags = Counter(tag for record in records for tag in record.tags)
    report.top_tags = tags.most_common(8)
    ranked = sorted(records, key=lambda item: (item.rating, item.snapshot.score))
    report.lowest = [_cite(item) for item in ranked[:3]]
    report.highest = [_cite(item) for item in list(reversed(ranked))[:3]]
    report.corr_score = _pearson(ratings, [item.snapshot.score for item in records])
    report.corr_padding = _pearson(ratings, [item.snapshot.padding_s for item in records])
    report.corr_duration = _pearson(ratings, [item.snapshot.duration_s for item in records])
    report.suggestions = suggest(config, records, report)
    return report


def format_report(report: FeedbackReport) -> str:
    """Plain-text report for the terminal and the review window."""
    lines = [f"Ratings from the last {report.days} days", f"Clips rated: {report.clip_count}"]
    if report.average_rating is None:
        lines.extend(report.suggestions)
        return "\n".join(lines)
    lines.append(f"Average rating: {report.average_rating:.2f} / 5")
    lines.append("")
    lines.append("By category")
    lines.extend(_fmt_map(report.by_category))
    lines.append("")
    lines.append("By streamer")
    lines.extend(_fmt_map(report.by_streamer))
    lines.append("")
    lines.append("By game")
    lines.extend(_fmt_map(report.by_game))
    lines.append("")
    lines.append("By signal (average rating when that signal was stored)")
    lines.extend(_fmt_map(report.by_signal))
    lines.append("")
    lines.append("Most common tags")
    if report.top_tags:
        lines.extend(f"  {name}: {count}" for name, count in report.top_tags)
    else:
        lines.append("  none")
    lines.append("")
    lines.append("Highest rated")
    lines.extend(_fmt_clips(report.highest))
    lines.append("")
    lines.append("Lowest rated")
    lines.extend(_fmt_clips(report.lowest))
    lines.append("")
    lines.append("How rating moved with the clip")
    lines.append(f"  score: {_fmt_corr(report.corr_score)}")
    lines.append(f"  padding: {_fmt_corr(report.corr_padding)}")
    lines.append(f"  duration: {_fmt_corr(report.corr_duration)}")
    lines.append("")
    lines.append("Suggested config changes")
    lines.extend(f"  - {item}" for item in report.suggestions)
    return "\n".join(lines)


def suggest(config: AppConfig, records: list[ClipFeedback], report: FeedbackReport) -> list[str]:
    """Turn ratings, tags, and correlations into concrete YAML ideas."""
    notes: list[str] = []
    tags = Counter(tag for record in records for tag in record.tags)
    low = [record for record in records if record.rating <= 2]
    if report.average_rating is not None and report.average_rating < 3:
        notes.append(
            f"Average rating is {report.average_rating:.1f}. Raise selection.min_score "
            f"(now {config.selection.min_score}) so weaker moments stay out of the keep list."
        )
    if tags.get("bad captions", 0) >= 2 or _share(tags, "bad captions", records) >= 0.3:
        notes.append(
            "Several clips were tagged bad captions. Check captions.y_fraction and the platform caption style, "
            "and re-render after moving captions in the editor."
        )
    if tags.get("bad cut", 0) >= 2 or _share(tags, "bad cut", records) >= 0.3:
        notes.append(
            f"Bad cut showed up often. Try a slightly longer selection.lead_s (now {config.selection.lead_s}) "
            f"and selection.payoff_tail_s (now {config.selection.payoff_tail_s}) so the punchline is not clipped."
        )
    if tags.get("missing context", 0) >= 2 or _share(tags, "missing context", records) >= 0.3:
        notes.append(
            f"Missing context is common. Increase selection.lead_s and selection.needs_context_s "
            f"(now {config.selection.needs_context_s}) so setup stays in the clip."
        )
    if tags.get("boring", 0) >= 2 or _share(tags, "boring", records) >= 0.3:
        notes.append(
            f"Boring tags are frequent. Raise selection.min_score from {config.selection.min_score} "
            "or lower selection.sensitivity so quieter windows are skipped."
        )
    if report.corr_score is not None and report.corr_score < 0.15 and len(records) >= 3:
        notes.append(
            "Star ratings barely follow the virality score. The current scoring.weights may not match what you like; "
            "compare high-rated clips with low-rated high-score clips before changing weights."
        )
    if report.corr_duration is not None and report.corr_duration <= -0.35:
        notes.append(
            f"Longer clips are scoring worse. Lower selection.clip_max_s (now {config.selection.clip_max_s}) "
            "or the platform max_length_s values."
        )
    if report.corr_padding is not None and report.corr_padding <= -0.35:
        notes.append(
            f"More padding is lining up with lower ratings. Reduce selection.lead_s ({config.selection.lead_s}) "
            f"and selection.payoff_tail_s ({config.selection.payoff_tail_s})."
        )
    if report.corr_padding is not None and report.corr_padding >= 0.35:
        notes.append(
            "Clips with more padding rated higher. A little more lead before the peak may help the hook land."
        )
    weak_high_score = [record for record in low if record.snapshot.score >= config.selection.min_score]
    if weak_high_score:
        sample = weak_high_score[0]
        notes.append(
            f"Clip {sample.snapshot.clip_id} scored {sample.snapshot.score:.1f} but you rated it {sample.rating}. "
            "Open that clip's notes before raising the score floor."
        )
    if not notes:
        notes.append("Ratings look steady. Keep the current thresholds and rate the next batch the same way.")
    return notes


def _averages(records: list[ClipFeedback], key) -> dict[str, float]:
    buckets: dict[str, list[int]] = defaultdict(list)
    for record in records:
        buckets[str(key(record))].append(record.rating)
    return {name: round(sum(values) / len(values), 2) for name, values in sorted(buckets.items())}


def _signal_averages(records: list[ClipFeedback]) -> dict[str, float]:
    buckets: dict[str, list[int]] = defaultdict(list)
    for record in records:
        for name, value in record.snapshot.signal_breakdown.items():
            if name.startswith("platform_fit.") or name == "signal_count":
                continue
            if value:
                buckets[name].append(record.rating)
    return {name: round(sum(values) / len(values), 2) for name, values in sorted(buckets.items())}


def _cite(record: ClipFeedback) -> RatedClip:
    snap = record.snapshot
    return RatedClip(
        clip_key=record.clip_key,
        rating=record.rating,
        notes=record.notes,
        hook_title=snap.hook_title,
        streamer=snap.streamer,
        category=snap.category,
        score=snap.score,
        platform=snap.platform,
    )


def _pearson(xs: list[float] | list[int], ys: list[float]) -> float | None:
    if len(xs) < 3 or len(xs) != len(ys):
        return None
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0 or dy == 0:
        return None
    return round(num / (dx * dy), 3)


def _share(tags: Counter, name: str, records: list[ClipFeedback]) -> float:
    if not records:
        return 0.0
    return tags.get(name, 0) / len(records)


def _fmt_map(values: dict[str, float]) -> list[str]:
    if not values:
        return ["  none"]
    return [f"  {name}: {score:.2f}" for name, score in values.items()]


def _fmt_clips(rows: list[RatedClip]) -> list[str]:
    if not rows:
        return ["  none"]
    lines = []
    for row in rows:
        note = f" — {row.notes}" if row.notes else ""
        lines.append(f"  {row.rating}/5  {row.hook_title} ({row.streamer}, {row.category}, score {row.score:.1f}){note}")
    return lines


def _fmt_corr(value: float | None) -> str:
    if value is None:
        return "not enough spread yet"
    if value >= 0.35:
        return f"{value:+.2f} (higher values tended to get higher stars)"
    if value <= -0.35:
        return f"{value:+.2f} (higher values tended to get lower stars)"
    return f"{value:+.2f} (weak relationship)"
