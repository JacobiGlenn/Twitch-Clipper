"""A clip stays inside one VOD block, and a saved moment is not clipped again."""

from __future__ import annotations

from pathlib import Path

from clipforge.edit.remap import remap_words
from clipforge.core.models import EDL, EDLSegment, WordToken
from clipforge.ingest.fast_take import plan_minutes
from clipforge.select.blocks import fit_block, overlaps, remember_clip, used_ranges
from clipforge.signals.hud import count_skulls


def test_minute_blocks_cover_the_vod() -> None:
    windows = plan_minutes(7789, 60, 14, 40)
    assert len(windows) > 20
    assert windows[0][0] >= 40
    assert windows[-1][1] <= 7789 - 40
    assert windows[1][0] - windows[0][0] == 60


def test_a_clip_cannot_cross_a_join() -> None:
    spans = [(100.0, 0.0, 60.0), (1300.0, 60.0, 60.0)]
    fitted = fit_block(40.0, 90.0, 50.0, spans, 180, 25)
    assert fitted is not None
    start, end = fitted
    assert start >= 0
    assert end <= 60
    assert end - start <= 180


def test_saved_moments_are_skipped(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CLIPFORGE_HOME", str(tmp_path))
    clip = tmp_path / "saved.mp4"
    clip.write_bytes(b"clip")
    remember_clip(".clipforge", "2956233994", 120.0, 160.0, clip)
    ranges = used_ranges(".clipforge", "2956233994")
    assert overlaps(130.0, 150.0, ranges)
    assert not overlaps(400.0, 430.0, ranges)
    clip.unlink()
    assert used_ranges(".clipforge", "2956233994") == []


def test_a_cut_word_stays_on_the_spoken_time() -> None:
    edl = EDL(source_start=0, source_end=4, punchline_ts=1.2, segments=[EDLSegment(src_start=1.0, src_end=3.0)])
    words = [WordToken(index=0, start=0.8, end=1.4, text="swing")]
    remapped = remap_words(words, edl)
    assert len(remapped) == 1
    assert remapped[0].start == 0
    assert remapped[0].end > remapped[0].start


def test_a_kill_skull_is_a_small_bright_mark() -> None:
    import numpy as np

    feed = np.zeros((80, 120, 3), dtype=np.uint8)
    feed[20:34, 40:54] = 255
    assert count_skulls(feed) >= 1
    assert count_skulls(np.zeros((80, 120, 3), dtype=np.uint8)) == 0
