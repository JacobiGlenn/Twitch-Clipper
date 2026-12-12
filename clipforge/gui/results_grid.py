"""Live clip cards. Click opens the review editor. Checkboxes feed export."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from clipforge.core.config import AppConfig
from clipforge.gui.clip_cards import ClipCard


class _CardFrame(QFrame):
    """One clip. Clicking the picture opens review. The checkbox is for export."""

    opened = Signal(int)
    toggled = Signal(int, bool)

    def __init__(self, card: ClipCard, config: AppConfig) -> None:
        super().__init__()
        self.clip_id = card.clip_id
        self.setObjectName("clipCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(config.gui.card_width)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        top = QHBoxLayout()
        self.check = QCheckBox()
        self.check.setObjectName("clipCheck")
        top.addWidget(self.check)
        top.addStretch(1)
        self.score = QLabel()
        self.score.setObjectName("clipScore")
        top.addWidget(self.score)
        self.thumb = QLabel()
        self.thumb.setObjectName("clipThumb")
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setFixedSize(config.gui.thumb_width, config.gui.thumb_height)
        self.title = QLabel()
        self.title.setObjectName("clipTitle")
        self.title.setWordWrap(True)
        self.meta = QLabel()
        self.meta.setObjectName("hint")
        self.badges = QLabel()
        self.badges.setObjectName("clipBadges")
        self.badges.setWordWrap(True)
        layout.addLayout(top)
        layout.addWidget(self.thumb)
        layout.addWidget(self.title)
        layout.addWidget(self.meta)
        layout.addWidget(self.badges)
        self.check.toggled.connect(lambda checked: self.toggled.emit(self.clip_id, checked))
        self.apply(card, config)

    def apply(self, card: ClipCard, config: AppConfig) -> None:
        """Refresh labels when another platform finishes."""
        decimals = config.gui.score_decimals
        self.score.setText(f"{card.score:.{decimals}f}" if card.score else "—")
        self.title.setText(card.hook_title)
        if card.duration_s:
            self.meta.setText(f"{card.duration_s:.0f} s")
        else:
            self.meta.setText("Rendering")
        labels = [config.gui.platform_labels.get(key, key) for key in card.platforms]
        self.badges.setText("  ·  ".join(labels) if labels else "")
        if card.thumb:
            pixmap = QPixmap(card.thumb)
            if not pixmap.isNull():
                self.thumb.setPixmap(
                    pixmap.scaled(
                        config.gui.thumb_width,
                        config.gui.thumb_height,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                return
        self.thumb.setText("Clip")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if child is self.check:
                super().mousePressEvent(event)
                return
            self.opened.emit(self.clip_id)
        super().mousePressEvent(event)


class ResultsGrid(QWidget):
    """Cards that appear as Pipeline events name finished clips."""

    opened = Signal(int)
    selection_changed = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._cards: dict[int, ClipCard] = {}
        self._widgets: dict[int, _CardFrame] = {}
        self._order: list[int] = []
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(8)
        self.empty = QLabel("Paste a Twitch link or drop a video. Clips will show up here as they are found.")
        self.empty.setObjectName("hint")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(config.gui.thumb_height)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        shell.addWidget(self.empty)
        shell.addWidget(self.grid_host)
        self.grid_host.hide()

    def clear(self) -> None:
        """Drop every card before a new run."""
        self._cards.clear()
        self._order.clear()
        for widget in self._widgets.values():
            widget.setParent(None)
            widget.deleteLater()
        self._widgets.clear()
        self.empty.show()
        self.grid_host.hide()
        self.selection_changed.emit()

    def upsert(self, card: ClipCard) -> None:
        """Add a clip or merge another platform onto an existing card."""
        existing = self._cards.get(card.clip_id)
        if existing is None:
            self._cards[card.clip_id] = card
            self._order.append(card.clip_id)
            widget = _CardFrame(card, self.config)
            widget.opened.connect(self.opened.emit)
            widget.toggled.connect(lambda _cid, _on: self.selection_changed.emit())
            self._widgets[card.clip_id] = widget
        else:
            existing.merge(card)
            self._widgets[card.clip_id].apply(existing, self.config)
        self._relayout()
        self.empty.hide()
        self.grid_host.show()

    def card(self, clip_id: int) -> ClipCard | None:
        """Look up one card."""
        return self._cards.get(clip_id)

    def cards(self) -> list[ClipCard]:
        """Cards in the order they appeared."""
        return [self._cards[clip_id] for clip_id in self._order if clip_id in self._cards]

    def selected(self) -> list[ClipCard]:
        """Checked cards. Empty means the user has not picked any."""
        chosen: list[ClipCard] = []
        for clip_id in self._order:
            widget = self._widgets.get(clip_id)
            if widget is not None and widget.check.isChecked():
                chosen.append(self._cards[clip_id])
        return chosen

    def select_all(self, checked: bool = True) -> None:
        """Tick or clear every card."""
        for widget in self._widgets.values():
            widget.check.setChecked(checked)

    def set_empty_text(self, text: str) -> None:
        """Plain-language empty copy for idle, running, and no-result states."""
        self.empty.setText(text)

    def count(self) -> int:
        """How many distinct clips are on the grid."""
        return len(self._order)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item is not None:
                widget = item.widget()
                if widget is not None:
                    widget.setParent(self.grid_host)
        width = max(self.width(), self.config.gui.card_width)
        columns = max(1, width // (self.config.gui.card_width + 12))
        for index, clip_id in enumerate(self._order):
            widget = self._widgets[clip_id]
            self.grid.addWidget(widget, index // columns, index % columns)
        self.grid_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
