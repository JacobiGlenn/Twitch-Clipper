"""Confirm a checked source. Find clips does not open this page; it stays as a closed check surface."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import StatusChip, make_button


def parse_clock(text: str) -> float | None:
    """Read seconds, M:SS, or H:MM:SS. Blank is None."""
    raw = text.strip()
    if not raw:
        return None
    if ":" not in raw:
        return float(raw)
    parts = [float(piece) for piece in raw.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    raise ValueError(raw)


def format_clock(seconds: float) -> str:
    """Format a duration for the confirm screen."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class ConfirmView(QWidget):
    """Check result for a source. Make clips stays off until the check succeeds."""

    confirmed = Signal()
    test_one = Signal()
    back = Signal()

    def __init__(self) -> None:
        super().__init__()
        tokens = load_tokens()
        self._duration = 0.0
        self._windows: list[list[float]] = []
        self._ready = False
        shell = QVBoxLayout(self)
        shell.setContentsMargins(tokens.space.xl, tokens.space.lg, tokens.space.xl, tokens.space.lg)
        shell.setSpacing(tokens.space.sm)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(tokens.space.sm)
        self.back_button = make_button("Back", "textButton")
        self.status_chip = StatusChip("Waiting")
        self.title = QLabel("Checking the link")
        self.title.setObjectName("stageTitle")
        self.title.setWordWrap(True)
        self.detail = QLabel("")
        self.detail.setObjectName("hint")
        self.detail.setWordWrap(True)
        self.next_action = QLabel("")
        self.next_action.setObjectName("hint")
        self.next_action.setWordWrap(True)
        self.thumb = QLabel()
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.hide()
        self.game = QComboBox()
        self.game.addItem("Valorant — kills, clutches, funny reactions", "valorant")
        self.game.addItem("Anything — loud talking and reactions", "general")
        self.game_hint = QLabel(
            "Valorant watches the kill feed and the red dots on the map, then keeps the gunfight and the reaction. No AI key is used."
        )
        self.game_hint.setObjectName("hint")
        self.game_hint.setWordWrap(True)
        self.count_label = QLabel("How many clips")
        row = QHBoxLayout()
        self.count = QSpinBox()
        self.count.setRange(1, 100)
        self.count.setValue(8)
        self.unlimited = make_button("As many as it finds", "textButton")
        self.unlimited.setCheckable(True)
        row.addWidget(self.count)
        row.addWidget(self.unlimited)
        self.part_hint = QLabel("Optional. Leave this empty to use the whole video.")
        self.part_hint.setObjectName("hint")
        self.part_hint.setWordWrap(True)
        times = QHBoxLayout()
        self.part_start = QLineEdit()
        self.part_start.setPlaceholderText("From  0:00")
        self.part_end = QLineEdit()
        self.part_end.setPlaceholderText("Until  5:00")
        self.add_part = make_button("Add this part", "textButton")
        times.addWidget(self.part_start)
        times.addWidget(self.part_end)
        times.addWidget(self.add_part)
        self.parts = QListWidget()
        self.parts.setMaximumHeight(tokens.hit.min_px * 2)
        self.clear_parts = make_button("Use the whole video", "textButton")
        self.test_button = make_button("Make one test clip", "secondary")
        self.test_button.setEnabled(False)
        self.make_button = make_button("Make clips", "primary")
        self.make_button.setEnabled(False)
        layout.addWidget(self.back_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.status_chip, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.title)
        layout.addWidget(self.detail)
        layout.addWidget(self.next_action)
        layout.addWidget(self.thumb)
        layout.addWidget(self.game)
        layout.addWidget(self.game_hint)
        layout.addWidget(self.count_label)
        layout.addLayout(row)
        layout.addWidget(self.part_hint)
        layout.addLayout(times)
        layout.addWidget(self.parts)
        layout.addWidget(self.clear_parts, alignment=Qt.AlignmentFlag.AlignLeft)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        shell.addWidget(scroll, 1)
        shell.addWidget(self.test_button)
        shell.addWidget(self.make_button)
        self.back_button.clicked.connect(self.back.emit)
        self.make_button.clicked.connect(self._emit_confirmed)
        self.test_button.clicked.connect(self._emit_test)
        self.unlimited.toggled.connect(self._toggle_unlimited)
        self.add_part.clicked.connect(self._add_part)
        self.clear_parts.clicked.connect(self._clear_parts)
        self.game.currentIndexChanged.connect(self._game_changed)
        self.show_idle()

    def _emit_confirmed(self) -> None:
        if self._ready:
            self.confirmed.emit()

    def _emit_test(self) -> None:
        if self._ready:
            self.test_one.emit()

    def show_idle(self) -> None:
        """No source has been checked. Nothing can start from here."""
        self._ready = False
        self.status_chip.set_tone("idle", "Waiting")
        self.title.setText("No source checked")
        self.detail.setObjectName("hint")
        self.detail.setText("This check is not on the Find clips path.")
        self.detail.style().unpolish(self.detail)
        self.detail.style().polish(self.detail)
        self.next_action.setText("Go back to Create, paste a Twitch link or drop a video, then press Find clips.")
        self.thumb.clear()
        self.thumb.hide()
        self._set_actions(False)
        self._duration = 0.0

    def show_loading(self, source: str) -> None:
        """Waiting on the link or file check."""
        self._ready = False
        self.status_chip.set_tone("running", "Checking")
        self.title.setText("Checking the link")
        self.detail.setObjectName("hint")
        self.detail.setText(source)
        self.detail.style().unpolish(self.detail)
        self.detail.style().polish(self.detail)
        self.next_action.setText("Wait for the check, or go back to Create.")
        self.thumb.clear()
        self.thumb.hide()
        self._set_actions(False)
        self._duration = 0.0

    def show_ready(self, info: dict) -> None:
        """The source has a title, a length, and both picture and sound."""
        self._ready = True
        self.status_chip.set_tone("done", "Ready")
        self.title.setText(str(info.get("title") or "Ready"))
        streamer = str(info.get("streamer") or "").strip()
        duration = float(info.get("duration") or 0)
        self._duration = duration
        lines = ["Picture and sound are both there."]
        if streamer:
            lines.insert(0, streamer)
        if duration:
            lines.append(f"Length {format_clock(duration)}")
        self.detail.setObjectName("hint")
        self.detail.setText("\n".join(lines))
        self.detail.style().unpolish(self.detail)
        self.detail.style().polish(self.detail)
        self.next_action.setText("Make clips starts the run. Back returns to Create.")
        thumb = info.get("thumb")
        if isinstance(thumb, (bytes, bytearray)) and thumb:
            pixmap = QPixmap()
            if pixmap.loadFromData(thumb) and not pixmap.isNull():
                edge = load_tokens().space.xxl * 4
                self.thumb.setPixmap(
                    pixmap.scaled(edge * 3, edge, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
                self.thumb.show()
            else:
                self.thumb.hide()
        else:
            self.thumb.clear()
            self.thumb.hide()
        self._set_actions(True)

    def show_error(self, message: str) -> None:
        """The link could not be used. Make clips stays off."""
        self._ready = False
        self.status_chip.set_tone("failed", "Failed")
        self.title.setText("That link did not open")
        self.detail.setObjectName("errorBanner")
        self.detail.setText(message)
        self.detail.style().unpolish(self.detail)
        self.detail.style().polish(self.detail)
        self.next_action.setText("Go back to Create and paste another Twitch link or drop a video.")
        self.thumb.clear()
        self.thumb.hide()
        self._set_actions(False)

    def _set_actions(self, ready: bool) -> None:
        self.make_button.setEnabled(ready)
        self.test_button.setEnabled(ready)

    def game_value(self) -> str:
        """valorant or general."""
        return str(self.game.currentData())

    def _game_changed(self) -> None:
        if self.game_value() == "valorant":
            self.game_hint.setText(
                "Valorant watches the kill feed and the red dots on the map, then keeps the gunfight and the reaction. No AI key is used."
            )
        else:
            self.game_hint.setText("Clips follow loud talking and reactions. The AI judge stays off unless you turn it on under Advanced.")

    def clip_limit(self) -> int | None:
        """None means keep every moment that clears the score."""
        if self.unlimited.isChecked():
            return None
        return int(self.count.value())

    def windows(self) -> list[list[float]]:
        """Parts of the video to search. Empty means the whole video."""
        return [list(item) for item in self._windows]

    def _toggle_unlimited(self, checked: bool) -> None:
        self.count.setEnabled(not checked)
        self.count_label.setText("As many as it finds" if checked else "How many clips")

    def _add_part(self) -> None:
        try:
            start = parse_clock(self.part_start.text())
            end = parse_clock(self.part_end.text())
        except ValueError:
            self.part_hint.setText("Use times like 1:30 or 0:10:00.")
            return
        if start is None or end is None or end <= start:
            self.part_hint.setText("The end has to be after the start.")
            return
        if self._duration and end > self._duration + 1:
            self.part_hint.setText(f"That end is past the video ({format_clock(self._duration)}).")
            return
        self._windows.append([start, end])
        self.parts.addItem(f"{format_clock(start)}  –  {format_clock(end)}")
        self.part_start.clear()
        self.part_end.clear()
        self.part_hint.setText("Only these parts will be searched.")

    def _clear_parts(self) -> None:
        self._windows.clear()
        self.parts.clear()
        self.part_hint.setText("Optional. Leave this empty to use the whole video.")
