"""Overall progress stays monotonic and the ETA counts down honestly."""

from __future__ import annotations

from clipforge.core.config import load_config
from clipforge.core.events import ProgressEvent
from clipforge.core.progress import ProgressTracker, format_eta_label, format_eta_range
from clipforge.gui.job_view import JobView


def _tracker() -> ProgressTracker:
    return ProgressTracker(load_config().progress, clock=lambda: 0.0)


def test_stage_weights_live_in_yaml() -> None:
    config = load_config()
    weights = config.progress.stage_weights
    priors = config.progress.stage_prior_s
    assert weights.ingest > 0
    assert weights.signals > 0
    assert weights.render > 0
    assert weights.ingest + weights.signals > weights.render
    assert priors.ingest > priors.select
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


def test_fast_open_does_not_claim_under_a_minute_for_a_long_run() -> None:
    """A quick ingest must not lock the ETA at a false small number."""
    tracker = ProgressTracker(load_config().progress, clock=lambda: 0.0)
    now = 0.0
    for fraction in (0.2, 0.5, 0.8, 1.0):
        now += 2.0
        snap = tracker.note("ingest", fraction, now=now)
    assert snap.eta_seconds is not None
    assert snap.eta_seconds > 60
    assert snap.eta_label is not None
    assert snap.eta_label.startswith("about ")
    assert "min" in snap.eta_label
    assert "less than a minute" not in snap.eta_label
    later = tracker.note("signals", 0.15, now=now + 40.0)
    assert later.eta_seconds is not None
    assert later.eta_seconds > 60
    assert later.eta_label is not None
    assert later.eta_label.startswith("about ")


def test_displayed_minutes_only_count_down() -> None:
    tracker = ProgressTracker(load_config().progress, clock=lambda: 0.0)
    labels: list[str] = []
    now = 0.0
    sequence = [
        ("ingest", 0.4),
        ("ingest", 0.8),
        ("ingest", 1.0),
        ("signals", 0.3),
        ("signals", 0.7),
        ("signals", 1.0),
        ("select", 1.0),
        ("edit", 0.5),
        ("edit", 1.0),
        ("render", 0.4),
        ("render", 0.8),
    ]
    shown = None
    for stage, fraction in sequence:
        now += 12.0
        snap = tracker.note(stage, fraction, now=now)
        if not snap.eta_label:
            continue
        labels.append(snap.eta_label)
        if snap.eta_label.startswith("about "):
            minutes = int(snap.eta_label.split()[1])
            if shown is not None:
                assert minutes <= shown
            shown = minutes
        else:
            assert snap.eta_label == "finishing up"
    assert labels
    assert any(label.startswith("about ") for label in labels)


def test_finishing_up_instead_of_a_false_small_number() -> None:
    tracker = ProgressTracker(load_config().progress, clock=lambda: 0.0)
    now = 0.0
    for stage, fraction in (
        ("ingest", 1.0),
        ("signals", 1.0),
        ("select", 1.0),
        ("edit", 1.0),
        ("render", 0.92),
    ):
        now += 20.0
        snap = tracker.note(stage, fraction, now=now)
    assert snap.eta_label == "finishing up"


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
    assert format_eta_label(20, 50) == "finishing up"
    assert format_eta_label(70, 50) == "about 2 min"
    assert format_eta_label(150, 50) == "about 3 min"
    assert format_eta_range(150, 0.2) == "about 3 min"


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
            eta_label="about 4 min",
            payload={"ui_step": "ingest", "ui_status": {"ingest": "current", "analyze": "pending", "pick": "pending", "render": "pending"}},
        )
    )
    assert view.bar.value() == 110
    assert view.overall == 0.11
    assert "Get the video" in view.checklist.text()
    assert "now" in view.checklist.text()
    view.set_elapsed(12)
    assert "about 4 min" in view.elapsed.text()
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
