"""Compact 1–5 star rating, tags, and notes. Saves as soon as a control changes."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from clipforge.core.config import AppConfig
from clipforge.core.models import ClipMetadata
from clipforge.feedback.models import ClipFeedback
from clipforge.feedback.snapshot import clip_key, snapshot_from_clip
from clipforge.feedback.store import FeedbackStore, utc_now


class FeedbackPanel(QWidget):
    """Stars, quick tags, and a notes line for the open clip."""

    saved = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.store = FeedbackStore(config)
        self._clip_path = None
        self._metadata: ClipMetadata | None = None
        self._rating = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(6)
        label = QLabel("How was this clip?")
        label.setObjectName("hint")
        stars = QHBoxLayout()
        stars.setSpacing(4)
        self.stars: list[QPushButton] = []
        for value in range(config.feedback.min_rating, config.feedback.max_rating + 1):
            button = QPushButton("☆")
            button.setObjectName("starButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            button.setFixedWidth(32)
            button.clicked.connect(lambda _checked=False, rating=value: self._set_rating(rating))
            self.stars.append(button)
            stars.addWidget(button)
        stars.addStretch(1)
        tags = QHBoxLayout()
        tags.setSpacing(6)
        self.tag_buttons: dict[str, QPushButton] = {}
        tag_col = QVBoxLayout()
        tag_col.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        for index, tag in enumerate(config.feedback.tags):
            button = QPushButton(tag)
            button.setObjectName("tagButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.toggled.connect(self._autosave)
            self.tag_buttons[tag] = button
            row.addWidget(button)
            if index % 3 == 2:
                tag_col.addLayout(row)
                row = QHBoxLayout()
                row.setSpacing(6)
        if row.count():
            row.addStretch(1)
            tag_col.addLayout(row)
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Optional note")
        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(config.feedback.notes_save_ms)
        self._notes_timer.timeout.connect(self._autosave)
        self.notes.textChanged.connect(lambda _text: self._notes_timer.start())
        self.notes.editingFinished.connect(self._autosave)
        self.status = QLabel("")
        self.status.setObjectName("hint")
        layout.addWidget(label)
        layout.addLayout(stars)
        layout.addLayout(tag_col)
        layout.addWidget(self.notes)
        layout.addWidget(self.status)
        self.setEnabled(False)

    def load_clip(self, metadata: ClipMetadata, clip_path) -> None:
        """Show any saved rating for this clip."""
        self._metadata = metadata
        self._clip_path = clip_path
        self.setEnabled(True)
        record = self.store.load(clip_key(metadata, clip_path))
        self._apply(record)

    def current_rating(self) -> int:
        """Star value, or 0 when none is chosen."""
        return self._rating

    def _apply(self, record: ClipFeedback | None) -> None:
        self.notes.blockSignals(True)
        for button in self.tag_buttons.values():
            button.blockSignals(True)
        if record is None:
            self._rating = 0
            self.notes.clear()
            for button in self.tag_buttons.values():
                button.setChecked(False)
            self.status.setText("Stars save as soon as you pick them.")
        else:
            self._rating = record.rating
            self.notes.setText(record.notes)
            chosen = set(record.tags)
            for tag, button in self.tag_buttons.items():
                button.setChecked(tag in chosen)
            self.status.setText("Saved.")
        for button in self.tag_buttons.values():
            button.blockSignals(False)
        self.notes.blockSignals(False)
        self._paint_stars()

    def _set_rating(self, rating: int) -> None:
        self._rating = rating
        self._paint_stars()
        self._autosave()

    def _paint_stars(self) -> None:
        for index, button in enumerate(self.stars, start=self.config.feedback.min_rating):
            filled = self._rating >= index
            button.setText("★" if filled else "☆")
            button.setChecked(filled)

    def _autosave(self) -> None:
        if self._metadata is None or self._clip_path is None or self._rating < self.config.feedback.min_rating:
            return
        tags = [tag for tag, button in self.tag_buttons.items() if button.isChecked()]
        record = ClipFeedback(
            clip_key=clip_key(self._metadata, self._clip_path),
            rating=self._rating,
            tags=tags,
            notes=self.notes.text().strip(),
            rated_at=utc_now(),
            snapshot=snapshot_from_clip(self._metadata, self._clip_path, self.config),
        )
        path = self.store.save(record)
        self.status.setText(f"Saved to {path.parent.name}.")
        self.saved.emit()
