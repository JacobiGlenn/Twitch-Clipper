"""Preview player. The safe-zone line sits on the picture, not in the layout beside it."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
except Exception:  # pragma: no cover - optional backend
    QMediaPlayer = None  # type: ignore[misc, assignment]
    QVideoWidget = None  # type: ignore[misc, assignment]
    QAudioOutput = None  # type: ignore[misc, assignment]


class SafeZoneOverlay(QWidget):
    """Draws the platform safe rectangle on top of the video."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.margins = (220, 480, 60, 60)
        self.visible_zone = True
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_margins(self, top: int, bottom: int, left: int, right: int) -> None:
        """Update insets in canvas pixels and repaint."""
        self.margins = (top, bottom, left, right)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self.visible_zone:
            return
        painter = QPainter(self)
        pen = QPen(QColor(255, 92, 42, 220))
        pen.setWidth(2)
        painter.setPen(pen)
        top, bottom, left, right = self.margins
        width = max(1, self.width())
        height = max(1, self.height())
        scale_x = width / 1080
        scale_y = height / 1920
        rect = QRectF(
            left * scale_x,
            top * scale_y,
            max(1, width - (left + right) * scale_x),
            max(1, height - (top + bottom) * scale_y),
        )
        painter.drawRect(rect)


class _Frame(QWidget):
    """Holds the video and the overlay in the same rectangle."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(180, 320)
        self.video = QVideoWidget(self) if QVideoWidget is not None else QWidget(self)
        self.overlay = SafeZoneOverlay(self)

    def resizeEvent(self, event) -> None:  # noqa: N802
        rect = self.rect()
        self.video.setGeometry(rect)
        self.overlay.setGeometry(rect)
        self.overlay.raise_()
        super().resizeEvent(event)


class TrimBar(QWidget):
    """Two sliders that report a start and end fraction of the preview."""

    trimmed = Signal(float, float)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.start = QSlider(Qt.Orientation.Horizontal)
        self.end = QSlider(Qt.Orientation.Horizontal)
        self.start.setRange(0, 1000)
        self.end.setRange(0, 1000)
        self.end.setValue(1000)
        layout.addWidget(self.start)
        layout.addWidget(self.end)
        self.start.valueChanged.connect(self._emit)
        self.end.valueChanged.connect(self._emit)

    def _emit(self) -> None:
        start = self.start.value() / 1000
        end = max(start, self.end.value() / 1000)
        self.trimmed.emit(start, end)


class PreviewPlayer(QWidget):
    """Video preview, play, safe-zone toggle, and trim sliders."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.frame = _Frame()
        self.overlay = self.frame.overlay
        self.play = QPushButton("Play")
        self.play.setObjectName("textButton")
        self.play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle = QCheckBox("Show safe zone")
        self.toggle.setChecked(True)
        row = QHBoxLayout()
        row.addWidget(self.play)
        row.addWidget(self.toggle)
        row.addStretch(1)
        self.trim = TrimBar()
        layout.addWidget(self.frame, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addLayout(row)
        layout.addWidget(self.trim)
        self.toggle.toggled.connect(self._toggle)
        self.play.clicked.connect(self._play)
        if QVideoWidget is not None and QMediaPlayer is not None:
            self.player = QMediaPlayer()
            self.audio = QAudioOutput()
            self.player.setAudioOutput(self.audio)
            self.player.setVideoOutput(self.frame.video)
        else:
            self.player = None

    def _toggle(self, checked: bool) -> None:
        self.overlay.visible_zone = checked
        self.overlay.update()

    def _play(self) -> None:
        if self.player is not None:
            self.player.play()

    def load(self, path: str) -> None:
        """Open a local file in the player when Qt Multimedia is available."""
        if self.player is None:
            return
        from PySide6.QtCore import QUrl

        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()
