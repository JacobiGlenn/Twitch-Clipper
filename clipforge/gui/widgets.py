"""Shared desktop widgets. Screens should use these instead of one-off buttons."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from clipforge.gui.tokens import load_tokens


def _fit_button(button: QPushButton, minimum: int | None = None) -> None:
    """Keep a button as wide as its label. Never shrink below that width."""
    tokens = load_tokens()
    button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    button.ensurePolished()
    floor = minimum if minimum is not None else tokens.action.min_width_px
    width = max(floor, button.sizeHint().width(), button.minimumSizeHint().width())
    button.setMinimumWidth(width)


def make_button(text: str, kind: str = "secondary", parent: QWidget | None = None) -> QPushButton:
    """Primary, secondary, danger, or text button with a content-sized width."""
    button = QPushButton(text, parent)
    button.setObjectName(kind if kind in {"primary", "secondary", "danger", "textButton"} else "secondary")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    _fit_button(button)
    return button


def download_icon(size: int | None = None) -> QIcon:
    """Small downward arrow for Download."""
    tokens = load_tokens()
    edge = size or tokens.action.icon_px
    pixmap = QPixmap(edge, edge)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(load_tokens().color.text))
    pen.setWidth(max(2, edge // 8))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    mid = edge // 2
    painter.drawLine(mid, 2, mid, edge - 5)
    painter.drawLine(mid, edge - 4, 3, mid)
    painter.drawLine(mid, edge - 4, edge - 4, mid)
    painter.end()
    return QIcon(pixmap)


def keep_button(parent: QWidget | None = None) -> QPushButton:
    """Keep action. The word stays fully visible."""
    button = make_button("Keep", "secondary", parent)
    button.setAccessibleName("Keep")
    button.setToolTip("Keep this clip")
    _fit_button(button)
    return button


def download_button(parent: QWidget | None = None, with_word: bool = False) -> QPushButton:
    """Download action. Arrow by default, with the word Download as the accessible name."""
    tokens = load_tokens()
    button = make_button("Download" if with_word else "", "secondary", parent)
    button.setIcon(download_icon())
    button.setIconSize(QSize(tokens.action.icon_px, tokens.action.icon_px))
    button.setAccessibleName("Download")
    button.setToolTip("Download")
    if not with_word:
        button.setText("")
    _fit_button(button, minimum=tokens.hit.min_px)
    return button


def fit_labeled_button(button: QPushButton) -> None:
    """Resize an existing Keep or Download button to its label."""
    _fit_button(button)


class Card(QFrame):
    """Surface card."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class StatusChip(QLabel):
    """Idle, running, done, failed, or cancelled."""

    def __init__(self, text: str = "Idle", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("statusChip")
        self.set_tone("idle")

    def set_tone(self, tone: str, text: str | None = None) -> None:
        """Set the chip label and color role."""
        if text is not None:
            self.setText(text)
        self.setProperty("tone", tone)
        self.style().unpolish(self)
        self.style().polish(self)


class EmptyState(QFrame):
    """Empty, loading, or failure copy with an optional action."""

    def __init__(self, title: str, detail: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("emptyState")
        layout = QVBoxLayout(self)
        tokens = load_tokens()
        layout.setContentsMargins(tokens.space.lg, tokens.space.lg, tokens.space.lg, tokens.space.lg)
        layout.setSpacing(tokens.space.sm)
        self.title = QLabel(title)
        self.title.setObjectName("stageTitle")
        self.title.setWordWrap(True)
        self.detail = QLabel(detail)
        self.detail.setObjectName("hint")
        self.detail.setWordWrap(True)
        self.action = make_button("Try again", "secondary")
        self.action.hide()
        layout.addWidget(self.title)
        layout.addWidget(self.detail)
        layout.addWidget(self.action, alignment=Qt.AlignmentFlag.AlignLeft)

    def show_state(self, title: str, detail: str, action: str | None = None) -> None:
        """Replace the empty, loading, or failure copy."""
        self.title.setText(title)
        self.detail.setText(detail)
        if action:
            self.action.setText(action)
            fit_labeled_button(self.action)
            self.action.show()
        else:
            self.action.hide()


class ProgressTrack(QProgressBar):
    """Determinate progress bar used by Working."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setRange(0, 1000)
        self.setValue(0)
        self.setTextVisible(False)
        self.setFixedHeight(10)


class ToastBar(QFrame):
    """Short status line with an optional Undo action."""

    undo_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("toastBar")
        layout = QHBoxLayout(self)
        tokens = load_tokens()
        layout.setContentsMargins(tokens.space.md, tokens.space.sm, tokens.space.md, tokens.space.sm)
        self.label = QLabel("")
        self.label.setObjectName("hint")
        self.label.setWordWrap(True)
        self.undo = make_button("Undo", "secondary")
        self.undo.clicked.connect(self.undo_requested.emit)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.undo)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, undo: bool = False) -> None:
        """Show a message. Undo stays until the toast times out or the user acts."""
        tokens = load_tokens()
        self.label.setText(text)
        self.undo.setVisible(undo)
        self.show()
        self._timer.start(tokens.motion.toast_ms)


class TabBar(QWidget):
    """Create, Working, and Library."""

    changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tabBar")
        layout = QHBoxLayout(self)
        tokens = load_tokens()
        layout.setContentsMargins(tokens.space.lg, tokens.space.xs, tokens.space.lg, 0)
        layout.setSpacing(tokens.space.sm)
        self.buttons: dict[str, QPushButton] = {}
        for key, label in (("create", "Create"), ("working", "Working"), ("library", "Library")):
            button = QPushButton(label)
            button.setObjectName("tabButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setAccessibleName(label)
            button.clicked.connect(lambda _checked=False, name=key: self._clicked(name))
            self.buttons[key] = button
            layout.addWidget(button)
        layout.addStretch(1)
        self.select("create")

    def _clicked(self, key: str) -> None:
        self.select(key)
        self.changed.emit(key)

    def select(self, key: str) -> None:
        """Check one tab. Does not emit, so the window can sync the bar without a loop."""
        for name, button in self.buttons.items():
            button.setChecked(name == key)


class BlastField(QWidget):
    """Near-black field with faint diagonal blast marks."""

    def paintEvent(self, event) -> None:  # noqa: N802
        tokens = load_tokens()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(tokens.color.bg))
        color = QColor(tokens.color.blast)
        color.setAlpha(tokens.color.blast_alpha)
        pen = QPen(color)
        pen.setWidth(2)
        painter.setPen(pen)
        step = tokens.space.xxl
        width = self.width()
        height = self.height()
        x = -height
        while x < width + height:
            painter.drawLine(x, 0, x + height, height)
            x += step
        painter.end()
        super().paintEvent(event)
