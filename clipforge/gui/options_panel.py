"""Extra choices, tucked behind More options. Defaults come from the YAML config."""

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
from clipforge.gui.music_panel import MusicPanel

_MODES = (
    ("Fast — only the good parts", "smart_skim"),
    ("Best quality — the whole VOD", "full_download"),
    ("A video already on this Mac", "local_analysis"),
)
_PLATFORM_LABELS = {
    "tiktok": "TikTok",
    "instagram_reels": "Instagram Reels",
    "facebook_reels": "Facebook Reels",
}


class OptionsPanel(QWidget):
    """The options the CLI flags also cover."""

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        form = QFormLayout(self)
        form.setContentsMargins(0, 8, 0, 0)
        self.mode = QComboBox()
        for label, value in _MODES:
            self.mode.addItem(label, value)
        self.platforms = {key: QCheckBox(_PLATFORM_LABELS.get(key, key)) for key in config.platforms}
        for box in self.platforms.values():
            box.setChecked(True)
        self.min_length = QDoubleSpinBox()
        self.min_length.setRange(5, 180)
        self.min_length.setValue(config.selection.clip_min_s)
        self.min_length.setSuffix(" s")
        self.max_length = QDoubleSpinBox()
        self.max_length.setRange(5, 180)
        self.max_length.setValue(config.selection.clip_max_s)
        self.max_length.setSuffix(" s")
        self.max_clips = QSpinBox()
        self.max_clips.setRange(0, 100)
        self.max_clips.setSpecialValueText("Auto")
        self.sensitivity = QDoubleSpinBox()
        self.sensitivity.setRange(0.5, 2.0)
        self.sensitivity.setSingleStep(0.1)
        self.sensitivity.setValue(config.selection.sensitivity)
        self.caption_style = QComboBox()
        self.caption_style.addItems(list(config.caption_styles))
        self.outro = QCheckBox("End card")
        self.outro.setChecked(config.outro.enabled)
        self.outro_seconds = QDoubleSpinBox()
        self.outro_seconds.setRange(config.outro.min_s, config.outro.max_s)
        self.outro_seconds.setValue(config.outro.duration_s)
        self.outro_seconds.setSuffix(" s")
        self.llm = QComboBox()
        for label, value in (
            ("Off — no key needed", "off"),
            ("Anthropic", "anthropic"),
            ("OpenAI", "openai"),
            ("Ollama", "ollama"),
        ):
            self.llm.addItem(label, value)
        self.streamer = QLineEdit()
        self.streamer.setPlaceholderText("Only needed for a video file")
        self.music = MusicPanel()
        form.addRow("How to fetch", self.mode)
        for key, box in self.platforms.items():
            form.addRow(_PLATFORM_LABELS.get(key, key), box)
        form.addRow("Shortest clip", self.min_length)
        form.addRow("Longest clip", self.max_length)
        form.addRow("How many", self.max_clips)
        form.addRow("Sensitivity", self.sensitivity)
        form.addRow("Caption look", self.caption_style)
        form.addRow(self.outro)
        form.addRow("End card length", self.outro_seconds)
        form.addRow("AI judge", self.llm)
        form.addRow("Streamer", self.streamer)
        form.addRow(self.music)

    def selected_platforms(self) -> list[str]:
        """Checked platform keys."""
        return [key for key, box in self.platforms.items() if box.isChecked()]

    def mode_value(self) -> str:
        """Run mode key, not the label on screen."""
        return str(self.mode.currentData())

    def llm_value(self) -> str:
        """LLM provider key."""
        return str(self.llm.currentData())
