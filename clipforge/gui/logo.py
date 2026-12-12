"""Orange Clip mark. Times New Roman, or a metric-compatible fallback."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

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
    """Draw only the orange circle and the word Clip on a transparent canvas."""
    tokens = load_tokens()
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(tokens.color.accent))
    fill = max(0.5, min(1.0, float(tokens.logo.fill_ratio)))
    diameter = max(1.0, size * fill)
    origin = (size - diameter) / 2.0
    painter.drawEllipse(QRectF(origin, origin, diameter, diameter))
    word = tokens.logo.word
    font_px = max(8, round(diameter * 0.42))
    font = logo_font(font_px)
    metrics = QFontMetrics(font)
    while font_px > 8 and metrics.horizontalAdvance(word) > diameter * 0.78:
        font_px -= 1
        font.setPixelSize(font_px)
        metrics = QFontMetrics(font)
    painter.setFont(font)
    painter.setPen(QColor("#000000"))
    painter.drawText(QRectF(origin, origin, diameter, diameter), int(Qt.AlignmentFlag.AlignCenter), word)
    painter.end()
    return image


def logo_pixmap(size: int) -> QPixmap:
    """Pixmap of the Clip mark with a transparent canvas."""
    pixmap = QPixmap.fromImage(render_logo(size))
    pixmap.setDevicePixelRatio(1.0)
    return pixmap


def logo_icon(size: int | None = None) -> QIcon:
    """Window and Dock icon built from the transparent circle."""
    tokens = load_tokens()
    edge = size or tokens.logo.icon_px
    icon = QIcon()
    for item in (16, 32, 64, 128, 256, 512, edge):
        icon.addPixmap(logo_pixmap(item))
    return icon


def write_logo_png(path: Path, size: int) -> Path:
    """Write a PNG of the mark."""
    path.parent.mkdir(parents=True, exist_ok=True)
    render_logo(size).save(str(path), "PNG")
    return path


def brand_dir() -> Path:
    """Folder for generated app-icon files."""
    return assets_dir() / "brand"


class LogoMark(QWidget):
    """In-app Clip mark. Painted so macOS cannot put a plate behind a label pixmap."""

    def __init__(self, size: int | None = None) -> None:
        super().__init__()
        tokens = load_tokens()
        edge = size or tokens.logo.header_px
        self._edge = edge
        self.setObjectName("logoMark")
        self.setFixedSize(edge, edge)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setAccessibleName("ClipForge")
        self.setToolTip("ClipForge")

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(self.rect(), render_logo(self._edge * max(1, int(self.devicePixelRatio()))))
        painter.end()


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
