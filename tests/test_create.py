"""Create screen states, one-box source checks, and the unused confirm surface."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication, QWidget

from clipforge.gui.confirm_view import ConfirmView
from clipforge.gui.create_source import check_create_source
from clipforge.gui.main_window import MainWindow, _RunThread


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_create_empty_ready_and_one_box(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    assert window.start.text() == "Find clips"
    assert window.create_chip.text() == "Ready"
    assert window.start.isEnabled() is False
    assert window.link_input.parent() is window.drop
    assert window.drop.field is window.link_input
    assert "ClipForge Videos" in window._path_full
    assert window.captions_toggle.text() == "Subtitles"
    assert window.captions_state.text() == "On"
    window.captions_toggle.setChecked(False)
    assert window.captions_state.text() == "Off"
    window.link_input.setText("https://www.twitch.tv/videos/1")
    assert window.start.isEnabled() is True
    assert window._create_state == "ready"
    assert window.stack.currentWidget() is window.home_page
    assert window.confirm_page is not window.stack.currentWidget()


def test_invalid_sources_stay_on_create_with_a_reason(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    window.link_input.setText("https://www.twitch.tv/someone")
    window._find_clips()
    assert window.stack.currentWidget() is window.home_page
    assert "channel page" in window.banner.text()
    assert window.next_action.isHidden() is False
    assert window.recover.isHidden() is False
    assert window.create_chip.text() == "Needs a fix"
    notes = tmp_path / "notes.txt"
    notes.write_text("no", encoding="utf-8")
    window.link_input.setText(str(notes))
    window._find_clips()
    assert "not a video" in window.banner.text()
    window.link_input.setText(str(tmp_path / "missing.mp4"))
    window._find_clips()
    assert "no file" in window.banner.text().lower()
    window.link_input.setText("https://example.com/video")
    window._find_clips()
    assert "not a Twitch" in window.banner.text()
    assert window.confirm.make_button.isEnabled() is False


def test_valid_video_and_twitch_links(tmp_path, app_config) -> None:
    video = tmp_path / "stream.mp4"
    video.write_bytes(b"fake")
    checked = check_create_source(str(video), [], app_config, destination_ready=True)
    assert checked.ok is True
    assert checked.is_url is False
    vod = check_create_source("twitch.tv/videos/99", [], app_config, destination_ready=True)
    assert vod.ok is True
    assert vod.source == "https://twitch.tv/videos/99"
    empty = check_create_source("", [], app_config, destination_ready=True)
    assert empty.ok is False
    assert "empty" in empty.reason.lower()


def test_find_clips_goes_to_working_not_confirm(tmp_path, app_config, monkeypatch) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    monkeypatch.setattr(_RunThread, "start", lambda self: None)
    window.link_input.setText("https://www.twitch.tv/videos/2956233994")
    window._find_clips()
    assert window.stack.currentWidget() is window.job_page
    assert window.stack.currentWidget() is not window.confirm_page
    assert window.shell.tabs.buttons["working"].isChecked()
    assert window._create_state == "running"
    assert window.watch.isHidden() is False


def test_export_actions_hide_until_a_clip_exists(tmp_path, app_config) -> None:
    from tests.test_gui import _clip_json
    from clipforge.gui.clip_cards import card_from_clip_file

    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    assert window.export_button.isHidden()
    assert window.select_all.isHidden()
    assert window.folder_button.isHidden()
    json_path = _clip_json(tmp_path / "run" / "shared" / "001_clip.json", 1, "shared")
    window.results.upsert(card_from_clip_file(json_path, app_config))
    window._refresh_export()
    assert window.export_button.isHidden() is False
    assert window.folder_button.isHidden() is False


def test_tab_order_starts_at_the_box(tmp_path, app_config) -> None:
    app = _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    window.link_input.setText("https://www.twitch.tv/videos/1")
    window.show()
    app.processEvents()
    window.link_input.setFocus()
    app.processEvents()
    assert window.focusWidget() is window.link_input
    window.focusNextChild()
    app.processEvents()
    focused = window.focusWidget()
    assert focused is window.start or _is_child(focused, window.start)


def test_confirm_states_disable_make_until_ready() -> None:
    _app()
    view = ConfirmView()
    assert view.make_button.isEnabled() is False
    view.show_loading("https://www.twitch.tv/videos/1")
    assert view.status_chip.text() == "Checking"
    assert view.make_button.isEnabled() is False
    view.show_error("That VOD is private or expired.")
    assert view.status_chip.text() == "Failed"
    assert view.make_button.isEnabled() is False
    assert view.test_button.isEnabled() is False
    assert "Create" in view.next_action.text()
    view.show_ready({"title": "Ranked stream", "streamer": "tester", "duration": 3600})
    assert view.status_chip.text() == "Ready"
    assert view.make_button.isEnabled() is True
    view.make_button.click()
    view.show_idle()
    assert view.make_button.isEnabled() is False


def test_create_has_no_platform_choice(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    blob = " ".join(
        widget.text()
        for widget in window.home_page.findChildren(QWidget)
        if hasattr(widget, "text") and callable(widget.text)
    ).lower()
    for banned in ("tiktok", "instagram", "facebook reels", "instagram reels"):
        assert banned not in blob


def _is_child(widget: QWidget | None, ancestor: QWidget) -> bool:
    current = widget
    while current is not None:
        if current is ancestor:
            return True
        current = current.parentWidget()
    return False
