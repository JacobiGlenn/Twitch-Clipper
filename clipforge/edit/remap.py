"""Map source timestamps through an EDL onto the output timeline."""

from __future__ import annotations

from clipforge.core.models import EDL, WordToken


def source_to_output(time_s: float, edl: EDL) -> float | None:
    """Map a source time onto the output, or None if that time was cut."""
    cursor = 0.0
    for segment in edl.segments:
        length = segment.src_end - segment.src_start
        if segment.src_start <= time_s <= segment.src_end:
            return cursor + (time_s - segment.src_start)
        cursor += length
    return None


def output_to_source(time_s: float, edl: EDL) -> float | None:
    """Map an output time back onto the source, or None if it is past the end."""
    cursor = 0.0
    for segment in edl.segments:
        length = segment.src_end - segment.src_start
        if cursor <= time_s <= cursor + length:
            return segment.src_start + (time_s - cursor)
        cursor += length
    return None


def remap_words(words: list[WordToken], edl: EDL) -> list[WordToken]:
    """Keep words that sit fully inside a kept segment and shift them onto output time."""
    remapped: list[WordToken] = []
    for word in words:
        if word.end < edl.source_start or word.start > edl.source_end:
            continue
        start = _edge(word.start, edl, prefer_end=False)
        end = _edge(word.end, edl, prefer_end=True)
        if start is None or end is None or end - start < 0.02:
            continue
        remapped.append(word.model_copy(update={"start": start, "end": end, "index": len(remapped)}))
    return remapped


def _edge(time_s: float, edl: EDL, *, prefer_end: bool) -> float | None:
    """Map a word edge. A word cut by a silence trim keeps the part that stayed."""
    mapped = source_to_output(time_s, edl)
    if mapped is not None:
        return mapped
    for segment in edl.segments:
        if segment.src_start <= time_s <= segment.src_end:
            return source_to_output(segment.src_end if prefer_end else segment.src_start, edl)
        if time_s < segment.src_start:
            return None if prefer_end else source_to_output(segment.src_start, edl)
    return None
