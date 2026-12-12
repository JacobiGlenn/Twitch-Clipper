"""A one-clip listen covers the VOD without downloading it, and a gutted window is restored."""

from __future__ import annotations

from clipforge.edit.edl import guard_window
from clipforge.ingest.fast_take import clip_window, plan_probes
from clipforge.render.loudness import usable_measurement


def test_probes_stay_inside_the_vod() -> None:
    windows = plan_probes(7789, 20, 14, 40)
    assert len(windows) == 20
    assert windows[0][0] >= 40
    assert windows[-1][1] <= 7789 - 40
    assert all(end - start == 14 for start, end in windows)
    assert windows[1][0] > windows[0][0]


def test_clip_window_keeps_the_lead() -> None:
    start, end = clip_window(3636, 7789, 20, 4)
    assert start == 3632
    assert end - start == 20
    near_end = clip_window(7788, 7789, 20, 4)
    assert near_end[1] == 7789
    assert near_end[1] - near_end[0] == 20


def test_a_silence_cut_cannot_erase_the_fight() -> None:
    edl = guard_window(66.5, 74.5, 68.5, [(66.75, 74.5)])
    assert edl.duration_s >= 7.9


def test_silent_loudnorm_is_not_fed_back() -> None:
    assert usable_measurement({"measured_I": "-inf", "measured_TP": "-1", "measured_LRA": "1", "measured_thresh": "-30", "offset": "0"}) is None
    kept = usable_measurement(
        {"measured_I": "-18.2", "measured_TP": "-1.1", "measured_LRA": "4", "measured_thresh": "-28", "offset": "0.2"}
    )
    assert kept is not None
