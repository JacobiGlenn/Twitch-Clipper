"""Library of finished clips. Open folder, rename, delete to trash with undo."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from clipforge.core import library
from clipforge.core.config import AppConfig
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import EmptyState, ToastBar, download_button, fit_labeled_button, keep_button, make_button


class LibraryCard(QFrame):
    """One finished clip."""

    open_requested = Signal(str)
    rename_requested = Signal(str)
    delete_requested = Signal(str)
    download_requested = Signal(str)
    keep_requested = Signal(str)

    def __init__(self, item: library.LibraryItem) -> None:
        super().__init__()
        self.item = item
        self.setObjectName("libraryCard")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        tokens = load_tokens()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.sm)
        self.title = QLabel(item.title)
        self.title.setObjectName("clipTitle")
        self.title.setWordWrap(True)
        meta = f"{item.duration_s:.0f} s" if item.duration_s else item.video.name
        self.meta = QLabel(meta)
        self.meta.setObjectName("clipMeta")
        actions = QHBoxLayout()
        actions.setSpacing(tokens.space.sm)
        self.keep = keep_button()
        self.download = download_button()
        self.rename = make_button("Rename", "secondary")
        self.delete = make_button("Delete", "danger")
        for button in (self.keep, self.download, self.rename, self.delete):
            fit_labeled_button(button)
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addWidget(self.title)
        layout.addWidget(self.meta)
        layout.addLayout(actions)
        key = str(item.video)
        self.keep.clicked.connect(lambda: self.keep_requested.emit(key))
        self.download.clicked.connect(lambda: self.download_requested.emit(key))
        self.rename.clicked.connect(lambda: self.rename_requested.emit(key))
        self.delete.clicked.connect(lambda: self.delete_requested.emit(key))

    def required_action_width(self) -> int:
        """Width the action row needs so Keep and Download stay fully visible."""
        tokens = load_tokens()
        buttons = (self.keep, self.download, self.rename, self.delete)
        return sum(button.minimumWidth() for button in buttons) + tokens.space.sm * (len(buttons) - 1)


class LibraryView(QWidget):
    """Previous clips and videos."""

    open_folder = Signal()
    download_requested = Signal(str)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.destination: Path | None = None
        self._items: dict[str, library.LibraryItem] = {}
        self._cards: list[LibraryCard] = []
        self._undo: list[str] = []
        tokens = load_tokens()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.lg, tokens.space.md, tokens.space.lg, tokens.space.md)
        layout.setSpacing(tokens.space.md)
        header = QHBoxLayout()
        title = QLabel("Library")
        title.setObjectName("stageTitle")
        self.open_button = make_button("Open folder", "secondary")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.open_button)
        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.empty = EmptyState("No clips yet", "Finished clips land in ClipForge Videos. Make one from Create.")
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.host = QWidget()
        self.list = QVBoxLayout(self.host)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(tokens.space.sm)
        self.list.addStretch(1)
        self.scroll.setWidget(self.host)
        self.toast = ToastBar()
        self.toast.undo_requested.connect(self.undo_delete)
        layout.addLayout(header)
        layout.addWidget(self.status)
        layout.addWidget(self.empty)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.toast)
        self.open_button.clicked.connect(self.open_folder.emit)
        self.empty.action.clicked.connect(self.reload)

    def set_destination(self, path: Path | None) -> None:
        """Point the library at a destination folder."""
        self.destination = path
        self.reload()

    def reload(self) -> None:
        """Scan ClipForge Videos. Shows loading, empty, or the clip list."""
        self.status.setText("Loading clips…")
        self.empty.show_state("Loading clips", "Reading ClipForge Videos.")
        self.empty.show()
        self.scroll.hide()
        for card in self._cards:
            self.list.removeWidget(card)
            card.deleteLater()
        self._cards.clear()
        self._items.clear()
        if self.destination is None:
            self.status.setText("")
            self.empty.show_state("No folder yet", "Choose where clips are saved, then come back.", "Reload")
            return
        folder = library.library_folder(self.destination)
        try:
            items = library.list_library(self.destination)
        except OSError:
            self.status.setText("")
            self.empty.show_state("Library could not be read", f"ClipForge could not open {folder}.", "Reload")
            return
        if not items:
            self.status.setText(str(folder))
            self.empty.show_state("No clips yet", "Finished clips land in ClipForge Videos. Make one from Create.")
            return
        self.empty.hide()
        self.scroll.show()
        self.status.setText(f"{len(items)} clip{'s' if len(items) != 1 else ''} in ClipForge Videos")
        for item in items:
            card = LibraryCard(item)
            card.keep_requested.connect(self._keep)
            card.download_requested.connect(self.download_requested.emit)
            card.rename_requested.connect(self._rename)
            card.delete_requested.connect(self._delete)
            self._items[str(item.video)] = item
            self._cards.append(card)
            self.list.insertWidget(self.list.count() - 1, card)

    def cards(self) -> list[LibraryCard]:
        """Visible library cards."""
        return list(self._cards)

    def _keep(self, key: str) -> None:
        item = self._items.get(key)
        if item is None:
            return
        self.toast.show_message(f"Kept {item.title}.")
        self.status.setText(f"Kept {item.title}.")

    def _rename(self, key: str) -> None:
        item = self._items.get(key)
        if item is None:
            return
        text, ok = QInputDialog.getText(self, "Rename clip", "Clip name", text=item.title)
        if not ok:
            return
        try:
            library.rename_item(item, text)
        except (OSError, ValueError) as exc:
            self.toast.show_message(str(exc))
            self.status.setText(str(exc))
            return
        self.toast.show_message("Clip renamed.")
        self.reload()

    def _delete(self, key: str) -> None:
        item = self._items.get(key)
        if item is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete clip",
            f"Move \"{item.title}\" to the trash? You can undo.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        entry = library.trash_item(self.config, item)
        self._undo.append(entry.entry_id)
        self.toast.show_message(f"Moved {item.title} to the trash.", undo=True)
        self.reload()

    def undo_delete(self) -> None:
        """Restore the last trashed library clip."""
        if not self._undo:
            return
        entry_id = self._undo.pop()
        library.restore_item(self.config, entry_id)
        self.toast.show_message("Clip restored.")
        self.reload()
