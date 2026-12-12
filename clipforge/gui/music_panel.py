"""Background music checkbox and volume sliders. Defaults come from music.yaml."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QSlider, QVBoxLayout, QWidget

from clipforge.audio.settings import load_music_settings


class MusicPanel(QWidget):
    """Editor and overview controls. Music stays off until the box is checked."""

    def __init__(self) -> None:
        super().__init__()
        settings = load_music_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)
        self.enabled = QCheckBox("Background music")
        self.enabled.setChecked(settings.enabled)
        music_label = QLabel("Music level")
        music_label.setObjectName("hint")
        self.music_level = QSlider(Qt.Orientation.Horizontal)
        self.music_level.setRange(0, 100)
        self.music_level.setValue(int(round(settings.music_level * 100)))
        source_label = QLabel("Game and stream audio")
        source_label.setObjectName("hint")
        self.source_level = QSlider(Qt.Orientation.Horizontal)
        self.source_level.setRange(0, 100)
        self.source_level.setValue(int(round(settings.source_audio_level * 100)))
        self.credit = QLabel("Credit for a track appears here when the license requires it.")
        self.credit.setObjectName("hint")
        self.credit.setWordWrap(True)
        layout.addWidget(self.enabled)
        layout.addWidget(music_label)
        layout.addWidget(self.music_level)
        layout.addWidget(source_label)
        layout.addWidget(self.source_level)
        layout.addWidget(self.credit)
        self.enabled.toggled.connect(self._sync_enabled)
        self._sync_enabled(self.enabled.isChecked())

    def music_gain(self) -> float:
        return self.music_level.value() / 100

    def source_gain(self) -> float:
        return self.source_level.value() / 100

    def show_credit(self, text: str) -> None:
        self.credit.setText(text or "Credit for a track appears here when the license requires it.")

    def _sync_enabled(self, on: bool) -> None:
        self.music_level.setEnabled(on)
        self.source_level.setEnabled(on)
