"""Orange Clip mark. Times New Roman, or a metric-compatible fallback."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QLabel

from clipforge.core.paths import assets_dir
from clipforge.gui.tokens import load_tokens


def logo_font(pixel_size: int) -> QFont:
    """Times New Roman when the system has it, otherwise a metric-compatible serif."""
    tokens = load_tokens()
    families = [tokens.logo.font_family, *tokens.logo.fallback_families]
    available = set(QFontDatabase.families())
    chosen = next((name for name in families if name in available), families[-1])
    font = QFont(chosen)
    font.setPixelSize(pixel_size)
    font.setWeight(QFont.Weight.Normal)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def render_logo(size: int) -> QImage:
    """Draw the orange circle and the word Clip, centered, at `size` pixels."""
    tokens = load_tokens()
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(tokens.color.accent))
    inset = max(1, round(size * 0.02))
    painter.drawEllipse(inset, inset, size - inset * 2, size - inset * 2)
    word = tokens.logo.word
    font_px = max(8, round(size * 0.42))
    font = logo_font(font_px)
    metrics = QFontMetrics(font)
    while font_px > 8 and metrics.horizontalAdvance(word) > size * 0.72:
        font_px -= 1
        font.setPixelSize(font_px)
        metrics = QFontMetrics(font)
    painter.setFont(font)
    painter.setPen(QColor("#000000"))
    painter.drawText(QRectF(0, 0, size, size), int(Qt.AlignmentFlag.AlignCenter), word)
    painter.end()
    return image


def logo_pixmap(size: int) -> QPixmap:
    """Pixmap of the Clip mark."""
    return QPixmap.fromImage(render_logo(size))


def write_logo_png(path: Path, size: int) -> Path:
    """Write a PNG of the mark."""
    path.parent.mkdir(parents=True, exist_ok=True)
    render_logo(size).save(str(path), "PNG")
    return path


def brand_dir() -> Path:
    """Folder for generated app-icon files."""
    return assets_dir() / "brand"


class LogoMark(QLabel):
    """In-app Clip mark."""

    def __init__(self, size: int | None = None) -> None:
        super().__init__()
        tokens = load_tokens()
        edge = size or tokens.logo.header_px
        self.setObjectName("logoMark")
        self.setFixedSize(edge, edge)
        self.setPixmap(logo_pixmap(edge))
        self.setAccessibleName("ClipForge")
        self.setToolTip("ClipForge")


def write_app_icon() -> Path:
    """Write the PNG mark and, on macOS, the .icns used by the app build."""
    import shutil
    import subprocess

    tokens = load_tokens()
    folder = brand_dir()
    folder.mkdir(parents=True, exist_ok=True)
    png = write_logo_png(folder / "clipforge-logo.png", tokens.logo.icon_px)
    iconset = folder / "ClipForge.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir()
    for size in (16, 32, 64, 128, 256, 512, 1024):
        write_logo_png(iconset / f"icon_{size}x{size}.png", size)
        if size <= 512:
            write_logo_png(iconset / f"icon_{size}x{size}@2x.png", size * 2)
    icns = folder / "ClipForge.icns"
    if shutil.which("iconutil"):
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)], check=True)
    shutil.rmtree(iconset, ignore_errors=True)
    return png


if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    write_app_icon()

