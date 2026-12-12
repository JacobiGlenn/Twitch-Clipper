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
        start = source_to_output(word.start, edl)
        end = source_to_output(word.end, edl)
        if start is None or end is None or end - start < 0.02:
            continue
        remapped.append(word.model_copy(update={"start": start, "end": end, "index": len(remapped)}))
    return remapped
