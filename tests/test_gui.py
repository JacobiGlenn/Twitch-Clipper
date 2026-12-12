"""The home screen is a centered link box, and clips default to Files."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from clipforge.core.paths import default_files_dir
from clipforge.gui.main_window import MainWindow


def test_link_box_is_the_way_in(tmp_path, app_config) -> None:
    _app = QApplication.instance() or QApplication([])
    window = MainWindow(app_config, skip_wizard=True)
    assert window.link_input.placeholderText().startswith("https://www.twitch.tv/videos/")
    assert window.start.text() == "Continue"
    assert window.start.isEnabled() is False
    window.set_destination(tmp_path)
    window.link_input.setText("https://www.twitch.tv/videos/1")
    assert window.start.isEnabled() is True
    assert window.options.platforms["tiktok"].isChecked()
    assert "free" in window.space_label.text()
    assert window.confirm.make_button.text() == "Make clips"
    assert window.confirm.test_button.text() == "Make one test clip"
    assert window.confirm.game_value() == "valorant"
    assert window.confirm.unlimited.text() == "As many as it finds"
    window.confirm.unlimited.setChecked(True)
    assert window.confirm.clip_limit() is None
    window.confirm._duration = 600
    window.confirm.part_start.setText("0:10")
    window.confirm.part_end.setText("1:00")
    window.confirm._add_part()
    assert window.confirm.windows() == [[10.0, 60.0]]
    assert window.job_view.back_button.text() == "Back"
    assert window.job_view.cancel_button.text() == "Cancel"
    assert "Get the video" in window.job_view.checklist.text()
    assert "Analyze" in window.job_view.checklist.text()
    assert "Pick moments" in window.job_view.checklist.text()
    assert "Render" in window.job_view.checklist.text()
    assert window.review.back_button.text() == "Back to progress"
    assert window.review.rerender.text() == "Re-render"
    assert window.review.export_button.text() == "Export"
    assert window.review.player.play.text() == "Play"
    assert window.review.zoom.minimum() < 100
    assert window.review.zoom.maximum() > 100
    window.confirm.back.emit()
    assert window.stack.currentWidget() is window.home_page


def test_default_folder_is_files() -> None:
    assert default_files_dir().name == "Files"
