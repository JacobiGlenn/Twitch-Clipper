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

from clipforge.core.config import AppConfig, ProgressUiStep
from clipforge.core.events import ProgressEvent
from clipforge.gui.widgets import StatusChip

_STAGE = {
    "ingest": "Getting the video",
    "signals": "Finding the moments",
    "select": "Choosing clips",
    "edit": "Cutting",
    "render": "Rendering the vertical clips",
    "output": "Saved",
}

_DEFAULT_STEPS = [
    ProgressUiStep(key="ingest", label="Get the video", stages=["ingest"]),
    ProgressUiStep(key="analyze", label="Analyze", stages=["signals"]),
    ProgressUiStep(key="pick", label="Pick moments", stages=["select"]),
    ProgressUiStep(key="render", label="Render", stages=["edit", "render", "output"]),
]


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

    def __init__(self, config: AppConfig | None = None) -> None:
        super().__init__()
        self._steps = list(config.progress.ui_steps) if config is not None else list(_DEFAULT_STEPS)
        self._weights = config.progress.stage_weights.model_dump() if config is not None else {
            "ingest": 0.22,
            "signals": 0.28,
            "select": 0.10,
            "edit": 0.08,
            "render": 0.28,
            "output": 0.04,
        }
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(12)
        self.back_button = QPushButton("Back")
        self.back_button.setObjectName("textButton")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_chip = StatusChip("Idle")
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
        self.checklist = QLabel("")
        self.checklist.setObjectName("stageChecklist")
        self.checklist.setWordWrap(True)
        self.clips = QListWidget()
        self.clips.setViewMode(QListWidget.ViewMode.IconMode)
        self.clips.setIconSize(QSize(108, 160))
        self.overall = 0.0
        self._eta_label: str | None = None
        self._step_status = {step.key: "pending" for step in self._steps}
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
        layout.addWidget(self.status_chip, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.stage)
        layout.addWidget(self.detail)
        layout.addWidget(self.elapsed)
        layout.addWidget(self.bar)
        layout.addWidget(self.checklist)
        layout.addWidget(self.clip_hint)
        layout.addWidget(self.clips)
        layout.addWidget(self.log)
        layout.addLayout(actions)
        layout.addStretch(1)
        self.back_button.clicked.connect(self.back.emit)
        self.review_button.clicked.connect(self.open_review.emit)
        self.folder_button.clicked.connect(self.open_folder.emit)
        self._set_end_actions(False)
        self.status_chip.set_tone("idle", "Idle")
        self._paint_checklist()

    def reset(self) -> None:
        """Clear the screen for a new run."""
        self.stage.setText("Starting")
        self.detail.setText("This can take a few minutes on a long VOD.")
        self.elapsed.setText("0:00")
        self.bar.setValue(0)
        self.overall = 0.0
        self._eta_label = None
        self._step_status = {step.key: "pending" for step in self._steps}
        if self._steps:
            self._step_status[self._steps[0].key] = "current"
        self.clips.clear()
        self.clip_hint.show()
        self.log.clear()
        self.cancel_button.setEnabled(True)
        self._set_end_actions(False)
        self.status_chip.set_tone("running", "Working")
        self._paint_checklist()

    def set_elapsed(self, seconds: float, eta_seconds: float | None = None, eta_label: str | None = None) -> None:
        """Update the clock. The ETA stays hidden until the run has enough signal."""
        text = format_elapsed(seconds)
        label = eta_label if eta_label is not None else self._eta_label
        if label:
            text = f"{text}   ·   {label} left"
        self.elapsed.setText(text)

    def add_event(self, event: ProgressEvent) -> None:
        """Move the bar from weighted overall progress and list any clip that just finished."""
        step_key = str(event.payload.get("ui_step") or "")
        title = _STAGE.get(event.stage, event.stage)
        for step in self._steps:
            if step.key == step_key or event.stage in step.stages:
                title = step.label
                break
        self.stage.setText(title)
        self.detail.setText(event.message)
        self.status_chip.set_tone("running", "Working")
        overall = event.overall
        if overall is None:
            overall = self._fallback_overall(event.stage, event.fraction)
        self.overall = max(self.overall, max(0.0, min(1.0, float(overall))))
        self.bar.setValue(int(self.overall * 1000))
        self._eta_label = event.eta_label
        status = event.payload.get("ui_status")
        if isinstance(status, dict):
            self._step_status = {str(key): str(value) for key, value in status.items()}
        else:
            self._mark_step(event.stage)
        self._paint_checklist()
        self.log.appendPlainText(event.message)
        thumb = event.payload.get("thumb")
        if thumb:
            item = QListWidgetItem(str(event.payload.get("file", event.message)).rsplit("/", 1)[-1])
            pixmap = QPixmap(str(thumb))
            if not pixmap.isNull():
                item.setIcon(pixmap)
            self.clips.addItem(item)
            self.clip_hint.hide()

    def mark_done(self) -> None:
        """Fill the bar and check every step after a successful run."""
        self.overall = 1.0
        self.bar.setValue(1000)
        self._eta_label = None
        self._step_status = {step.key: "done" for step in self._steps}
        self.status_chip.set_tone("done", "Done")
        self.stage.setText("Done")
        self._set_end_actions(True)
        self.cancel_button.setEnabled(False)
        self._paint_checklist()

    def mark_failed(self, message: str) -> None:
        """Show a failed end state. The run does not continue from here."""
        self.status_chip.set_tone("failed", "Failed")
        self.stage.setText("Failed")
        self.detail.setText(message)
        self.cancel_button.setEnabled(False)
        self._set_end_actions(False)
        self._paint_checklist()

    def mark_cancelled(self) -> None:
        """Show a cancelled end state."""
        self.status_chip.set_tone("failed", "Cancelled")
        self.stage.setText("Cancelled")
        self.detail.setText("Nothing else will be made.")
        self.cancel_button.setEnabled(False)
        self._set_end_actions(False)
        self._paint_checklist()

    def _set_end_actions(self, ready: bool) -> None:
        """Look at the clips and Show the folder only work after a successful end."""
        self.review_button.setEnabled(ready)
        self.folder_button.setEnabled(ready)

    def _fallback_overall(self, stage: str, fraction: float) -> float:
        total = sum(self._weights.values()) or 1.0
        done = 0.0
        for name, weight in self._weights.items():
            if name == stage:
                done += weight * max(0.0, min(1.0, fraction))
                break
            done += weight
        return done / total

    def _mark_step(self, stage: str) -> None:
        seen_current = False
        for step in self._steps:
            if stage in step.stages:
                self._step_status[step.key] = "current"
                seen_current = True
            elif not seen_current:
                self._step_status[step.key] = "done"
            else:
                self._step_status[step.key] = "pending"

    def _paint_checklist(self) -> None:
        marks = {"done": "✓", "current": "●", "pending": "○"}
        lines = []
        for step in self._steps:
            state = self._step_status.get(step.key, "pending")
            mark = marks.get(state, "○")
            suffix = "  ← now" if state == "current" else ""
            lines.append(f"{mark}  {step.label}{suffix}")
        self.checklist.setText("\n".join(lines))
