"""Load the bundled UI fonts. Caption fonts stay on Lato for burned-in text."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

from clipforge.core.paths import assets_dir
from clipforge.gui.tokens import load_tokens

DISPLAY_FAMILY = "Bebas Neue"
BODY_FAMILY = "Atkinson Hyperlegible"

_LOADED = False


def font_dir() -> Path:
    """Directory that holds UI and caption font files."""
    return assets_dir() / "fonts"


def load_ui_fonts() -> None:
    """Register Bebas Neue and Atkinson Hyperlegible with Qt."""
    global _LOADED
    if _LOADED:
        return
    folder = font_dir()
    for name in (
        "BebasNeue-Regular.ttf",
        "AtkinsonHyperlegible-Regular.ttf",
        "AtkinsonHyperlegible-Bold.ttf",
    ):
        path = folder / name
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    _LOADED = True


def body_font(size: int | None = None, bold: bool = False) -> QFont:
    """Reading font for the desktop window."""
    tokens = load_tokens()
    font = QFont(BODY_FAMILY)
    font.setPixelSize(size or tokens.type.body)
    font.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return font


def display_font(size: int | None = None) -> QFont:
    """Condensed title font."""
    tokens = load_tokens()
    font = QFont(DISPLAY_FAMILY)
    font.setPixelSize(size or tokens.type.display)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tokens.type.display_tracking_px)
    return font
