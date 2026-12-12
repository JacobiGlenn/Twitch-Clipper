"""Working tab states: idle, running, several jobs, cancel, done, failed."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from clipforge.core.events import ProgressEvent
from clipforge.gui.main_window import MainWindow
from clipforge.gui.tokens import load_tokens


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _event(**kwargs) -> ProgressEvent:
    payload = {
        "job_id": "job",
        "stage": "ingest",
        "message": "Downloading",
        "fraction": 0.4,
        "overall": 0.1,
    }
    payload.update(kwargs)
    return ProgressEvent(**payload)


def test_working_idle_has_a_next_step(app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.shell.tabs.buttons["working"].click()
    assert window.stack.currentWidget() is window.job_page
    assert window.job_view.status_chip.text() == "Idle"
    assert window.job_view.empty.title.text() == "No jobs yet"
    assert window.job_view.empty.action.isHidden() is False
    assert window.job_view.empty.action.text() == "Go to Create"
    assert window.job_view.library_button.isHidden()
    assert window.job_view.jobs_heading.isHidden()
    window.job_view.empty.action.click()
    assert window.stack.currentWidget() is window.home_page


def test_working_running_leads_with_stage_bar_and_eta(app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    view = window.job_view
    view.reset()
    assert view.status_chip.text() == "Working"
    assert view.eta.isHidden()
    view.add_event(
        _event(
            eta_label="a few minutes",
            payload={"ui_step": "ingest", "ui_status": {"ingest": "current", "analyze": "pending", "pick": "pending", "render": "pending"}},
        )
    )
    view.set_elapsed(18)
    assert view.stage.text() == "Get the video"
    assert view.bar.value() == 100
    assert "a few minutes" in view.elapsed.text()
    assert "a few minutes" in view.eta.text()
    assert view.cancel_button.isEnabled() is True
    assert view.library_button.isHidden()
    assert view.review_button.isHidden()
    assert view.retry_button.isHidden()
    assert view.log.toPlainText()
    window.shell.tabs.buttons["working"].click()
    panel = view.panel.layout()
    order = [panel.itemAt(index).widget() for index in range(panel.count()) if panel.itemAt(index).widget() is not None]
    assert order.index(view.bar) < order.index(view.actions)
    assert order.index(view.actions) < order.index(view.log)


def test_working_hides_eta_until_signal(app_config) -> None:
    _app()
    view = MainWindow(app_config, skip_wizard=True).job_view
    view.reset()
    view.add_event(_event(eta_label=None, overall=0.02))
    view.set_elapsed(4)
    assert "left" not in view.elapsed.text()
    assert view.eta.isHidden()


def test_working_lists_clips_as_they_finish(tmp_path, app_config) -> None:
    _app()
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9")
    view = MainWindow(app_config, skip_wizard=True).job_view
    view.reset()
    view.add_event(
        _event(
            stage="render",
            message="Rendered a clip",
            fraction=0.8,
            overall=0.7,
            payload={"file": str(tmp_path / "001.mp4"), "thumb": str(thumb), "clip_id": 1},
        )
    )
    assert view.clips.count() == 1
    assert view.clip_hint.isHidden()


def test_working_multiple_jobs_keep_session_rows(app_config) -> None:
    _app()
    view = MainWindow(app_config, skip_wizard=True).job_view
    view.reset(title="First video", job_id="one")
    view.mark_done(clip_count=2)
    view.reset(title="Second video", job_id="two")
    assert len(view.jobs()) == 2
    assert len(view.job_rows()) == 2
    assert view.jobs_scroll.isHidden() is False
    assert view.status_chip.text() == "Working"
    view.select_job("one")
    assert view.status_chip.text() == "Done"
    view.select_job("two")
    assert view.status_chip.text() == "Working"


def test_working_cancelling_disables_cancel(app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.job_view.reset()
    window.job_view.mark_cancelling()
    assert window.job_view.status_chip.text() == "Stopping"
    assert window.job_view.stage.text() == "Stopping"
    assert window.job_view.cancel_button.isEnabled() is False
    assert window.job_view.retry_button.isHidden()
    window.job_view.mark_cancelled()
    assert window.job_view.status_chip.text() == "Cancelled"
    assert window.job_view.status_chip.property("tone") == "cancelled"
    assert window.job_view.retry_button.isHidden() is False
    assert window.job_view.create_button.isHidden() is False
    window.job_view.create_button.click()
    assert window.stack.currentWidget() is window.home_page


def test_working_done_and_zero_clips(app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    view = window.job_view
    view.reset()
    view.mark_done(clip_count=0)
    assert view.status_chip.text() == "Done"
    assert "No clips" in view.detail.text()
    assert view.clip_hint.text() == "No clips from this run."
    assert "show up here as they finish" not in view.clip_hint.text()
    assert view.library_button.isEnabled() is True
    assert view.review_button.isEnabled() is False
    assert view.cancel_button.isHidden()
    view.library_button.click()
    assert window.stack.currentWidget() is window.library_page


def test_working_failed_points_to_the_log(app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window._failed("That VOD is private or expired.")
    view = window.job_view
    assert window.stack.currentWidget() is window.job_page
    assert view.status_chip.text() == "Failed"
    assert view.log_hint.isHidden() is False
    assert "log" in view.log_hint.text().lower()
    assert view.retry_button.isHidden() is False
    assert view.log_button.isHidden() is False
    assert view.library_button.isHidden()
    assert "platform" not in view.detail.text().lower()


def test_working_uses_tokens_not_hardcoded_color(app_config) -> None:
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "clipforge" / "gui" / "job_view.py"
    text = source.read_text(encoding="utf-8")
    import re

    assert re.search(r"#[0-9A-Fa-f]{3,8}", text) is None
    tokens = load_tokens()
    view = MainWindow(app_config, skip_wizard=True).job_view
    view.reset()
    margins = view.layout().contentsMargins()
    assert margins.left() == tokens.space.xl
    assert view.bar.maximumHeight() == 10 or view.bar.height() <= 10 + tokens.space.sm
