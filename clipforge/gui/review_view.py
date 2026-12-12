"""Finished clips. One list, one player, caption edits underneath. Nothing is stacked on top of the picture."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from clipforge.gui.player import PreviewPlayer


class ReviewView(QWidget):
    """Lists clip JSON files and lets a word be corrected."""

    rerender_requested = Signal(str)
    back = Signal()
    open_folder = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        self.back_button = QPushButton("Back to progress")
        self.back_button.setObjectName("textButton")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        title = QLabel("Clips")
        title.setObjectName("stageTitle")
        header.addWidget(self.back_button)
        header.addStretch(1)
        header.addWidget(title)
        header.addStretch(1)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.list = QListWidget()
        self.list.setMinimumWidth(220)
        self.list.setMaximumWidth(280)
        right = QVBoxLayout()
        right.setSpacing(10)
        self.player = PreviewPlayer()
        words_label = QLabel("Caption words")
        words_label.setObjectName("hint")
        self.words = QTableWidget(0, 3)
        self.words.setHorizontalHeaderLabels(["word", "start", "end"])
        self.words.setMaximumHeight(140)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.rerender = QPushButton("Re-burn captions")
        self.rerender.setObjectName("textButton")
        self.rerender.setCursor(Qt.CursorShape.PointingHandCursor)
        self.folder_button = QPushButton("Show the folder")
        self.folder_button.setObjectName("primary")
        self.folder_button.setCursor(Qt.CursorShape.PointingHandCursor)
        actions.addWidget(self.rerender)
        actions.addStretch(1)
        actions.addWidget(self.folder_button)
        right.addWidget(self.player)
        right.addWidget(words_label)
        right.addWidget(self.words)
        right.addLayout(actions)
        body.addWidget(self.list)
        body.addLayout(right, 1)
        layout.addLayout(header)
        layout.addLayout(body, 1)
        self.list.currentItemChanged.connect(self._open_item)
        self.rerender.clicked.connect(self._rerender)
        self.back_button.clicked.connect(self.back.emit)
        self.folder_button.clicked.connect(self.open_folder.emit)
        self._current: Path | None = None

    def load_folder(self, folder: Path) -> None:
        """List per-clip JSON files under the run directory."""
        self.list.clear()
        if not folder.is_dir():
            return
        for path in sorted(folder.rglob("*.json")):
            if path.parent.name.startswith("_") or path.name in {"run_summary.json"}:
                continue
            item = QListWidgetItem(path.stem)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(path.stem)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _open_item(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None = None) -> None:
        if current is None:
            return
        text = current.data(Qt.ItemDataRole.UserRole)
        if not text:
            return
        path = Path(str(text))
        self._current = path
        payload = json.loads(path.read_text(encoding="utf-8"))
        words = payload.get("words") or []
        self.words.setRowCount(len(words))
        for row, word in enumerate(words):
            self.words.setItem(row, 0, QTableWidgetItem(str(word.get("text", ""))))
            self.words.setItem(row, 1, QTableWidgetItem(f"{word.get('start', 0):.2f}"))
            self.words.setItem(row, 2, QTableWidgetItem(f"{word.get('end', 0):.2f}"))
        self.words.resizeColumnsToContents()
        mp4 = payload.get("files", {}).get("mp4")
        if mp4:
            self.player.load(mp4)
        platform = payload.get("platform")
        from clipforge.core.config import load_config

        config = load_config()
        preset = config.platforms.get(platform or "")
        if preset:
            self.player.overlay.set_margins(preset.safe_top, preset.safe_bottom, preset.safe_left, preset.safe_right)

    def _rerender(self) -> None:
        if self._current is None:
            return
        payload = json.loads(self._current.read_text(encoding="utf-8"))
        words = payload.get("words") or []
        for row, word in enumerate(words):
            item = self.words.item(row, 0)
            if item is not None:
                word["text"] = item.text()
        payload["words"] = words
        self._current.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        self.rerender_requested.emit(str(self._current))
