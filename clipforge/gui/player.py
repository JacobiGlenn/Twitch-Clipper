"""Preview player with a safe-zone overlay and simple trim handles."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QSlider, QVBoxLayout, QWidget

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
except Exception:  # pragma: no cover - optional backend
    QMediaPlayer = None  # type: ignore[misc, assignment]
    QVideoWidget = None  # type: ignore[misc, assignment]
    QAudioOutput = None  # type: ignore[misc, assignment]


class SafeZoneOverlay(QWidget):
    """Draws the platform safe rectangle on top of the video."""

    def __init__(self) -> None:
        super().__init__()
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
        pen = QPen(QColor(255, 220, 0, 200))
        pen.setWidth(2)
        painter.setPen(pen)
        top, bottom, left, right = self.margins
        width = max(1, self.width())
        height = max(1, self.height())
        scale_x = width / 1080
        scale_y = height / 1920
        rect = QRectF(left * scale_x, top * scale_y, width - (left + right) * scale_x, height - (top + bottom) * scale_y)
        painter.drawRect(rect)


class TrimBar(QWidget):
    """Two sliders that report a start and end fraction."""

    trimmed = Signal(float, float)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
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
    """Video preview plus the safe-zone toggle and trim bar."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.overlay = SafeZoneOverlay()
        self.toggle = QCheckBox("Show safe zone")
        self.toggle.setChecked(True)
        self.toggle.toggled.connect(self._toggle)
        self.trim = TrimBar()
        if QVideoWidget is not None:
            self.video = QVideoWidget()
            self.player = QMediaPlayer()
            self.audio = QAudioOutput()
            self.player.setAudioOutput(self.audio)
            self.player.setVideoOutput(self.video)
            layout.addWidget(self.video)
        else:
            self.video = None
            self.player = None
        layout.addWidget(self.overlay)
        layout.addWidget(self.toggle)
        layout.addWidget(self.trim)

    def _toggle(self, checked: bool) -> None:
        self.overlay.visible_zone = checked
        self.overlay.update()

    def load(self, path: str) -> None:
        """Open a local file in the player when Qt Multimedia is available."""
        if self.player is None:
            return
        from PySide6.QtCore import QUrl

        self.player.setSource(QUrl.fromLocalFile(path))
