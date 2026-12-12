"""Grid of rendered clips, caption edits, and a re-render request."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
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

    def __init__(self) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        self.list = QListWidget()
        self.player = PreviewPlayer()
        self.words = QTableWidget(0, 3)
        self.words.setHorizontalHeaderLabels(["word", "start", "end"])
        self.rerender = QPushButton("Re-render captions")
        self.approve = QPushButton("Approve all")
        right = QVBoxLayout()
        right.addWidget(self.player)
        right.addWidget(QLabel("Caption words"))
        right.addWidget(self.words)
        right.addWidget(self.rerender)
        right.addWidget(self.approve)
        layout.addWidget(self.list, 1)
        layout.addLayout(right, 2)
        self.list.currentTextChanged.connect(self._open)
        self.rerender.clicked.connect(self._rerender)
        self._current: Path | None = None

    def load_folder(self, folder: Path) -> None:
        """List per-clip JSON files under the run directory."""
        self.list.clear()
        if not folder.is_dir():
            return
        for path in sorted(folder.rglob("*.json")):
            if path.parent.name.startswith("_") or path.name in {"run_summary.json"}:
                continue
            self.list.addItem(str(path))

    def _open(self, text: str) -> None:
        if not text:
            return
        path = Path(text)
        self._current = path
        payload = json.loads(path.read_text(encoding="utf-8"))
        words = payload.get("words") or []
        self.words.setRowCount(len(words))
        for row, word in enumerate(words):
            self.words.setItem(row, 0, QTableWidgetItem(str(word.get("text", ""))))
            self.words.setItem(row, 1, QTableWidgetItem(f"{word.get('start', 0):.2f}"))
            self.words.setItem(row, 2, QTableWidgetItem(f"{word.get('end', 0):.2f}"))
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
