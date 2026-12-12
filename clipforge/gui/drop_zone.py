"""One start box: paste a Twitch link or drop a video. Disabled until a destination exists."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QVBoxLayout

from clipforge.gui.tokens import load_tokens


class DropZone(QFrame):
    """Single target for a pasted or dropped source. The link field lives inside the box."""

    urls_dropped = Signal(list)
    files_dropped = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        tokens = load_tokens()
        self.setObjectName("dropZone")
        self.setAcceptDrops(False)
        self.setEnabled(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.sm)
        self.prompt = QLabel("Paste a Twitch link or drop a video here.")
        self.prompt.setObjectName("hint")
        self.prompt.setWordWrap(True)
        self.field = QLineEdit()
        self.field.setObjectName("linkInput")
        self.field.setPlaceholderText("https://www.twitch.tv/videos/123456789")
        self.field.setClearButtonEnabled(True)
        self.field.setAccessibleName("Twitch link or video path")
        layout.addWidget(self.prompt)
        layout.addWidget(self.field)
        self.setMinimumHeight(tokens.hit.min_px + tokens.space.xxl)

    def setText(self, text: str) -> None:
        """Keep the old DropZone label API pointed at the prompt."""
        self.prompt.setText(text)

    def text(self) -> str:
        """Prompt copy."""
        return self.prompt.text()

    def set_ready(self, ready: bool) -> None:
        """Enable drops only after the destination is set."""
        self.setEnabled(ready)
        self.setAcceptDrops(ready)
        self.field.setEnabled(ready)
        self.prompt.setText(
            "Paste a Twitch link or drop a video here." if ready else "Choose a folder, then paste a link or drop a video."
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
        from clipforge.ingest.urlparse import looks_like_twitch_url

        if (text.startswith("http") or looks_like_twitch_url(text)) and text not in urls:
            urls.append(text)
        if urls:
            self.urls_dropped.emit(urls)
        if files:
            self.files_dropped.emit(files)
        event.acceptProposedAction()
