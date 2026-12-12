"""Ratings live in the app data folder and the two-week report reads them back."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from clipforge.cli import app
from clipforge.core.models import ClipMetadata
from clipforge.core.paths import user_dir
from clipforge.feedback.models import ClipFeedback, ClipSnapshot
from clipforge.feedback.report import build_report, format_report
from clipforge.feedback.snapshot import clip_key, snapshot_from_clip
from clipforge.feedback.store import FeedbackStore, feedback_dir, utc_now
from clipforge.gui.about_dialog import AboutDialog
from clipforge.gui.feedback_panel import FeedbackPanel
from clipforge.gui.feedback_review import FeedbackReviewView
from clipforge.gui.main_window import MainWindow
from clipforge.gui.tokens import load_tokens
from typer.testing import CliRunner


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch) -> None:
    """Each test gets its own app data folder so ratings do not leak."""
    home = tmp_path / "clipforge-home"
    home.mkdir()
    monkeypatch.setenv("CLIPFORGE_HOME", str(home))


def _metadata(**overrides) -> ClipMetadata:
    payload = {
        "clip_id": 1,
        "platform": "tiktok",
        "vod_id": "123",
        "streamer": "caster",
        "source_start": "0:00",
        "source_end": "0:20",
        "source_start_s": 10,
        "source_end_s": 30,
        "clip_length_s": 18,
        "outro_length_s": 0,
        "virality_score": 8.2,
        "reasons": ["clear payoff", "audible speech"],
        "biggest_retention_risk": "slow hook",
        "primary_category": "funny",
        "categories": ["funny"],
        "platform_fit": {"tiktok": 8},
        "hook_title": "Watch This Moment",
        "layout": "blur_fill",
        "files": {},
    }
    payload.update(overrides)
    return ClipMetadata.model_validate(payload)


def _record(app_config, clip_path: Path, rating: int, tags: list[str], notes: str, **snap) -> ClipFeedback:
    metadata = _metadata(**{key: snap[key] for key in snap if key in ClipMetadata.model_fields})
    snapshot = snapshot_from_clip(metadata, clip_path, app_config)
    data = snapshot.model_dump()
    data.update({key: snap[key] for key in snap if key in ClipSnapshot.model_fields})
    return ClipFeedback(
        clip_key=clip_key(metadata, clip_path),
        rating=rating,
        tags=tags,
        notes=notes,
        rated_at=utc_now(),
        snapshot=ClipSnapshot.model_validate(data),
    )


def test_feedback_stays_in_app_dir(app_config, tmp_path) -> None:
    dest = tmp_path / "clips"
    dest.mkdir()
    store = FeedbackStore(app_config)
    clip = tmp_path / "clip.json"
    clip.write_text("{}", encoding="utf-8")
    record = _record(app_config, clip, 5, ["great moment"], "clean punchline")
    path = store.save(record)
    assert path.is_file()
    assert path.parent == feedback_dir(app_config)
    assert path.parent.parent == user_dir(app_config.paths.settings_dirname)
    assert list(dest.rglob("*")) == []
    loaded = store.load(record.clip_key)
    assert loaded is not None
    assert loaded.rating == 5
    assert loaded.snapshot.vod_id == "123"
    assert loaded.snapshot.streamer == "caster"
    assert loaded.snapshot.hook_title == "Watch This Moment"
    assert loaded.snapshot.config_hash
    assert loaded.snapshot.git_version
    index = store.load_index()
    assert index.clips[0].clip_key == record.clip_key
    assert (feedback_dir(app_config) / app_config.paths.feedback_index_filename).is_file()


def test_report_groups_and_suggests(app_config, tmp_path) -> None:
    store = FeedbackStore(app_config)
    for index, (rating, tags, notes, category, score, duration, padding) in enumerate(
        [
            (5, ["great moment"], "loved it", "funny", 8.5, 12, 4),
            (4, ["great moment"], "good", "clutch_skill", 8.0, 14, 4),
            (2, ["bad captions", "boring"], "hard to read", "funny", 7.9, 28, 10),
            (1, ["bad cut", "missing context"], "cut too soon", "fail_rage", 7.4, 32, 12),
        ],
        start=1,
    ):
        clip = tmp_path / f"{index}.json"
        clip.write_text("{}", encoding="utf-8")
        record = _record(
            app_config,
            clip,
            rating,
            tags,
            notes,
            clip_id=index,
            primary_category=category,
            virality_score=score,
            clip_length_s=duration,
        )
        snap = record.snapshot.model_copy(update={"padding_s": padding, "score": score, "duration_s": duration, "category": category})
        store.save(record.model_copy(update={"snapshot": snap}))
    report = build_report(store, days=14)
    text = format_report(report)
    assert report.clip_count == 4
    assert report.average_rating == 3.0
    assert "funny" in report.by_category
    assert "caster" in report.by_streamer
    assert report.top_tags[0][0] == "great moment"
    assert report.highest[0].rating == 5
    assert report.lowest[0].notes == "cut too soon"
    assert "bad captions" in text
    assert "min_score" in text or "lead_s" in text or "clip_max_s" in text
    result = CliRunner().invoke(app, ["feedback", "report", "--days", "14"])
    assert result.exit_code == 0
    assert "Average rating" in result.stdout


def test_review_prompt_after_interval(app_config, tmp_path) -> None:
    store = FeedbackStore(app_config)
    clip = tmp_path / "old.json"
    clip.write_text("{}", encoding="utf-8")
    record = _record(app_config, clip, 4, [], "ok")
    old = (datetime.now(timezone.utc) - timedelta(days=15)).replace(microsecond=0).isoformat()
    store.save(record.model_copy(update={"rated_at": old}))
    assert store.due_for_review() is True
    store.mark_reviewed()
    assert store.due_for_review() is False
    store.mark_reviewed((datetime.now(timezone.utc) - timedelta(days=15)).replace(microsecond=0).isoformat())
    assert store.due_for_review() is True


def test_editor_saves_stars_on_submit(app_config, tmp_path) -> None:
    _app = QApplication.instance() or QApplication([])
    window = MainWindow(app_config, skip_wizard=True)
    run = tmp_path / "run"
    platform = run / "tiktok"
    platform.mkdir(parents=True)
    mp4 = platform / "clip.mp4"
    mp4.write_bytes(b"not-a-real-mp4")
    payload = json.loads(_metadata(files={"mp4": str(mp4)}).model_dump_json())
    clip_json = platform / "clip.json"
    clip_json.write_text(json.dumps(payload), encoding="utf-8")
    window.review.load_folder(run)
    assert window.review.feedback.state() == "filled"
    assert window.review.feedback.submit.isEnabled() is False
    window.review.feedback.stars[3].click()
    window.review.feedback.tag_buttons["great moment"].click()
    window.review.feedback.notes.setText("keep this one")
    assert window.review.feedback.submit.isEnabled() is True
    window.review.feedback.submit.click()
    assert window.review.feedback.state() == "submitted"
    assert "Thanks" in window.review.feedback.thanks.title.text()
    store = FeedbackStore(app_config)
    records = store.load_all()
    assert records
    match = [item for item in records if item.notes == "keep this one"]
    assert match
    assert match[0].rating == 4
    assert "great moment" in match[0].tags
    assert match[0].snapshot.platform == "tiktok"
    window.review_ratings.click()
    assert window.stack.currentWidget() is window.feedback_review_page
    assert "Average rating" in window.feedback_review.body.toPlainText()
    assert window.feedback_review.state() == "filled"
    window.feedback_review.done.click()
    assert window.stack.currentWidget() is window.home_page
    window.feedback_prompt.setVisible(True)
    assert window.feedback_prompt.text().startswith("Time to review")


def test_rating_panel_states_and_keyboard(app_config, tmp_path) -> None:
    app = QApplication.instance() or QApplication([])
    panel = FeedbackPanel(app_config)
    panel.show()
    app.processEvents()
    assert panel.state() == "empty"
    assert panel.submit.isEnabled() is False
    clip = tmp_path / "clip.json"
    clip.write_text("{}", encoding="utf-8")
    panel.load_clip(_metadata(), clip)
    assert panel.state() == "filled"
    panel.submit_rating()
    assert panel.state() == "error"
    assert panel.error.isVisible()
    tokens = load_tokens()
    for star in panel.stars:
        assert star.width() >= tokens.hit.min_px or star.minimumWidth() >= tokens.hit.min_px
        assert star.accessibleName()
    panel.stars[0].setFocus()
    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_4, Qt.KeyboardModifier.NoModifier)
    panel.eventFilter(panel.stars[0], event)
    assert panel.current_rating() == 4
    right = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    panel.rating.keyPressEvent(right)
    assert panel.current_rating() == 5
    panel.rating.set_value(2)
    home = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Home, Qt.KeyboardModifier.NoModifier)
    panel.rating.keyPressEvent(home)
    assert panel.current_rating() == 1
    end = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_End, Qt.KeyboardModifier.NoModifier)
    panel.rating.keyPressEvent(end)
    assert panel.current_rating() == 5

    def boom(_record):
        raise OSError("disk full")

    panel.store.save = boom  # type: ignore[method-assign]
    panel.submit.click()
    assert panel.state() == "error"
    assert "could not be saved" in panel.error.text()
    assert panel.retry.isVisible()


def test_review_empty_reminder_and_error(app_config, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    view = FeedbackReviewView(app_config)
    view.show()
    app.processEvents()
    view.refresh()
    assert view.state() == "empty"
    assert view.empty.title.text() == "No ratings in this window yet"
    store = FeedbackStore(app_config)
    clip = Path("/tmp/clipforge-review.json")
    record = _record(app_config, clip, 4, ["great moment"], "ok")
    store.save(record)
    old = (datetime.now(timezone.utc) - timedelta(days=15)).replace(microsecond=0).isoformat()
    store.mark_reviewed(old)
    view.refresh()
    assert view.state() == "filled"
    assert view.reminder.isVisible()
    assert "Time to review" in view.reminder.text()

    def boom(*_args, **_kwargs):
        raise RuntimeError("broken")

    monkeypatch.setattr("clipforge.gui.feedback_review.build_report", boom)
    view.refresh()
    assert view.state() == "error"
    assert view.retry.isVisible()


def test_about_dialog_names_author_and_version() -> None:
    _app = QApplication.instance() or QApplication([])
    dialog = AboutDialog()
    assert dialog.author.text() == "Jacobi Glenn"
    assert dialog.handle.text() == "@JacobiGlenn"
    assert dialog.version.text()
    assert dialog.close_button.text() == "Close"
    dialog.close_button.click()
    assert dialog.result() == dialog.DialogCode.Accepted
