"""Library of finished clips. Grouped by source video, with search, preview, and trash undo."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from clipforge.core import library
from clipforge.core.config import AppConfig
from clipforge.core.logging import log_event, logger
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import EmptyState, ToastBar, download_button, fit_labeled_button, keep_button, make_button

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
except Exception:  # pragma: no cover - optional backend
    QMediaPlayer = None  # type: ignore[misc, assignment]
    QVideoWidget = None  # type: ignore[misc, assignment]
    QAudioOutput = None  # type: ignore[misc, assignment]

_LOG = logger()


class LibraryPreview(QFrame):
    """In-app preview for one library clip. Missing files stay a failure state."""

    play_requested = Signal()
    download_requested = Signal(str)
    closed = Signal()
    open_folder = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("libraryPreview")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.item: library.LibraryItem | None = None
        tokens = load_tokens()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.md)
        self.video = QVideoWidget(self) if QVideoWidget is not None else QLabel(self)
        self.video.setObjectName("clipThumb")
        self.video.setFixedSize(tokens.library.preview_width, tokens.library.preview_height)
        if isinstance(self.video, QLabel):
            self.video.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.video.setWordWrap(True)
        self.still = QLabel()
        self.still.setObjectName("clipThumb")
        self.still.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.still.setFixedSize(tokens.library.preview_width, tokens.library.preview_height)
        self.still.setWordWrap(True)
        side = QVBoxLayout()
        side.setSpacing(tokens.space.sm)
        self.title = QLabel("")
        self.title.setObjectName("clipTitle")
        self.title.setWordWrap(True)
        self.meta = QLabel("")
        self.meta.setObjectName("clipMeta")
        self.meta.setWordWrap(True)
        self.failure = EmptyState("This clip file is missing", "Open the folder to look for it, or delete the leftover details.")
        self.failure.hide()
        actions = QHBoxLayout()
        actions.setSpacing(tokens.space.sm)
        self.play = make_button("Play", "primary")
        self.play.setAccessibleName("Play")
        self.play.setToolTip("Play this clip")
        self.download = download_button()
        self.close_button = make_button("Close", "secondary")
        self.close_button.setAccessibleName("Close preview")
        self.close_button.setToolTip("Close preview")
        for button in (self.play, self.download, self.close_button):
            fit_labeled_button(button)
            actions.addWidget(button)
        actions.addStretch(1)
        side.addWidget(self.title)
        side.addWidget(self.meta)
        side.addWidget(self.failure)
        side.addLayout(actions)
        side.addStretch(1)
        layout.addWidget(self.video)
        layout.addWidget(self.still)
        layout.addLayout(side, 1)
        self.play.clicked.connect(self.play_requested.emit)
        self.download.clicked.connect(self._download)
        self.close_button.clicked.connect(self._close)
        self.failure.action.clicked.connect(self.open_folder.emit)
        self.player = None
        if QMediaPlayer is not None and QVideoWidget is not None and isinstance(self.video, QVideoWidget):
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.audio.setVolume(1.0)
            self.player.setAudioOutput(self.audio)
            self.player.setVideoOutput(self.video)
            self.player.playbackStateChanged.connect(self._on_state)
            self.player.errorOccurred.connect(self._on_error)
        self._playing = False
        self.hide()

    def show_item(self, item: library.LibraryItem) -> None:
        """Load one clip into the preview. Does not autoplay."""
        self.item = item
        self.title.setText(item.title)
        self.meta.setText(
            f"{item.group_label}  ·  {library.format_duration(item.duration_s)}  ·  {library.format_date(item.created_at)}"
        )
        missing = item.missing or not item.video.is_file()
        self.play.setEnabled(not missing)
        self.download.setEnabled(not missing)
        if missing:
            self.failure.show_state(
                "This clip file is missing",
                "Open the folder to look for it, or delete the leftover details.",
                "Open folder",
            )
            self.failure.show()
            self.video.hide()
            self.still.show()
            self.still.setText("File missing")
            self.still.setPixmap(QPixmap())
            if self.player is not None:
                self.player.stop()
                self.player.setSource(QUrl())
            self.play.setText("Play")
            self.show()
            return
        self.failure.hide()
        pixmap = QPixmap(str(item.thumb)) if item.thumb else QPixmap()
        tokens = load_tokens()
        if not pixmap.isNull():
            self.still.setPixmap(
                pixmap.scaled(
                    tokens.library.preview_width,
                    tokens.library.preview_height,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            self.still.setText("")
        else:
            self.still.setPixmap(QPixmap())
            self.still.setText("No preview")
        if self.player is not None:
            self.video.show()
            self.still.hide()
            self.player.setSource(QUrl.fromLocalFile(str(item.video)))
            self.player.pause()
        else:
            self.video.hide()
            self.still.show()
        self.play.setText("Play")
        self._playing = False
        self.show()

    def toggle(self) -> None:
        """Play or pause the current preview."""
        if self.item is None or self.item.missing or not self.item.video.is_file():
            return
        if self.player is None:
            return
        if self._playing:
            self.player.pause()
        else:
            self.player.play()

    def stop(self) -> None:
        """Stop playback and hide the preview."""
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        self._playing = False
        self.play.setText("Play")
        self.item = None
        self.hide()

    def _download(self) -> None:
        if self.item is None:
            return
        self.download_requested.emit(str(self.item.video))

    def _close(self) -> None:
        self.stop()
        self.closed.emit()

    def _on_state(self, state) -> None:
        playing = False
        if self.player is not None:
            playing = state == self.player.PlaybackState.PlayingState
        self._playing = playing
        self.play.setText("Pause" if playing else "Play")
        fit_labeled_button(self.play)

    def _on_error(self, *_args: object) -> None:
        """Keep the still frame when the file cannot be decoded."""
        if self.player is not None:
            self.player.stop()
        self.video.hide()
        self.still.show()
        self._playing = False
        self.play.setText("Play")
        fit_labeled_button(self.play)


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
        layout = QHBoxLayout(self)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.md)
        self.thumb = QLabel()
        self.thumb.setObjectName("clipThumb")
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setFixedSize(tokens.library.thumb_width, tokens.library.thumb_height)
        self.thumb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.thumb.setWordWrap(True)
        body = QVBoxLayout()
        body.setSpacing(tokens.space.sm)
        self.title = QLabel(item.title)
        self.title.setObjectName("clipTitle")
        self.title.setWordWrap(True)
        duration = library.format_duration(item.duration_s)
        date = library.format_date(item.created_at)
        extra = "File missing" if item.missing else item.video.name
        self.meta = QLabel(f"{duration}  ·  {date}  ·  {extra}")
        self.meta.setObjectName("clipMeta")
        self.meta.setWordWrap(True)
        self.missing = QLabel("This clip file is missing.")
        self.missing.setObjectName("hint")
        self.missing.setWordWrap(True)
        self.missing.setVisible(item.missing)
        primary = QHBoxLayout()
        primary.setSpacing(tokens.space.sm)
        secondary = QHBoxLayout()
        secondary.setSpacing(tokens.space.sm)
        self.keep = keep_button()
        self.download = download_button()
        self.play = make_button("Play", "secondary")
        self.play.setAccessibleName("Play")
        self.play.setToolTip("Play this clip")
        self.rename = make_button("Rename", "secondary")
        self.delete = make_button("Delete", "danger")
        for button in (self.keep, self.download, self.play, self.rename, self.delete):
            fit_labeled_button(button)
        primary.addWidget(self.keep)
        primary.addWidget(self.download)
        primary.addWidget(self.play)
        primary.addStretch(1)
        secondary.addWidget(self.rename)
        secondary.addWidget(self.delete)
        secondary.addStretch(1)
        body.addWidget(self.title)
        body.addWidget(self.meta)
        body.addWidget(self.missing)
        body.addLayout(primary)
        body.addLayout(secondary)
        body.addStretch(1)
        layout.addWidget(self.thumb, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(body, 1)
        self._paint_thumb()
        self._apply_missing()
        needed = self.required_action_width() + tokens.library.thumb_width + tokens.space.md * 3
        self.setMinimumWidth(max(tokens.library.card_min_width, needed))
        key = str(item.video)
        self.keep.clicked.connect(lambda: self.keep_requested.emit(key))
        self.download.clicked.connect(lambda: self.download_requested.emit(key))
        self.play.clicked.connect(lambda: self.open_requested.emit(key))
        self.rename.clicked.connect(lambda: self.rename_requested.emit(key))
        self.delete.clicked.connect(lambda: self.delete_requested.emit(key))

    def _paint_thumb(self) -> None:
        tokens = load_tokens()
        if self.item.missing:
            self.thumb.setPixmap(QPixmap())
            self.thumb.setText("File missing")
            return
        pixmap = QPixmap(str(self.item.thumb)) if self.item.thumb else QPixmap()
        if pixmap.isNull():
            self.thumb.setPixmap(QPixmap())
            self.thumb.setText("No preview")
            return
        self.thumb.setText("")
        self.thumb.setPixmap(
            pixmap.scaled(
                tokens.library.thumb_width,
                tokens.library.thumb_height,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _apply_missing(self) -> None:
        missing = self.item.missing or not self.item.video.is_file()
        self.play.setEnabled(not missing)
        self.download.setEnabled(not missing)
        self.rename.setEnabled(not missing)
        self.setProperty("missing", missing)

    def mark_kept(self) -> None:
        """Show the Keep action as done and refit the label."""
        self.keep.setText("Kept")
        self.keep.setAccessibleName("Kept")
        self.keep.setToolTip("Already kept")
        fit_labeled_button(self.keep)
        self.keep.setEnabled(False)

    def required_action_width(self) -> int:
        """Width the action rows need so Keep and Download stay fully visible."""
        tokens = load_tokens()
        primary = (self.keep, self.download, self.play)
        secondary = (self.rename, self.delete)
        first = sum(button.minimumWidth() for button in primary) + tokens.space.sm * (len(primary) - 1)
        second = sum(button.minimumWidth() for button in secondary) + tokens.space.sm * (len(secondary) - 1)
        return max(first, second)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if self.childAt(event.position().toPoint()) is self.thumb:
                self.open_requested.emit(str(self.item.video))
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            self.open_requested.emit(str(self.item.video))
            event.accept()
            return
        super().keyPressEvent(event)


class LibraryView(QWidget):
    """Previous clips and videos from ClipForge Videos."""

    open_folder = Signal()
    download_requested = Signal(str)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.destination: Path | None = None
        self._all: list[library.LibraryItem] = []
        self._items: dict[str, library.LibraryItem] = {}
        self._cards: list[LibraryCard] = []
        self._groups: list[QWidget] = []
        self._undo: list[str] = []
        self._kept: set[str] = set()
        self._visible = 0
        tokens = load_tokens()
        self._page = tokens.library.page_size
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
        tools = QHBoxLayout()
        tools.setSpacing(tokens.space.sm)
        self.search = QLineEdit()
        self.search.setObjectName("librarySearch")
        self.search.setPlaceholderText("Search clips")
        self.search.setAccessibleName("Search clips")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(tokens.library.search_min_width)
        self.sort = QComboBox()
        self.sort.setObjectName("librarySort")
        self.sort.setAccessibleName("Sort clips")
        for key, label in (
            (library.SORT_NEWEST, "Newest"),
            (library.SORT_OLDEST, "Oldest"),
            (library.SORT_TITLE, "Title"),
            (library.SORT_LONGEST, "Longest"),
        ):
            self.sort.addItem(label, key)
        tools.addWidget(self.search, 1)
        tools.addWidget(self.sort)
        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.empty = EmptyState("No clips yet", "Finished clips land in ClipForge Videos. Make one from Create.")
        self.preview = LibraryPreview()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.host = QWidget()
        self.list = QVBoxLayout(self.host)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(tokens.space.md)
        self.more = make_button("Show more", "secondary")
        self.more.setAccessibleName("Show more clips")
        self.more.hide()
        self.list.addStretch(1)
        self.scroll.setWidget(self.host)
        self.toast = ToastBar()
        self.toast.undo_requested.connect(self.undo_delete)
        layout.addLayout(header)
        layout.addLayout(tools)
        layout.addWidget(self.status)
        layout.addWidget(self.empty)
        layout.addWidget(self.preview)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.toast)
        self.open_button.clicked.connect(self.open_folder.emit)
        self.empty.action.clicked.connect(self._empty_action)
        self.search.textChanged.connect(self._filters_changed)
        self.sort.currentIndexChanged.connect(self._filters_changed)
        self.more.clicked.connect(self.show_more)
        self.preview.play_requested.connect(self.preview.toggle)
        self.preview.download_requested.connect(self._download)
        self.preview.open_folder.connect(self.open_folder.emit)
        self.preview.closed.connect(self._preview_closed)

    def set_destination(self, path: Path | None) -> None:
        """Point the library at a destination folder."""
        self.destination = path
        self.reload()

    def reload(self) -> None:
        """Scan ClipForge Videos. Shows loading, empty, failure, or the clip list."""
        self.status.setText("Loading clips…")
        self.empty.show_state("Loading clips", "Reading ClipForge Videos.")
        self.empty.show()
        self.scroll.hide()
        self.more.hide()
        self.preview.stop()
        self._clear_list()
        self._all = []
        self._items.clear()
        self._visible = self._page
        if self.destination is None:
            self.status.setText("")
            self.empty.show_state("No folder yet", "Choose where clips are saved, then come back.", "Reload")
            return
        folder = library.library_folder(self.destination)
        try:
            items = library.list_library(self.destination)
        except OSError:
            log_event(_LOG, "library_read_failed", folder=str(folder))
            self.status.setText("")
            self.empty.show_state("Library could not be read", f"ClipForge could not open {folder}.", "Reload")
            return
        self._all = items
        log_event(_LOG, "library_reload", count=len(items), missing=sum(1 for item in items if item.missing))
        if not items:
            self.status.setText(str(folder))
            self.empty.show_state("No clips yet", "Finished clips land in ClipForge Videos. Make one from Create.")
            return
        self._render()

    def cards(self) -> list[LibraryCard]:
        """Visible library cards."""
        return list(self._cards)

    def visible_items(self) -> list[library.LibraryItem]:
        """Clips that match the current search and sort, including ones not yet shown."""
        query = self.search.text()
        matched = [item for item in self._all if library.matches_query(item, query)]
        return library.sort_items(matched, str(self.sort.currentData() or library.SORT_NEWEST))

    def show_more(self) -> None:
        """Reveal the next page of a large library."""
        self._visible += self._page
        self._render()

    def open_clip(self, key: str) -> None:
        """Show the preview for one clip, including the missing-file state."""
        item = self._items.get(key)
        if item is None:
            return
        for card in self._cards:
            selected = str(card.item.video) == key
            card.setProperty("selected", selected)
            card.style().unpolish(card)
            card.style().polish(card)
        self.preview.show_item(item)
        if item.missing or not item.video.is_file():
            self.status.setText(f"{item.title} is missing.")
            log_event(_LOG, "library_missing_file", clip_id=item.clip_id)
            return
        self.status.setText(f"Previewing {item.title}.")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._cards:
            self._place_cards()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._cards:
            self._place_cards()

    def _empty_action(self) -> None:
        if self.empty.title.text() == "No matching clips":
            self.search.clear()
            return
        self.reload()

    def _filters_changed(self, *_args: object) -> None:
        if not self._all:
            return
        self._visible = self._page
        self.preview.stop()
        self._render()

    def _render(self) -> None:
        self._clear_list()
        matched = self.visible_items()
        if not matched:
            self.scroll.hide()
            self.more.hide()
            self.empty.show()
            self.empty.show_state("No matching clips", "Clear the search or pick another sort.", "Clear search")
            self.status.setText("0 clips match this search.")
            return
        shown = matched[: self._visible]
        remaining = len(matched) - len(shown)
        self.empty.hide()
        self.scroll.show()
        noun = "clip" if len(matched) == 1 else "clips"
        if remaining:
            self.status.setText(f"Showing {len(shown)} of {len(matched)} {noun} in ClipForge Videos")
            self.more.show()
        else:
            missing = sum(1 for item in matched if item.missing)
            extra = f" · {missing} missing" if missing else ""
            self.status.setText(f"{len(matched)} {noun} in ClipForge Videos{extra}")
            self.more.hide()
        groups = library.grouped_items(shown)
        for _key, label, members in groups:
            heading = QLabel(label)
            heading.setObjectName("clipTitle")
            heading.setWordWrap(True)
            count = QLabel(f"{len(members)} clip{'s' if len(members) != 1 else ''}")
            count.setObjectName("clipMeta")
            block = QWidget()
            block_layout = QVBoxLayout(block)
            block_layout.setContentsMargins(0, 0, 0, 0)
            block_layout.setSpacing(load_tokens().space.sm)
            head = QHBoxLayout()
            head.addWidget(heading)
            head.addStretch(1)
            head.addWidget(count)
            grid_host = QWidget()
            grid = QGridLayout(grid_host)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(load_tokens().space.sm)
            block_layout.addLayout(head)
            block_layout.addWidget(grid_host)
            cards: list[LibraryCard] = []
            for item in members:
                card = LibraryCard(item)
                card.open_requested.connect(self.open_clip)
                card.keep_requested.connect(self._keep)
                card.download_requested.connect(self._download)
                card.rename_requested.connect(self._rename)
                card.delete_requested.connect(self._delete)
                if str(item.video) in self._kept:
                    card.mark_kept()
                self._items[str(item.video)] = item
                self._cards.append(card)
                cards.append(card)
            grid_host.setProperty("libraryCards", [id(card) for card in cards])
            block.setProperty("libraryGrid", grid)
            self._groups.append(block)
            self.list.insertWidget(self.list.count() - 1, block)
            self._fill_grid(grid, cards)
        if remaining:
            self.list.insertWidget(self.list.count() - 1, self.more)

    def _place_cards(self) -> None:
        for block in self._groups:
            grid = block.property("libraryGrid")
            if grid is None:
                continue
            cards = [card for card in self._cards if card.parent() is not None]
            group_cards = [card for card in cards if card.parentWidget() is not None and card.parentWidget().parentWidget() is block]
            self._fill_grid(grid, group_cards)

    def _fill_grid(self, grid: QGridLayout, cards: list[LibraryCard]) -> None:
        while grid.count():
            item = grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                grid.removeWidget(widget)
        columns = self._columns()
        for index, card in enumerate(cards):
            grid.addWidget(card, index // columns, index % columns)

    def _columns(self) -> int:
        tokens = load_tokens()
        width = self.scroll.viewport().width()
        if width < tokens.library.card_min_width:
            width = max(self.width() - tokens.space.lg * 2, tokens.library.card_min_width)
        card_width = max(tokens.library.card_min_width, *(card.minimumWidth() for card in self._cards) if self._cards else (tokens.library.card_min_width,))
        return max(1, width // card_width)

    def _clear_list(self) -> None:
        for card in self._cards:
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()
        for block in self._groups:
            self.list.removeWidget(block)
            block.deleteLater()
        self._groups.clear()
        self.list.removeWidget(self.more)
        self._items.clear()

    def _keep(self, key: str) -> None:
        item = self._items.get(key)
        if item is None:
            return
        self._kept.add(key)
        for card in self._cards:
            if str(card.item.video) == key:
                card.mark_kept()
        self.toast.show_message(f"Kept {item.title}.")
        self.status.setText(f"Kept {item.title}.")

    def _download(self, key: str) -> None:
        item = self._items.get(key) or self._items.get(str(Path(key)))
        if item is not None and (item.missing or not item.video.is_file()):
            self.toast.show_message("That clip file is missing.")
            self.status.setText("That clip file is missing.")
            return
        self.download_requested.emit(key)

    def _rename(self, key: str) -> None:
        item = self._items.get(key)
        if item is None:
            return
        if item.missing or not item.video.is_file():
            self.toast.show_message("This clip file is missing, so it cannot be renamed.")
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
        self._kept.discard(key)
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

    def _preview_closed(self) -> None:
        if self._all:
            matched = self.visible_items()
            shown = min(len(matched), max(self._visible, len(self._cards)))
            if shown < len(matched):
                self.status.setText(f"Showing {shown} of {len(matched)} clips in ClipForge Videos")
            else:
                noun = "clip" if len(matched) == 1 else "clips"
                self.status.setText(f"{len(matched)} {noun} in ClipForge Videos")
