"""Confirm the link, how many clips, and which parts of the video to use."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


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
    """Shown after a link is checked and before any clip is made."""

    confirmed = Signal()
    test_one = Signal()
    back = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._duration = 0.0
        self._windows: list[list[float]] = []
        shell = QVBoxLayout(self)
        shell.setContentsMargins(32, 24, 32, 20)
        shell.setSpacing(12)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.back_button = QPushButton("Back")
        self.back_button.setObjectName("textButton")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title = QLabel("Checking the link")
        self.title.setObjectName("hero")
        self.title.setWordWrap(True)
        self.detail = QLabel("")
        self.detail.setObjectName("hint")
        self.detail.setWordWrap(True)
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
        self.unlimited = QPushButton("As many as it finds")
        self.unlimited.setObjectName("textButton")
        self.unlimited.setCheckable(True)
        self.unlimited.setCursor(Qt.CursorShape.PointingHandCursor)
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
        self.add_part = QPushButton("Add this part")
        self.add_part.setObjectName("textButton")
        self.add_part.setCursor(Qt.CursorShape.PointingHandCursor)
        times.addWidget(self.part_start)
        times.addWidget(self.part_end)
        times.addWidget(self.add_part)
        self.parts = QListWidget()
        self.parts.setMaximumHeight(96)
        self.clear_parts = QPushButton("Use the whole video")
        self.clear_parts.setObjectName("textButton")
        self.clear_parts.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_button = QPushButton("Make one test clip")
        self.test_button.setObjectName("secondary")
        self.test_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_button.setEnabled(False)
        self.make_button = QPushButton("Make clips")
        self.make_button.setObjectName("primary")
        self.make_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.make_button.setEnabled(False)
        layout.addWidget(self.back_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.title)
        layout.addWidget(self.detail)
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
        self.make_button.clicked.connect(self.confirmed.emit)
        self.test_button.clicked.connect(self.test_one.emit)
        self.unlimited.toggled.connect(self._toggle_unlimited)
        self.add_part.clicked.connect(self._add_part)
        self.clear_parts.clicked.connect(self._clear_parts)
        self.game.currentIndexChanged.connect(self._game_changed)

    def show_loading(self, source: str) -> None:
        """Waiting on the link or file check."""
        self.title.setText("Checking the link")
        self.detail.setText(source)
        self.thumb.clear()
        self.thumb.hide()
        self.make_button.setEnabled(False)
        self.test_button.setEnabled(False)
        self._duration = 0.0

    def show_ready(self, info: dict) -> None:
        """The source has a title, a length, and both picture and sound."""
        self.title.setText(str(info.get("title") or "Ready"))
        streamer = str(info.get("streamer") or "").strip()
        duration = float(info.get("duration") or 0)
        self._duration = duration
        lines = ["Picture and sound are both there."]
        if streamer:
            lines.insert(0, streamer)
        if duration:
            lines.append(f"Length {format_clock(duration)}")
        self.detail.setText("\n".join(lines))
        thumb = info.get("thumb")
        if isinstance(thumb, (bytes, bytearray)) and thumb:
            pixmap = QPixmap()
            if pixmap.loadFromData(thumb) and not pixmap.isNull():
                self.thumb.setPixmap(pixmap.scaled(480, 160, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                self.thumb.show()
            else:
                self.thumb.hide()
        else:
            self.thumb.clear()
            self.thumb.hide()
        self.make_button.setEnabled(True)
        self.test_button.setEnabled(True)

    def show_error(self, message: str) -> None:
        """The link could not be used. Make clips stays off."""
        self.title.setText("That link did not open")
        self.detail.setText(message)
        self.thumb.clear()
        self.thumb.hide()
        self.make_button.setEnabled(False)
        self.test_button.setEnabled(False)

    def game_value(self) -> str:
        """valorant or general."""
        return str(self.game.currentData())

    def _game_changed(self) -> None:
        if self.game_value() == "valorant":
            self.game_hint.setText(
                "Valorant watches the kill feed and the red dots on the map, then keeps the gunfight and the reaction. No AI key is used."
            )
        else:
            self.game_hint.setText("Clips follow loud talking and reactions. The AI judge stays off unless you turn it on under More options.")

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
