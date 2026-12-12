"""Edit decision lists built by subtracting cuts from a source window."""

from __future__ import annotations

from clipforge.core.models import EDL, EDLSegment


def subtract_ranges(start: float, end: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Remove cut ranges from a window. Touching leftovers shorter than a frame are dropped."""
    spans = [(start, end)]
    for cut_start, cut_end in sorted(cuts):
        updated: list[tuple[float, float]] = []
        for span_start, span_end in spans:
            if cut_end <= span_start or cut_start >= span_end:
                updated.append((span_start, span_end))
                continue
            if cut_start > span_start:
                updated.append((span_start, cut_start))
            if cut_end < span_end:
                updated.append((cut_end, span_end))
        spans = [(span_start, span_end) for span_start, span_end in updated if span_end - span_start > 0.04]
    return spans


def shift_edl(edl: EDL, offset_s: float) -> EDL:
    """Move source times so they match a file that starts at offset_s of the VOD."""
    return edl.model_copy(
        update={
            "segments": [
                segment.model_copy(update={"src_start": segment.src_start - offset_s, "src_end": segment.src_end - offset_s})
                for segment in edl.segments
            ],
            "punchline_ts": edl.punchline_ts - offset_s,
            "source_start": edl.source_start - offset_s,
            "source_end": edl.source_end - offset_s,
        }
    )


def guard_window(
    start: float,
    end: float,
    punchline: float,
    cuts: list[tuple[float, float]],
    min_s: float = 0,
) -> EDL:
    """Keep the whole window when cuts would drop it under the clip minimum."""
    edl = make_edl(start, end, punchline, cuts)
    window = end - start
    floor = max(min_s, 4.0 if window > 1 else 0.0)
    if window + 1e-3 >= min_s and edl.duration_s + 1e-3 < max(floor, window * 0.5):
        return make_edl(start, end, punchline, [])
    return edl


def apply_output_trim(edl: EDL, trim_start_s: float, trim_end_s: float) -> EDL:
    """Keep only the output window between trim_start_s and trim_end_s."""
    from clipforge.edit.remap import output_to_source

    start = output_to_source(max(0.0, trim_start_s), edl)
    end = output_to_source(max(trim_start_s, trim_end_s), edl)
    if start is None or end is None or end <= start:
        return edl
    kept: list[EDLSegment] = []
    for segment in edl.segments:
        src_start = max(segment.src_start, start)
        src_end = min(segment.src_end, end)
        if src_end - src_start > 0.04:
            kept.append(segment.model_copy(update={"src_start": src_start, "src_end": src_end}))
    if not kept:
        return edl
    return edl.model_copy(update={"segments": kept, "source_start": kept[0].src_start, "source_end": kept[-1].src_end})


def apply_word_cuts(edl: EDL, spans: list[tuple[float, float]]) -> EDL:
    """Drop source spans that correspond to words the editor marked for cutting."""
    cuts = [(start, end) for start, end in spans if end > start]
    if not cuts:
        return edl
    spans_kept = subtract_ranges(edl.source_start, edl.source_end, cuts)
    kept = []
    for span_start, span_end in spans_kept:
        for segment in edl.segments:
            src_start = max(segment.src_start, span_start)
            src_end = min(segment.src_end, span_end)
            if src_end - src_start > 0.04:
                kept.append(EDLSegment(src_start=src_start, src_end=src_end, transition=segment.transition))
    if not kept:
        return edl
    return edl.model_copy(update={"segments": kept, "source_start": kept[0].src_start, "source_end": kept[-1].src_end})


def make_edl(start: float, end: float, punchline: float, cuts: list[tuple[float, float]]) -> EDL:
    """Build an EDL. With no cuts this is a single segment."""
    spans = subtract_ranges(start, end, cuts)
    if not spans:
        spans = [(start, end)]
    return EDL(
        segments=[EDLSegment(src_start=span_start, src_end=span_end) for span_start, span_end in spans],
        punchline_ts=punchline,
        source_start=start,
        source_end=end,
    )
