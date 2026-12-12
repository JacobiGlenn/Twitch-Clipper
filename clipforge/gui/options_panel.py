"""Persisted run options. Defaults come from the YAML config."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QSpinBox,
    QWidget,
)

from clipforge.core.config import AppConfig


class OptionsPanel(QWidget):
    """The options the CLI flags also cover."""

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        form = QFormLayout(self)
        self.mode = QComboBox()
        self.mode.addItems(["smart_skim", "full_download", "local_analysis"])
        self.platforms = {
            key: QCheckBox(key)
            for key in config.platforms
        }
        for box in self.platforms.values():
            box.setChecked(True)
        self.min_length = QDoubleSpinBox()
        self.min_length.setRange(5, 180)
        self.min_length.setValue(config.selection.clip_min_s)
        self.max_length = QDoubleSpinBox()
        self.max_length.setRange(5, 180)
        self.max_length.setValue(config.selection.clip_max_s)
        self.max_clips = QSpinBox()
        self.max_clips.setRange(0, 100)
        self.max_clips.setSpecialValueText("Auto")
        self.sensitivity = QDoubleSpinBox()
        self.sensitivity.setRange(0.5, 2.0)
        self.sensitivity.setSingleStep(0.1)
        self.sensitivity.setValue(config.selection.sensitivity)
        self.caption_style = QComboBox()
        self.caption_style.addItems(list(config.caption_styles))
        self.outro = QCheckBox("Outro card")
        self.outro.setChecked(config.outro.enabled)
        self.outro_seconds = QDoubleSpinBox()
        self.outro_seconds.setRange(config.outro.min_s, config.outro.max_s)
        self.outro_seconds.setValue(config.outro.duration_s)
        self.llm = QComboBox()
        self.llm.addItems(["off", "anthropic", "openai", "ollama"])
        self.streamer = QLineEdit()
        self.streamer.setPlaceholderText("twitch login, required for local files")
        form.addRow("Mode", self.mode)
        for key, box in self.platforms.items():
            form.addRow(key, box)
        form.addRow("Min seconds", self.min_length)
        form.addRow("Max seconds", self.max_length)
        form.addRow("Max clips", self.max_clips)
        form.addRow("Sensitivity", self.sensitivity)
        form.addRow("Captions", self.caption_style)
        form.addRow(self.outro)
        form.addRow("Outro seconds", self.outro_seconds)
        form.addRow("LLM", self.llm)
        form.addRow("Streamer", self.streamer)

    def selected_platforms(self) -> list[str]:
        """Checked platform keys."""
        return [key for key, box in self.platforms.items() if box.isChecked()]
