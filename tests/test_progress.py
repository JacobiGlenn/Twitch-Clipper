"""Overall progress stays monotonic and the ETA does not count up without cause."""

from __future__ import annotations

from clipforge.core.config import load_config
from clipforge.core.events import ProgressEvent
from clipforge.core.progress import ProgressTracker, format_eta_range
from clipforge.gui.job_view import JobView


def _tracker() -> ProgressTracker:
    return ProgressTracker(load_config().progress, clock=lambda: 0.0)


def test_stage_weights_live_in_yaml() -> None:
    config = load_config()
    weights = config.progress.stage_weights
    assert weights.ingest > 0
    assert weights.signals > 0
    assert weights.render > 0
    assert {step.key for step in config.progress.ui_steps} == {"ingest", "analyze", "pick", "render"}


def test_overall_progress_is_monotonic() -> None:
    tracker = ProgressTracker(load_config().progress, clock=lambda: 0.0)
    readings = []
    sequence = [
        ("ingest", 0.2),
        ("ingest", 0.9),
        ("ingest", 1.0),
        ("signals", 0.1),
        ("signals", 0.4),
        ("select", 0.5),
        ("edit", 0.6),
        ("render", 0.2),
        ("render", 0.8),
        ("output", 1.0),
        ("ingest", 0.1),
        ("signals", 0.2),
    ]
    now = 0.0
    last = 0.0
    for stage, fraction in sequence:
        now += 1.5
        snap = tracker.note(stage, fraction, now=now)
        assert snap.overall >= last
        last = snap.overall
        readings.append(snap.overall)
    assert readings[-1] >= readings[0]
    assert tracker.overall <= 1.0


def test_eta_hides_until_enough_signal() -> None:
    tracker = _tracker()
    snap = tracker.note("ingest", 0.01, now=1.0)
    assert snap.eta_seconds is None
    assert snap.eta_label is None


def test_eta_uses_smoothed_throughput_and_does_not_jump_up_when_progress_moves() -> None:
    tracker = ProgressTracker(load_config().progress, clock=lambda: 0.0)
    etas: list[float] = []
    now = 0.0
    overall_marks = [0.05, 0.12, 0.20, 0.28, 0.36, 0.45, 0.55, 0.66, 0.78, 0.90]
    last_eta = None
    last_overall = 0.0
    for overall in overall_marks:
        now += 8.0
        snap = tracker.note("render", overall, now=now)
        if snap.eta_seconds is None:
            continue
        if last_eta is not None and snap.overall > last_overall:
            assert snap.eta_seconds <= last_eta + 1e-6
        last_eta = snap.eta_seconds
        last_overall = snap.overall
        etas.append(snap.eta_seconds)
        assert snap.eta_label
        assert ":" not in snap.eta_label
    assert etas
    assert etas[-1] < etas[0]


def test_stalled_progress_does_not_use_elapsed_over_tiny_fraction() -> None:
    tracker = ProgressTracker(load_config().progress, clock=lambda: 0.0)
    now = 0.0
    for fraction in (0.08, 0.16, 0.24):
        now += 7.0
        tracker.note("signals", fraction, now=now)
    first = tracker.tick(now=now)
    assert first.eta_seconds is not None
    stalled = tracker.tick(now=now + 2.0)
    assert stalled.eta_seconds is not None
    assert stalled.eta_seconds <= first.eta_seconds + 2.0 * load_config().progress.eta.stall_rise + 1e-6
    naive = (now + 2.0) * (1 - stalled.overall) / max(stalled.overall, 1e-6)
    assert stalled.eta_seconds < naive


def test_eta_range_language() -> None:
    assert format_eta_range(20, 0.35) == "less than a minute"
    assert "minute" in format_eta_range(70, 0.2)
    assert format_eta_range(150, 0.2) == "a few minutes"


def test_job_view_bar_and_checklist_follow_events() -> None:
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    config = load_config()
    view = JobView(config)
    view.reset()
    view.add_event(
        ProgressEvent(
            job_id="job",
            stage="ingest",
            message="Downloading",
            fraction=0.5,
            overall=0.11,
            eta_label="a few minutes",
            payload={"ui_step": "ingest", "ui_status": {"ingest": "current", "analyze": "pending", "pick": "pending", "render": "pending"}},
        )
    )
    assert view.bar.value() == 110
    assert view.overall == 0.11
    assert "Get the video" in view.checklist.text()
    assert "now" in view.checklist.text()
    view.set_elapsed(12)
    assert "a few minutes" in view.elapsed.text()
    view.add_event(
        ProgressEvent(
            job_id="job",
            stage="signals",
            message="Measuring",
            fraction=0.4,
            overall=0.08,
            payload={"ui_step": "analyze", "ui_status": {"ingest": "done", "analyze": "current", "pick": "pending", "render": "pending"}},
        )
    )
    assert view.overall == 0.11
    assert view.bar.value() == 110
