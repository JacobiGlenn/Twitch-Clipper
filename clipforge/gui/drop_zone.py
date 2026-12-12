"""Drop target for a Twitch URL or video files. Disabled until a destination exists."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QLabel


class DropZone(QLabel):
    """Large target. Emits the dropped text or file paths."""

    urls_dropped = Signal(list)
    files_dropped = Signal(list)

    def __init__(self) -> None:
        super().__init__("Choose a destination folder before dropping a VOD or a file.")
        self.setAcceptDrops(False)
        self.setEnabled(False)
        self.setWordWrap(True)
        self.setMinimumHeight(140)
        self.setObjectName("dropZone")

    def set_ready(self, ready: bool) -> None:
        """Enable drops only after the destination is set."""
        self.setEnabled(ready)
        self.setAcceptDrops(ready)
        self.setText(
            "Drop a Twitch VOD link or video files."
            if ready
            else "Choose a destination folder before dropping a VOD or a file."
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self.isEnabled() and (event.mimeData().hasUrls() or event.mimeData().hasText()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        urls = []
        files = []
        for url in event.mimeData().urls():
            if url.isLocalFile():
                files.append(url.toLocalFile())
            else:
                urls.append(url.toString())
        text = event.mimeData().text().strip()
        if text.startswith("http") and text not in urls:
            urls.append(text)
        if urls:
            self.urls_dropped.emit(urls)
        if files:
            self.files_dropped.emit(files)
        event.acceptProposedAction()
