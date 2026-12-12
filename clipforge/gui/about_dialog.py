"""About ClipForge: author, handle, and version."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from clipforge import __version__
from clipforge.gui.logo import LogoMark
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import make_button


class AboutDialog(QDialog):
    """Small about sheet. Close is the end of this flow."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        tokens = load_tokens()
        self.setObjectName("aboutDialog")
        self.setWindowTitle("About ClipForge")
        self.setModal(True)
        self.setAccessibleName("About ClipForge")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.lg, tokens.space.lg, tokens.space.lg, tokens.space.lg)
        layout.setSpacing(tokens.space.md)
        head = QHBoxLayout()
        head.setSpacing(tokens.space.md)
        self.logo = LogoMark()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.version = QLabel(__version__)
        self.version.setObjectName("eyebrow")
        self.version.setAccessibleName("Version")
        self.title = QLabel("ClipForge")
        self.title.setObjectName("stageTitle")
        titles.addWidget(self.version)
        titles.addWidget(self.title)
        head.addWidget(self.logo)
        head.addLayout(titles)
        head.addStretch(1)
        self.author = QLabel("Jacobi Glenn")
        self.author.setObjectName("clipTitle")
        self.author.setAccessibleName("Author")
        self.handle = QLabel("@JacobiGlenn")
        self.handle.setObjectName("hint")
        self.handle.setAccessibleName("Handle")
        self.detail = QLabel("Local clips. Nothing is posted from this app.")
        self.detail.setObjectName("hint")
        self.detail.setWordWrap(True)
        self.close_button = make_button("Close", "primary")
        self.close_button.setAccessibleName("Close")
        self.close_button.clicked.connect(self.accept)
        layout.addLayout(head)
        layout.addWidget(self.author)
        layout.addWidget(self.handle)
        layout.addWidget(self.detail)
        layout.addWidget(self.close_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.close_button.setDefault(True)
        self.close_button.setFocus()
