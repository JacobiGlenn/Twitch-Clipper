"""Two-week ratings summary for the desktop window."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from clipforge.core.config import AppConfig
from clipforge.feedback.report import build_report, format_report
from clipforge.feedback.store import FeedbackStore


class FeedbackReviewView(QWidget):
    """Last N days of ratings, tags, and suggested config changes."""

    back = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.store = FeedbackStore(config)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        self.back_button = QPushButton("Back")
        self.back_button.setObjectName("textButton")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        title = QLabel("Feedback review")
        title.setObjectName("stageTitle")
        header.addWidget(self.back_button)
        header.addStretch(1)
        header.addWidget(title)
        header.addStretch(1)
        hint = QLabel("This summary uses ratings saved in the ClipForge app folder, not the clip destination.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.body = QPlainTextEdit()
        self.body.setReadOnly(True)
        layout.addLayout(header)
        layout.addWidget(hint)
        layout.addWidget(self.body, 1)
        self.back_button.clicked.connect(self.back.emit)

    def refresh(self, days: int | None = None) -> str:
        """Rebuild the report, show it, and stamp the review date."""
        report = build_report(self.store, days)
        text = format_report(report)
        self.body.setPlainText(text)
        self.store.mark_reviewed()
        return text
