"""The drop zone stays disabled until a destination folder is chosen."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from clipforge.gui.main_window import MainWindow


def test_destination_enables_drop_zone(tmp_path, app_config) -> None:
    _app = QApplication.instance() or QApplication([])
    window = MainWindow(app_config, skip_wizard=True)
    assert window.drop.isEnabled() is False
    window.set_destination(tmp_path)
    assert window.drop.isEnabled() is True
    assert str(tmp_path) in window.path_chip.text()
    assert "Free space" in window.space_label.text()
    assert window.options.platforms["tiktok"].isChecked()
