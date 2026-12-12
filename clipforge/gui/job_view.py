"""Working tab: live jobs, honest progress, and a clear end with a next step."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from clipforge.core.config import AppConfig, ProgressUiStep
from clipforge.core.events import ProgressEvent
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import Card, EmptyState, ProgressTrack, StatusChip, fit_labeled_button, make_button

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

_ENDED = {"done", "failed", "cancelled"}


def format_elapsed(seconds: float) -> str:
    """Clock text for the processing screen."""
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


@dataclass
class _JobRecord:
    """One job shown on Working this session."""

    job_id: str
    title: str
    tone: str = "running"
    chip: str = "Working"
    stage: str = "Starting"
    detail: str = "This can take a few minutes on a long VOD."
    elapsed: str = "0:00"
    eta_label: str | None = None
    overall: float = 0.0
    step_status: dict[str, str] = field(default_factory=dict)
    log_lines: list[str] = field(default_factory=list)
    clip_names: list[str] = field(default_factory=list)
    clip_thumbs: list[str] = field(default_factory=list)
    phase: str = "running"
    log_path: str | None = None
    review_ready: bool = False


class JobRow(QFrame):
    """Compact session job. Click to inspect that job."""

    chosen = Signal(str)

    def __init__(self, job_id: str, title: str, chip: str, tone: str) -> None:
        super().__init__()
        self.job_id = job_id
        self.setObjectName("card")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        tokens = load_tokens()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(tokens.space.sm, tokens.space.xs, tokens.space.sm, tokens.space.xs)
        layout.setSpacing(tokens.space.sm)
        self.title = QLabel(title)
        self.title.setObjectName("clipTitle")
        self.title.setWordWrap(True)
        self.chip = StatusChip(chip)
        self.chip.set_tone(tone, chip)
        layout.addWidget(self.title, 1)
        layout.addWidget(self.chip, alignment=Qt.AlignmentFlag.AlignRight)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.chosen.emit(self.job_id)
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            self.chosen.emit(self.job_id)
            return
        super().keyPressEvent(event)


class JobView(QWidget):
    """Progress, elapsed time, finished clips, and the actions for this run."""

    back = Signal()
    open_folder = Signal()
    open_review = Signal()
    open_library = Signal()
    retry = Signal()
    open_log = Signal()
    go_create = Signal()

    def __init__(self, config: AppConfig | None = None) -> None:
        super().__init__()
        self._config = config
        self._steps = list(config.progress.ui_steps) if config is not None else list(_DEFAULT_STEPS)
        self._weights = config.progress.stage_weights.model_dump() if config is not None else {
            "ingest": 0.22,
            "signals": 0.28,
            "select": 0.10,
            "edit": 0.08,
            "render": 0.28,
            "output": 0.04,
        }
        tokens = load_tokens()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.xl, tokens.space.lg, tokens.space.xl, tokens.space.lg)
        layout.setSpacing(tokens.space.sm)
        self.back_button = make_button("Back", "textButton")
        self.back_button.setAccessibleName("Back to Create")
        self.jobs_host = QWidget()
        self.jobs_layout = QVBoxLayout(self.jobs_host)
        self.jobs_layout.setContentsMargins(0, 0, 0, 0)
        self.jobs_layout.setSpacing(tokens.space.xs)
        self.jobs_heading = QLabel("This session")
        self.jobs_heading.setObjectName("hint")
        self.jobs_heading.hide()
        self.jobs_scroll = QScrollArea()
        self.jobs_scroll.setWidgetResizable(True)
        self.jobs_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.jobs_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.jobs_scroll.setWidget(self.jobs_host)
        self.jobs_scroll.setMaximumHeight(tokens.space.xxl * 3)
        self.jobs_scroll.hide()
        self.empty = EmptyState(
            "No jobs yet",
            "Start a clip from Create. Working shows progress here and stays until you choose the next step.",
            parent=self,
        )
        self.empty.action.clicked.connect(self.go_create.emit)
        self.empty.show_state(
            "No jobs yet",
            "Start a clip from Create. Working shows progress here and stays until you choose the next step.",
            "Go to Create",
        )
        self.panel = Card()
        panel = QVBoxLayout(self.panel)
        panel.setContentsMargins(tokens.space.lg, tokens.space.md, tokens.space.lg, tokens.space.md)
        panel.setSpacing(tokens.space.sm)
        head = QHBoxLayout()
        head.setSpacing(tokens.space.sm)
        self.status_chip = StatusChip("Idle")
        self.stage = QLabel("Starting")
        self.stage.setObjectName("stageTitle")
        self.stage.setWordWrap(True)
        head.addWidget(self.stage, 1)
        head.addWidget(self.status_chip, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.detail = QLabel("This can take a few minutes on a long VOD.")
        self.detail.setObjectName("hint")
        self.detail.setWordWrap(True)
        clock = QHBoxLayout()
        clock.setSpacing(tokens.space.md)
        self.elapsed = QLabel("0:00")
        self.elapsed.setObjectName("hint")
        self.eta = QLabel("")
        self.eta.setObjectName("hint")
        self.eta.hide()
        self.eta.setVisible(False)
        clock.addWidget(self.elapsed)
        clock.addWidget(self.eta)
        clock.addStretch(1)
        self.bar = ProgressTrack()
        self.checklist = QLabel("")
        self.checklist.setObjectName("stageChecklist")
        self.checklist.setWordWrap(True)
        self.clip_hint = QLabel("Clips show up here as they finish.")
        self.clip_hint.setObjectName("hint")
        self.clips = QListWidget()
        self.clips.setViewMode(QListWidget.ViewMode.IconMode)
        self.clips.setIconSize(QSize(tokens.space.xxl * 2 + tokens.space.sm, tokens.space.xxl * 3 + tokens.space.md))
        self.overall = 0.0
        self._eta_label: str | None = None
        self._step_status = {step.key: "pending" for step in self._steps}
        self.clips.setMovement(QListWidget.Movement.Static)
        self.clips.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.clips.setSpacing(tokens.space.xs)
        self.clips.setMinimumHeight(tokens.space.xxl + tokens.space.lg)
        self.clips.setMaximumHeight(tokens.space.xxl * 2 + tokens.space.lg)
        self.log_heading = QLabel("Log")
        self.log_heading.setObjectName("hint")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(tokens.space.xxl * 2)
        self.log_hint = QLabel("")
        self.log_hint.setObjectName("hint")
        self.log_hint.setWordWrap(True)
        self.log_hint.hide()
        panel.addLayout(head)
        panel.addWidget(self.detail)
        panel.addLayout(clock)
        self.cancel_button = make_button("Cancel", "secondary")
        self.review_button = make_button("Look at the clips", "secondary")
        self.folder_button = make_button("Show the folder", "secondary")
        self.library_button = make_button("Open in Library", "primary")
        self.retry_button = make_button("Retry", "primary")
        self.log_button = make_button("Open the log", "secondary")
        self.create_button = make_button("Go to Create", "secondary")
        self.actions = QWidget()
        actions = QHBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(tokens.space.sm)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.retry_button)
        actions.addWidget(self.library_button)
        actions.addWidget(self.review_button)
        actions.addWidget(self.folder_button)
        actions.addWidget(self.log_button)
        actions.addWidget(self.create_button)
        actions.addStretch(1)
        panel.addWidget(self.bar)
        panel.addWidget(self.actions)
        panel.addWidget(self.checklist)
        panel.addWidget(self.clip_hint)
        panel.addWidget(self.clips)
        panel.addWidget(self.log_hint)
        panel.addWidget(self.log_heading)
        panel.addWidget(self.log)
        layout.addWidget(self.back_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.empty)
        layout.addWidget(self.jobs_heading)
        layout.addWidget(self.jobs_scroll)
        layout.addWidget(self.panel)
        layout.addStretch(1)
        self._rows: list[JobRow] = []
        self._jobs: list[_JobRecord] = []
        self._selected_id: str | None = None
        self._job_seq = 0
        self._phase = "idle"
        self.back_button.clicked.connect(self.back.emit)
        self.review_button.clicked.connect(self.open_review.emit)
        self.folder_button.clicked.connect(self.open_folder.emit)
        self.library_button.clicked.connect(self.open_library.emit)
        self.retry_button.clicked.connect(self.retry.emit)
        self.log_button.clicked.connect(self.open_log.emit)
        self.create_button.clicked.connect(self.go_create.emit)
        self.panel.hide()
        self.back_button.hide()
        self._set_actions("idle")
        self.status_chip.set_tone("idle", "Idle")
        self._paint_checklist()
        self._fit_actions()

    def show_idle(self) -> None:
        """Clear the session and show the empty Working state."""
        self._jobs.clear()
        self._selected_id = None
        self._phase = "idle"
        self._paint_rows()
        self.empty.show()
        self.panel.hide()
        self.back_button.hide()
        self.jobs_scroll.hide()
        self.jobs_heading.hide()
        self.status_chip.set_tone("idle", "Idle")
        self.stage.setText("No jobs yet")
        self.detail.setText("Start a clip from Create.")
        self._set_actions("idle")

    def reset(self, title: str = "Finding clips", job_id: str | None = None) -> None:
        """Archive a finished job if needed, then start a new running job."""
        current = self._current()
        if current is not None and current.phase in _ENDED:
            self._snapshot(current)
        elif current is not None and current.phase in {"running", "cancelling"}:
            current.phase = "cancelled"
            current.tone = "cancelled"
            current.chip = "Cancelled"
            current.stage = "Cancelled"
            self._snapshot(current)
        self._job_seq += 1
        ident = job_id or f"job-{self._job_seq}"
        record = _JobRecord(
            job_id=ident,
            title=title,
            step_status={step.key: "pending" for step in self._steps},
        )
        if self._steps:
            record.step_status[self._steps[0].key] = "current"
        self._jobs.append(record)
        self._selected_id = ident
        self._load(record)

    def jobs(self) -> list[_JobRecord]:
        """Session jobs, oldest first."""
        return list(self._jobs)

    def job_rows(self) -> list[JobRow]:
        """Visible session rows."""
        return list(self._rows)

    def select_job(self, job_id: str) -> None:
        """Show one session job in the panel."""
        current = self._current()
        if current is not None:
            self._snapshot(current)
        for record in self._jobs:
            if record.job_id == job_id:
                self._selected_id = job_id
                self._load(record)
                return

    def set_elapsed(self, seconds: float, eta_seconds: float | None = None, eta_label: str | None = None) -> None:
        """Update the clock. Time left stays hidden until the run has enough signal."""
        if self._phase not in {"running", "cancelling"}:
            self.elapsed.setText(format_elapsed(seconds))
            self.eta.hide()
            return
        text = format_elapsed(seconds)
        label = eta_label if eta_label is not None else self._eta_label
        if label and self._phase == "running":
            self.elapsed.setText(f"{text}   ·   {label} left")
            self.eta.setText(f"{label} left")
            self.eta.hide()
        else:
            self.elapsed.setText(text)
            self.eta.hide()
        record = self._current()
        if record is not None:
            record.elapsed = text
            record.eta_label = label if self._phase == "running" else None

    def add_event(self, event: ProgressEvent) -> None:
        """Move the bar from weighted overall progress and list any clip that just finished."""
        record = self._record_for(event.job_id)
        if record is not None and record.job_id != self._selected_id:
            self._apply_event(record, event)
            self._paint_rows()
            return
        if record is None:
            if self._phase == "idle" or not self._jobs:
                self.reset(title=event.message or "Finding clips", job_id=event.job_id)
            record = self._current()
        if record is None:
            return
        self._apply_event(record, event)
        if record.job_id == self._selected_id:
            self._load(record, keep_live=True)

    def mark_cancelling(self) -> None:
        """Stay on Working while the run is asked to stop."""
        record = self._current()
        if record is None or record.phase in _ENDED:
            return
        record.phase = "cancelling"
        record.tone = "running"
        record.chip = "Stopping"
        record.stage = "Stopping"
        record.detail = "Stopping this run. Clips already saved stay in ClipForge Videos."
        record.eta_label = None
        self._load(record)

    def mark_done(self, clip_count: int | None = None) -> None:
        """Fill the bar and check every step after a successful run."""
        record = self._current()
        if record is None:
            self.reset()
            record = self._current()
        if record is None:
            return
        record.phase = "done"
        record.tone = "done"
        record.chip = "Done"
        record.stage = "Done"
        record.overall = 1.0
        record.eta_label = None
        record.step_status = {step.key: "done" for step in self._steps}
        if clip_count is None:
            count = len(record.clip_names)
            record.review_ready = True
        else:
            count = max(0, clip_count)
            record.review_ready = count > 0
        if count == 0:
            record.detail = "Done. No clips cleared the score this time. Try another video, or raise how many clips under Advanced on Create."
        elif count == 1:
            record.detail = "1 clip is in ClipForge Videos."
        else:
            record.detail = f"{count} clips are in ClipForge Videos."
        self._load(record)

    def mark_failed(self, message: str, log_path: str | None = None) -> None:
        """Show a failed end state. The run does not continue from here."""
        record = self._current()
        if record is None:
            self.reset()
            record = self._current()
        if record is None:
            return
        record.phase = "failed"
        record.tone = "failed"
        record.chip = "Failed"
        record.stage = "Failed"
        record.detail = message
        record.eta_label = None
        record.log_path = log_path
        if message:
            record.log_lines.append(message)
        self._load(record)

    def mark_cancelled(self) -> None:
        """Show a cancelled end state."""
        record = self._current()
        if record is None:
            self.reset()
            record = self._current()
        if record is None:
            return
        record.phase = "cancelled"
        record.tone = "cancelled"
        record.chip = "Cancelled"
        record.stage = "Cancelled"
        record.detail = "Nothing else will be made. Clips already saved stay in ClipForge Videos."
        record.eta_label = None
        self._load(record)

    def _current(self) -> _JobRecord | None:
        if self._selected_id is None:
            return None
        for record in self._jobs:
            if record.job_id == self._selected_id:
                return record
        return None

    def _record_for(self, job_id: str) -> _JobRecord | None:
        for record in self._jobs:
            if record.job_id == job_id:
                return record
        current = self._current()
        if current is not None and current.phase in {"running", "cancelling"} and len(self._jobs) == 1:
            return current
        return None

    def _apply_event(self, record: _JobRecord, event: ProgressEvent) -> None:
        if record.phase in _ENDED:
            return
        if record.phase == "cancelling":
            record.log_lines.append(event.message)
            return
        step_key = str(event.payload.get("ui_step") or "")
        title = _STAGE.get(event.stage, event.stage)
        for step in self._steps:
            if step.key == step_key or event.stage in step.stages:
                title = step.label
                break
        record.stage = title
        record.detail = event.message
        record.tone = "running"
        record.chip = "Working"
        overall = event.overall
        if overall is None:
            overall = self._fallback_overall(event.stage, event.fraction)
        record.overall = max(record.overall, max(0.0, min(1.0, float(overall))))
        record.eta_label = event.eta_label
        status = event.payload.get("ui_status")
        if isinstance(status, dict):
            record.step_status = {str(key): str(value) for key, value in status.items()}
        else:
            record.step_status = self._status_for_stage(event.stage)
        record.log_lines.append(event.message)
        thumb = event.payload.get("thumb")
        if thumb:
            name = str(event.payload.get("file", event.message)).rsplit("/", 1)[-1]
            record.clip_names.append(name)
            record.clip_thumbs.append(str(thumb))
        if event.message and record.title == "Finding clips":
            record.title = event.message

    def _load(self, record: _JobRecord, keep_live: bool = False) -> None:
        self._phase = record.phase
        self.empty.hide()
        self.panel.show()
        self.back_button.show()
        self.status_chip.set_tone(record.tone, record.chip)
        self.stage.setText(record.stage)
        self.detail.setText(record.detail)
        self.elapsed.setText(record.elapsed)
        self.overall = record.overall
        self.bar.setValue(int(record.overall * 1000))
        self._eta_label = record.eta_label
        self._step_status = dict(record.step_status)
        self._paint_checklist()
        if record.eta_label and record.phase == "running":
            self.elapsed.setText(f"{record.elapsed}   ·   {record.eta_label} left")
            self.eta.setText(f"{record.eta_label} left")
            self.eta.hide()
        else:
            self.eta.hide()
        if not keep_live:
            self.log.setPlainText("\n".join(record.log_lines))
            self.clips.clear()
            for name, thumb in zip(record.clip_names, record.clip_thumbs, strict=False):
                item = QListWidgetItem(name)
                pixmap = QPixmap(thumb)
                if not pixmap.isNull():
                    item.setIcon(pixmap)
                self.clips.addItem(item)
        else:
            if record.log_lines:
                last = record.log_lines[-1]
                if self.log.toPlainText().splitlines()[-1:] != [last]:
                    self.log.appendPlainText(last)
            while self.clips.count() < len(record.clip_names):
                index = self.clips.count()
                item = QListWidgetItem(record.clip_names[index])
                pixmap = QPixmap(record.clip_thumbs[index])
                if not pixmap.isNull():
                    item.setIcon(pixmap)
                self.clips.addItem(item)
        self._paint_clip_hint(record)
        self._paint_log_hint(record)
        review_count = max(len(record.clip_names), 1 if record.review_ready else 0)
        self._set_actions(record.phase, clip_count=review_count)
        self._paint_rows()

    def _snapshot(self, record: _JobRecord) -> None:
        record.elapsed = self.elapsed.text()
        record.overall = self.overall
        record.step_status = dict(self._step_status)
        record.eta_label = self._eta_label

    def _paint_rows(self) -> None:
        for row in self._rows:
            self.jobs_layout.removeWidget(row)
            row.deleteLater()
        self._rows.clear()
        show_list = len(self._jobs) > 1
        self.jobs_scroll.setVisible(show_list)
        self.jobs_heading.setVisible(show_list)
        if not show_list:
            return
        for record in self._jobs:
            row = JobRow(record.job_id, record.title, record.chip, record.tone)
            row.chosen.connect(self.select_job)
            self.jobs_layout.addWidget(row)
            self._rows.append(row)

    def _paint_clip_hint(self, record: _JobRecord) -> None:
        if record.clip_names:
            self.clip_hint.hide()
            return
        self.clip_hint.show()
        if record.phase == "done":
            self.clip_hint.setText("No clips from this run.")
        elif record.phase in {"failed", "cancelled"}:
            self.clip_hint.setText("No new clips from this run.")
        elif record.phase == "cancelling":
            self.clip_hint.setText("Stopping. New clips will not appear.")
        else:
            self.clip_hint.setText("Clips show up here as they finish.")

    def _paint_log_hint(self, record: _JobRecord) -> None:
        if record.phase != "failed":
            self.log_hint.hide()
            self.log_hint.clear()
            return
        if record.log_path:
            self.log_hint.setText(f"The log is {record.log_path}. Open it if you need the details.")
        else:
            self.log_hint.setText("The log has the details for this failure.")
        self.log_hint.show()

    def _set_end_actions(self, ready: bool) -> None:
        """Look at the clips and Show the folder only work after a successful end."""
        self.review_button.setEnabled(ready)
        self.folder_button.setEnabled(ready)

    def _set_actions(self, phase: str, clip_count: int = 0) -> None:
        running = phase == "running"
        cancelling = phase == "cancelling"
        done = phase == "done"
        failed = phase == "failed"
        cancelled = phase == "cancelled"
        idle = phase == "idle"
        self.cancel_button.setVisible(running or cancelling)
        self.cancel_button.setEnabled(running)
        self.retry_button.setVisible(failed or cancelled)
        self.library_button.setVisible(done)
        self.review_button.setVisible(done)
        self.folder_button.setVisible(done)
        self.log_button.setVisible(failed)
        self.create_button.setVisible(failed or cancelled or done)
        self.review_button.setEnabled(done and clip_count > 0)
        self.folder_button.setEnabled(done)
        self.library_button.setEnabled(done)
        if idle:
            self.create_button.hide()
        self._fit_actions()

    def _fit_actions(self) -> None:
        for button in (
            self.cancel_button,
            self.review_button,
            self.folder_button,
            self.library_button,
            self.retry_button,
            self.log_button,
            self.create_button,
            self.back_button,
        ):
            fit_labeled_button(button)

    def _fallback_overall(self, stage: str, fraction: float) -> float:
        total = sum(self._weights.values()) or 1.0
        done = 0.0
        for name, weight in self._weights.items():
            if name == stage:
                done += weight * max(0.0, min(1.0, fraction))
                break
            done += weight
        return done / total

    def _status_for_stage(self, stage: str) -> dict[str, str]:
        status = {step.key: "pending" for step in self._steps}
        seen_current = False
        for step in self._steps:
            if stage in step.stages:
                status[step.key] = "current"
                seen_current = True
            elif not seen_current:
                status[step.key] = "done"
            else:
                status[step.key] = "pending"
        return status

    def _mark_step(self, stage: str) -> None:
        self._step_status = self._status_for_stage(stage)

    def _paint_checklist(self) -> None:
        marks = {"done": "✓", "current": "●", "pending": "○"}
        lines = []
        for step in self._steps:
            state = self._step_status.get(step.key, "pending")
            mark = marks.get(state, "○")
            suffix = "  ← now" if state == "current" else ""
            lines.append(f"{mark}  {step.label}{suffix}")
        self.checklist.setText("\n".join(lines))
