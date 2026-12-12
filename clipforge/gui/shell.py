"""Top chrome: logo, version, ClipForge, and the three tabs."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from clipforge import __version__
from clipforge.gui.logo import LogoMark
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import TabBar


class AppHeader(QWidget):
    """Version eyebrow, logo, and ClipForge title."""

    def __init__(self) -> None:
        super().__init__()
        tokens = load_tokens()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(tokens.space.lg, tokens.space.md, tokens.space.lg, tokens.space.xs)
        layout.setSpacing(tokens.space.md)
        self.logo = LogoMark()
        text = QVBoxLayout()
        text.setSpacing(0)
        self.version_eyebrow = QLabel(__version__)
        self.version_eyebrow.setObjectName("eyebrow")
        self.title = QLabel("ClipForge")
        self.title.setObjectName("hero")
        text.addWidget(self.version_eyebrow)
        text.addWidget(self.title)
        layout.addWidget(self.logo)
        layout.addLayout(text)
        layout.addStretch(1)


class AppShell(QWidget):
    """Header plus tab bar. The window owns the page stack."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.header = AppHeader()
        self.tabs = TabBar()
        layout.addWidget(self.header)
        layout.addWidget(self.tabs)
