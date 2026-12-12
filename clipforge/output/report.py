"""Markdown and HTML reports. The HTML file is a contact sheet of thumbnails."""

from __future__ import annotations

from pathlib import Path

from clipforge.core.models import Candidate, ClipMetadata, RunSummary


def write_reports(
    directory: Path,
    summary: RunSummary,
    rendered: list[ClipMetadata],
    review: list[Candidate],
    thumbs: dict[tuple[int, str], str],
) -> tuple[Path, Path]:
    """Write report.md and report.html."""
    md = directory / "report.md"
    html = directory / "report.html"
    md.write_text(_markdown(summary, rendered, review), encoding="utf-8")
    html.write_text(_html(summary, rendered, review, thumbs), encoding="utf-8")
    return md, html


def _markdown(summary: RunSummary, rendered: list[ClipMetadata], review: list[Candidate]) -> str:
    lines = [
        f"# ClipForge report — {summary.streamer}",
        "",
        f"- Source: {summary.source}",
        f"- Mode: {summary.mode}",
        f"- Duration: {summary.duration_s:.1f} s",
        f"- Chat: {'yes' if summary.chat_available else 'no — audio and transcript only'}",
        f"- LLM: {summary.llm_provider}",
        f"- Downloaded: {summary.bytes_downloaded} bytes; saved vs full file: {summary.bytes_saved} bytes",
        "",
        "## Stage times",
        "",
    ]
    for stage, seconds in summary.stage_seconds.items():
        lines.append(f"- {stage}: {seconds:.2f} s")
    if summary.warnings:
        lines.extend(["", "## Warnings", ""])
        lines.extend(f"- {warning}" for warning in summary.warnings)
    lines.extend(["", "## Clips", "", "| ID | Start | End | Score | Category | Platforms | Hook |", "|---|---|---|---|---|---|---|"])
    grouped: dict[int, list[ClipMetadata]] = {}
    for clip in rendered:
        grouped.setdefault(clip.clip_id, []).append(clip)
    for clip_id, clips in sorted(grouped.items()):
        first = clips[0]
        platforms = ", ".join(clip.platform for clip in clips)
        lines.append(
            f"| {clip_id:03d} | {first.source_start} | {first.source_end} | {first.virality_score:.1f} | "
            f"{first.primary_category} | {platforms} | {first.hook_title} |"
        )
    flagged = [clip for clip in rendered if clip.flags]
    lines.extend(["", "## Flagged moments", ""])
    if not flagged:
        lines.append("None.")
    else:
        lines.append("Timestamps only. The matched text is not stored.")
        for clip in flagged:
            for flag in clip.flags:
                lines.append(
                    f"- clip {clip.clip_id:03d} {clip.platform}: {flag.kind} at {flag.start:.2f}s, action {flag.action_taken or flag.action}"
                )
    lines.extend(["", "## Borderline", ""])
    if not review:
        lines.append("None.")
    else:
        for candidate in review:
            lines.append(
                f"- {candidate.start:.1f}–{candidate.end:.1f}s score {candidate.score:.1f} "
                f"{candidate.judgement.primary_category} {candidate.reject_reason or ''}".rstrip()
            )
    if not summary.chat_available or summary.llm_provider == "off":
        lines.extend(["", "## Notes", ""])
        if not summary.chat_available:
            lines.append("- Chat was unavailable, so scoring used audio and the transcript only.")
        if summary.llm_provider == "off":
            lines.append("- The LLM was off. Scores are heuristic and lower confidence.")
    lines.append("")
    lines.append("Music detection is a heuristic. It cannot guarantee that copyrighted music was caught.")
    lines.append("")
    return "\n".join(lines)


def _html(
    summary: RunSummary,
    rendered: list[ClipMetadata],
    review: list[Candidate],
    thumbs: dict[tuple[int, str], str],
) -> str:
    cards = []
    for clip in rendered:
        thumb = thumbs.get((clip.clip_id, clip.platform), "")
        image = f'<img src="{thumb}" alt="">' if thumb else ""
        cards.append(
            "<article>"
            f"{image}<h3>{clip.clip_id:03d} · {clip.platform} · {clip.virality_score:.1f}</h3>"
            f"<p>{clip.hook_title}</p><p>{clip.primary_category} · {clip.source_start}</p>"
            "</article>"
        )
    body = "\n".join(cards) or "<p>No clips rendered.</p>"
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>ClipForge report</title>"
        "<style>body{font-family:sans-serif;background:#111;color:#eee;margin:24px}"
        "section{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:16px}"
        "article{background:#1c1c1c;padding:12px;border-radius:8px}img{width:100%;border-radius:6px}</style>"
        f"</head><body><h1>{summary.streamer}</h1><p>{summary.source}</p>"
        f"<section>{body}</section><p>Review items: {len(review)}. "
        "Music detection cannot guarantee copyrighted audio was caught.</p></body></html>"
    )
