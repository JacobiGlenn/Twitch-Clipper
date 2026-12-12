"""Live stage list fed by Pipeline progress events."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from clipforge.core.events import ProgressEvent


class JobView(QWidget):
    """Shows the current stage, a cancel button, and the event log."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.stage = QLabel("Idle")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.cancel_button = QPushButton("Cancel")
        layout.addWidget(self.stage)
        layout.addWidget(self.log)
        layout.addWidget(self.cancel_button)

    def add_event(self, event: ProgressEvent) -> None:
        """Append one progress line."""
        self.stage.setText(f"{event.stage}: {event.message}")
        self.log.appendPlainText(f"{event.stage}: {event.message}")
