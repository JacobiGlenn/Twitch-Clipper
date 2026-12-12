"""The processing screen. The bar stays here so the home screen can come back to it."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from clipforge.core.events import ProgressEvent

_STAGE = {
    "ingest": "Getting the video",
    "signals": "Finding the moments",
    "select": "Choosing clips",
    "edit": "Cutting",
    "render": "Rendering the vertical clips",
    "output": "Saved",
}
_SPAN = {
    "ingest": (0.0, 0.2),
    "signals": (0.2, 0.45),
    "select": (0.45, 0.55),
    "edit": (0.55, 0.62),
    "render": (0.62, 0.95),
    "output": (0.95, 1.0),
}


def format_elapsed(seconds: float) -> str:
    """Clock text for the processing screen."""
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class JobView(QWidget):
    """Progress, elapsed time, finished clips, and the actions for this run."""

    back = Signal()
    open_folder = Signal()
    open_review = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(12)
        self.back_button = QPushButton("Back")
        self.back_button.setObjectName("textButton")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stage = QLabel("Starting")
        self.stage.setObjectName("stageTitle")
        self.stage.setWordWrap(True)
        self.detail = QLabel("This can take a few minutes on a long VOD.")
        self.detail.setObjectName("hint")
        self.detail.setWordWrap(True)
        self.elapsed = QLabel("0:00")
        self.elapsed.setObjectName("hint")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        self.clips = QListWidget()
        self.clips.setViewMode(QListWidget.ViewMode.IconMode)
        self.clips.setIconSize(QSize(108, 160))
        self.overall = 0.0
        self.clips.setMovement(QListWidget.Movement.Static)
        self.clips.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.clips.setSpacing(8)
        self.clips.setMinimumHeight(120)
        self.clips.setMaximumHeight(200)
        self.clip_hint = QLabel("Clips show up here as they finish.")
        self.clip_hint.setObjectName("hint")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(140)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("textButton")
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.review_button = QPushButton("Look at the clips")
        self.review_button.setObjectName("textButton")
        self.review_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.folder_button = QPushButton("Show the folder")
        self.folder_button.setObjectName("primary")
        self.folder_button.setCursor(Qt.CursorShape.PointingHandCursor)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.review_button)
        actions.addStretch(1)
        actions.addWidget(self.folder_button)
        layout.addWidget(self.back_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.stage)
        layout.addWidget(self.detail)
        layout.addWidget(self.elapsed)
        layout.addWidget(self.bar)
        layout.addWidget(self.clip_hint)
        layout.addWidget(self.clips)
        layout.addWidget(self.log)
        layout.addLayout(actions)
        layout.addStretch(1)
        self.back_button.clicked.connect(self.back.emit)
        self.review_button.clicked.connect(self.open_review.emit)
        self.folder_button.clicked.connect(self.open_folder.emit)

    def reset(self) -> None:
        """Clear the screen for a new run."""
        self.stage.setText("Starting")
        self.detail.setText("This can take a few minutes on a long VOD.")
        self.elapsed.setText("0:00")
        self.bar.setValue(0)
        self.overall = 0.0
        self.clips.clear()
        self.clip_hint.show()
        self.log.clear()
        self.cancel_button.setEnabled(True)

    def set_elapsed(self, seconds: float, eta_seconds: float | None = None) -> None:
        """Update the clock. ETA appears once the bar has moved."""
        text = format_elapsed(seconds)
        if eta_seconds is not None and eta_seconds >= 0:
            text = f"{text}   ·   about {format_elapsed(eta_seconds)} left"
        self.elapsed.setText(text)

    def add_event(self, event: ProgressEvent) -> None:
        """Move the single bar and list any clip that just finished."""
        self.stage.setText(_STAGE.get(event.stage, event.stage))
        self.detail.setText(event.message)
        start, end = _SPAN.get(event.stage, (0.0, 1.0))
        overall = start + (end - start) * event.fraction
        self.overall = max(self.overall, max(0.0, min(1.0, overall)))
        self.bar.setValue(int(self.overall * 1000))
        self.log.appendPlainText(event.message)
        thumb = event.payload.get("thumb")
        if thumb:
            item = QListWidgetItem(str(event.payload.get("file", event.message)).rsplit("/", 1)[-1])
            pixmap = QPixmap(str(thumb))
            if not pixmap.isNull():
                item.setIcon(pixmap)
            self.clips.addItem(item)
            self.clip_hint.hide()
