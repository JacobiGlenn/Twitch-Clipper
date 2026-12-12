"""Per-clip JSON, post text, SRT copy, and index.csv."""

from __future__ import annotations

import csv
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.models import Candidate, ClipMetadata, SensitiveFlag, VodMetadata, WordToken
from clipforge.core.util import format_hms, format_twitch_t
from clipforge.output.layout import clip_stem, final_clip_name, unique_output


def build_metadata(
    candidate: Candidate,
    platform: str,
    meta: VodMetadata,
    config: AppConfig,
    *,
    layout: str,
    outro_s: float,
    flags: list[SensitiveFlag],
    low_source: bool,
    files: dict[str, str],
    words: list[WordToken] | None = None,
    clip_length_s: float | None = None,
    captions_enabled: bool = True,
) -> ClipMetadata:
    """Assemble the JSON record that sits beside the mp4."""
    preset = config.platforms[platform]
    judgement = candidate.judgement
    virality = judgement.virality
    deep = None
    if meta.clip_slug and meta.url:
        deep = meta.url
    elif meta.vod_id:
        deep = config.twitch.deep_link_template.format(
            vod_id=meta.vod_id,
            timecode=format_twitch_t(candidate.start),
        )
    categories = [judgement.primary_category, *judgement.secondary_categories]
    return ClipMetadata(
        clip_id=candidate.clip_id,
        platform=platform,
        source_url=meta.url,
        vod_id=meta.vod_id,
        streamer=meta.login,
        source_start=format_hms(candidate.start),
        source_end=format_hms(candidate.end),
        source_start_s=candidate.start,
        source_end_s=candidate.end,
        deep_link=deep,
        clip_length_s=round(clip_length_s if clip_length_s is not None else candidate.end - candidate.start, 3),
        outro_length_s=outro_s,
        virality_score=virality.score if virality else candidate.score,
        reasons=list(virality.reasons) if virality else [],
        biggest_retention_risk=virality.biggest_retention_risk if virality else "",
        primary_category=judgement.primary_category,
        categories=categories,
        platform_fit={key: fit.score for key, fit in judgement.platform_fit.items()},
        hook_title=judgement.hook_title,
        layout=layout,
        flags=flags,
        needs_review=judgement.needs_context or judgement.primary_category == "drama_controversial" or bool(flags),
        music_risk=candidate.music_risk,
        low_source_quality=low_source,
        llm_used=judgement.llm_used,
        confidence=virality.confidence if virality else "heuristic",
        words=words or [],
        captions_enabled=captions_enabled,
        files=files,
    )


def write_clip_files(
    directory: Path,
    candidate: Candidate,
    platform: str,
    config: AppConfig,
    metadata: ClipMetadata,
    srt_text: str,
    *,
    destination: Path | None = None,
    streamer: str = "",
    vod_id: str = "",
    index: int = 1,
) -> dict[str, Path]:
    """Write sidecars in the work folder. The mp4 goes in the destination when one is given."""
    preset = config.platforms[platform]
    stem = clip_stem(
        candidate.clip_id,
        metadata.virality_score,
        metadata.primary_category,
        metadata.hook_title,
        preset.suffix,
    )
    directory.mkdir(parents=True, exist_ok=True)
    if destination is None:
        video = directory / f"{stem}.mp4"
    else:
        destination.mkdir(parents=True, exist_ok=True)
        video = unique_output(destination, final_clip_name(config, streamer, vod_id, platform, index))
    paths = {
        "json": directory / f"{stem}.json",
        "srt": directory / f"{stem}.srt",
        "post": directory / f"{stem}_post.txt",
        "mp4": video,
    }
    paths["json"].write_text(metadata.model_dump_json(indent=2) + "\n", encoding="utf-8")
    paths["srt"].write_text(srt_text, encoding="utf-8")
    caption = candidate.judgement.post_captions.get(platform, metadata.hook_title)
    paths["post"].write_text(caption + "\n", encoding="utf-8")
    return paths


def write_index(path: Path, rows: list[ClipMetadata]) -> Path:
    """One row per rendered platform file. clip_id matches across platforms."""
    fields = [
        "clip_id",
        "platform",
        "score",
        "primary_category",
        "source_start",
        "source_end",
        "clip_length_s",
        "outro_length_s",
        "hook_title",
        "needs_review",
        "music_risk",
        "low_source_quality",
        "deep_link",
        "file",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "clip_id": f"{row.clip_id:03d}",
                    "platform": row.platform,
                    "score": f"{row.virality_score:.1f}",
                    "primary_category": row.primary_category,
                    "source_start": row.source_start,
                    "source_end": row.source_end,
                    "clip_length_s": row.clip_length_s,
                    "outro_length_s": row.outro_length_s,
                    "hook_title": row.hook_title,
                    "needs_review": row.needs_review,
                    "music_risk": row.music_risk,
                    "low_source_quality": row.low_source_quality,
                    "deep_link": row.deep_link or "",
                    "file": row.files.get("mp4", ""),
                }
            )
    return path
