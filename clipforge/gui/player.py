"""9:16 preview, play controls, and a word timeline with trim handles."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from clipforge.core.config import AppConfig
from clipforge.core.models import TextPlacement, WordToken
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import make_button

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
except Exception:  # pragma: no cover - optional backend
    QMediaPlayer = None  # type: ignore[misc, assignment]
    QVideoWidget = None  # type: ignore[misc, assignment]
    QAudioOutput = None  # type: ignore[misc, assignment]


def _color(name: str, alpha: int | None = None) -> QColor:
    """Token color. Optional alpha is 0–255."""
    color = QColor(getattr(load_tokens().color, name))
    if alpha is not None:
        color.setAlpha(alpha)
    return color


class CanvasPreview(QWidget):
    """9:16 canvas. Captions and the hook can be dragged and scaled on the picture."""

    placement_changed = Signal()

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        editor = config.editor
        self.setFixedSize(editor.preview_width, editor.preview_height)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Clip preview")
        self.video = QVideoWidget(self) if QVideoWidget is not None else QWidget(self)
        self.video.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.caption = TextPlacement(
            y_fraction=config.captions.y_fraction,
            scale=config.captions.scale,
            x_fraction=config.captions.x_fraction,
        )
        self.hook = TextPlacement(
            y_fraction=config.hook.y_fraction,
            scale=config.hook.scale,
            x_fraction=config.hook.x_fraction,
        )
        self.hook_title = config.hook.fallback
        self.caption_text = "Captions"
        self.captions_visible = True
        self.selected = "caption"
        self.zoom = config.editor.zoom_default
        self.pan = config.editor.pan_default
        self.safe = (
            config.platforms[next(iter(config.platforms))].safe_top if config.platforms else 0,
            0,
            0,
            0,
        )
        self._drag: str | None = None
        self._drag_scale = False
        self._origin = (0.0, 0.0)
        self._start = TextPlacement(y_fraction=0.5)
        self._blur: QPixmap | None = None

    def set_safe(self, top: int, bottom: int, left: int, right: int) -> None:
        """Update the platform safe rectangle in canvas pixels."""
        self.safe = (top, bottom, left, right)
        self.update()

    def set_placements(self, caption: TextPlacement, hook: TextPlacement, hook_title: str, caption_text: str) -> None:
        """Load caption and hook placement from the clip."""
        self.caption = caption
        self.hook = hook
        self.hook_title = hook_title
        self.caption_text = caption_text
        self.update()

    def set_captions_visible(self, visible: bool) -> None:
        """Show or hide the spoken caption overlay."""
        self.captions_visible = visible
        self.update()

    def set_zoom(self, zoom: float, pan: float) -> None:
        """Preview zoom and horizontal pan. Values below 1 show the blur-fill margin."""
        self.zoom = zoom
        self.pan = pan
        self._layout_video()
        self._refresh_blur()
        self.update()

    def nudge(self, dx: float, dy: float) -> None:
        """Move the selected caption or hook by a fraction of the canvas."""
        place = self.caption if self.selected == "caption" else self.hook
        updated = place.model_copy(
            update={
                "x_fraction": min(1.0, max(0.0, place.x_fraction + dx)),
                "y_fraction": min(1.0, max(0.0, place.y_fraction + dy)),
            }
        )
        if self.selected == "caption":
            self.caption = updated
        else:
            self.hook = updated
        self.update()
        self.placement_changed.emit()

    def scale_selected(self, delta: float) -> None:
        """Grow or shrink the selected caption or hook."""
        editor = self.config.editor
        place = self.caption if self.selected == "caption" else self.hook
        scale = min(editor.caption_scale_max, max(editor.caption_scale_min, place.scale + delta))
        updated = place.model_copy(update={"scale": scale})
        if self.selected == "caption":
            self.caption = updated
        else:
            self.hook = updated
        self.update()
        self.placement_changed.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._layout_video()
        super().resizeEvent(event)

    def _layout_video(self) -> None:
        width = max(1, self.width())
        height = max(1, self.height())
        zoom = self.zoom if self.zoom > 0 else self.config.editor.zoom_default
        view_w = max(1, int(round(width * zoom)))
        view_h = max(1, int(round(height * zoom)))
        x = int(round((width - view_w) * self.pan))
        y = (height - view_h) // 2
        self.video.setGeometry(x, y, view_w, view_h)

    def _refresh_blur(self) -> None:
        if self.zoom >= self.config.editor.zoom_default:
            self._blur = None
            return
        grab = self.video.grab() if hasattr(self.video, "grab") else QPixmap()
        if grab.isNull():
            self._blur = None
            return
        down = max(1, self.config.editor.blur_downscale)
        small = grab.scaled(
            max(1, self.width() // down),
            max(1, self.height() // down),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._blur = small.scaled(
            self.width(),
            self.height(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    def _box(self, place: TextPlacement, text: str, size: int) -> QRectF:
        width = max(1, self.width())
        height = max(1, self.height())
        font_px = max(10, int(round(size * place.scale * width / max(1, self.config.encode.width))))
        box_w = min(width - 8, max(48, int(len(text) * font_px * 0.55)))
        box_h = max(22, int(font_px * 1.4))
        cx = place.x_fraction * width
        cy = place.y_fraction * height
        return QRectF(cx - box_w / 2, cy - box_h / 2, box_w, box_h)

    def _caption_box(self) -> QRectF:
        style = next(iter(self.config.caption_styles.values()))
        return self._box(self.caption, self.caption_text, style.size)

    def _hook_box(self) -> QRectF:
        style = next(iter(self.config.caption_styles.values()))
        return self._box(self.hook, self.hook_title, style.size + 8)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        tokens = load_tokens()
        painter.fillRect(self.rect(), _color("bg"))
        if self.zoom < self.config.editor.zoom_default:
            if self._blur is not None and not self._blur.isNull():
                painter.drawPixmap(self.rect(), self._blur)
                painter.fillRect(self.rect(), _color("bg", tokens.color.blast_alpha * 4))
            else:
                painter.fillRect(self.rect(), _color("surface"))
                painter.setPen(QPen(_color("blast", tokens.color.blast_alpha), 2))
                step = tokens.space.lg
                height = self.height()
                x = -height
                while x < self.width() + height:
                    painter.drawLine(x, 0, x + height, height)
                    x += step
        width = max(1, self.width())
        height = max(1, self.height())
        top, bottom, left, right = self.safe
        scale_x = width / max(1, self.config.encode.width)
        scale_y = height / max(1, self.config.encode.height)
        pen = QPen(_color("accent", 90))
        pen.setWidth(1)
        painter.setPen(pen)
        painter.drawRect(
            QRectF(
                left * scale_x,
                top * scale_y,
                max(1, width - (left + right) * scale_x),
                max(1, height - (top + bottom) * scale_y),
            )
        )
        if self.captions_visible:
            self._paint_label(painter, self._caption_box(), self.caption_text, self.caption.scale, self.selected == "caption")
        self._paint_label(painter, self._hook_box(), self.hook_title, self.hook.scale, self.selected == "hook")
        if self.hasFocus():
            ring = QPen(_color("focus"), tokens.focus.ring_px)
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = tokens.focus.ring_px
            painter.drawRect(self.rect().adjusted(inset, inset, -inset, -inset))

    def _paint_label(self, painter: QPainter, box: QRectF, text: str, scale: float, selected: bool) -> None:
        tokens = load_tokens()
        painter.setPen(QPen(_color("text" if selected else "border_strong"), tokens.focus.ring_px if selected else 1))
        painter.setBrush(_color("bg", 140))
        painter.drawRoundedRect(box, tokens.radius.sm, tokens.radius.sm)
        font = QFont(self.font())
        font.setBold(True)
        font.setPixelSize(max(tokens.type.caption, int(round(tokens.type.body * scale))))
        painter.setFont(font)
        painter.setPen(_color("text"))
        painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), text)
        handle = self.config.editor.scale_handle_px
        painter.setBrush(_color("accent"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(QRectF(box.right() - handle, box.bottom() - handle, handle, handle))

    def _hit(self, pos) -> tuple[str | None, bool]:
        handle = self.config.editor.scale_handle_px
        names = []
        if self.captions_visible:
            names.append(("caption", self._caption_box()))
        names.append(("hook", self._hook_box()))
        for name, box in names:
            grip = QRectF(box.right() - handle, box.bottom() - handle, handle + 4, handle + 4)
            if grip.contains(pos):
                return name, True
            if box.contains(pos):
                return name, False
        return None, False

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.setFocus()
        name, scaling = self._hit(event.position())
        if name is None:
            return
        self.selected = name
        self._drag = name
        self._drag_scale = scaling
        self._origin = (event.position().x(), event.position().y())
        self._start = (self.caption if name == "caption" else self.hook).model_copy()
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is None:
            return
        editor = self.config.editor
        place = self.caption if self._drag == "caption" else self.hook
        if self._drag_scale:
            delta = (event.position().x() - self._origin[0] + event.position().y() - self._origin[1]) / max(1, self.height())
            scale = min(editor.caption_scale_max, max(editor.caption_scale_min, self._start.scale + delta * 2))
            updated = place.model_copy(update={"scale": scale})
        else:
            y = min(1.0, max(0.0, event.position().y() / max(1, self.height())))
            x = min(1.0, max(0.0, event.position().x() / max(1, self.width())))
            updated = place.model_copy(update={"y_fraction": y, "x_fraction": x})
        if self._drag == "caption":
            self.caption = updated
        else:
            self.hook = updated
        self.update()
        self.placement_changed.emit()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag = None
        self._drag_scale = False
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = self.config.editor.nudge_fraction
        key = event.key()
        if key == Qt.Key.Key_Left:
            self.nudge(-step, 0)
            return
        if key == Qt.Key.Key_Right:
            self.nudge(step, 0)
            return
        if key == Qt.Key.Key_Up:
            self.nudge(0, -step)
            return
        if key == Qt.Key.Key_Down:
            self.nudge(0, step)
            return
        if key in {Qt.Key.Key_Plus, Qt.Key.Key_Equal}:
            self.scale_selected(self.config.editor.scale_step)
            return
        if key in {Qt.Key.Key_Minus, Qt.Key.Key_Underscore}:
            self.scale_selected(-self.config.editor.scale_step)
            return
        super().keyPressEvent(event)


class Timeline(QWidget):
    """Word blocks, trim handles, and a playhead. Click a word to cut it."""

    seeked = Signal(float)
    trimmed = Signal(float, float)
    word_cut = Signal(int)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.setMinimumHeight(config.editor.timeline_height)
        self.setMaximumHeight(config.editor.timeline_height)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Word timeline")
        self.words: list[WordToken] = []
        self.cut: set[int] = set()
        self.duration = 1.0
        self.playhead = 0.0
        self.trim_start = 0.0
        self.trim_end = 1.0
        self._drag: str | None = None

    def set_clip(self, words: list[WordToken], duration: float, cut: set[int] | None = None) -> None:
        """Load words and the current clip length."""
        self.words = words
        self.duration = max(duration, self.config.editor.min_trim_s)
        self.cut = set(cut or [])
        self.trim_start = 0.0
        self.trim_end = self.duration
        self.playhead = 0.0
        self.update()

    def set_playhead(self, seconds: float) -> None:
        """Move the playhead."""
        self.playhead = max(0.0, min(self.duration, seconds))
        self.update()

    def set_trim(self, start: float, end: float) -> None:
        """Set trim bounds, clamped to the clip and the minimum length."""
        min_trim = self.config.editor.min_trim_s
        self.trim_start = max(0.0, min(start, self.duration - min_trim))
        self.trim_end = min(self.duration, max(end, self.trim_start + min_trim))
        self.trimmed.emit(self.trim_start, self.trim_end)
        self.update()

    def trim_in_at_playhead(self) -> None:
        """Move the in handle to the playhead."""
        self.set_trim(self.playhead, self.trim_end)

    def trim_out_at_playhead(self) -> None:
        """Move the out handle to the playhead."""
        self.set_trim(self.trim_start, self.playhead)

    def toggle_word_at_playhead(self) -> int | None:
        """Cut or restore the word under the playhead."""
        for index, word in enumerate(self.words):
            if word.start <= self.playhead <= word.end or abs(self.playhead - word.start) < 0.05:
                return self._toggle_word(index)
        return None

    def _toggle_word(self, index: int) -> int:
        if index in self.cut:
            self.cut.remove(index)
        else:
            self.cut.add(index)
        self.word_cut.emit(index)
        self.update()
        return index

    def _x(self, seconds: float) -> float:
        return (seconds / max(self.duration, 0.001)) * max(1, self.width())

    def _time(self, x: float) -> float:
        return max(0.0, min(self.duration, x / max(1, self.width()) * self.duration))

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        tokens = load_tokens()
        painter.fillRect(self.rect(), _color("surface"))
        height = self.height()
        keep = QRectF(self._x(self.trim_start), 8, max(1, self._x(self.trim_end) - self._x(self.trim_start)), height - 16)
        painter.fillRect(keep, _color("surface_raise"))
        min_px = self.config.editor.word_min_px
        for index, word in enumerate(self.words):
            x0 = self._x(word.start)
            x1 = max(x0 + min_px, self._x(word.end))
            rect = QRectF(x0, 18, x1 - x0, height - 36)
            painter.fillRect(rect, _color("danger" if index in self.cut else "border"))
            painter.setPen(_color("text"))
            painter.drawText(rect.adjusted(2, 0, -2, 0), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), word.text)
        handle_w = self.config.editor.handle_hit_px
        painter.fillRect(QRectF(self._x(self.trim_start) - handle_w / 2, 0, handle_w, height), _color("accent"))
        painter.fillRect(QRectF(self._x(self.trim_end) - handle_w / 2, 0, handle_w, height), _color("accent"))
        painter.fillRect(
            QRectF(self._x(self.playhead), 0, self.config.editor.playhead_width_px, height),
            _color("text"),
        )
        if self.hasFocus():
            painter.setPen(QPen(_color("focus"), tokens.focus.ring_px))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = tokens.focus.ring_px
            painter.drawRect(self.rect().adjusted(inset, inset, -inset, -inset))

    def _hit_handle(self, x: float) -> str | None:
        hit = self.config.editor.handle_hit_px
        if abs(x - self._x(self.trim_start)) <= hit:
            return "start"
        if abs(x - self._x(self.trim_end)) <= hit:
            return "end"
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.setFocus()
        x = event.position().x()
        handle = self._hit_handle(x)
        if handle:
            self._drag = handle
            return
        seconds = self._time(x)
        for index, word in enumerate(self.words):
            if word.start <= seconds <= word.end or abs(seconds - word.start) < 0.05:
                self._toggle_word(index)
                return
        self.seeked.emit(seconds)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is None:
            return
        seconds = self._time(event.position().x())
        min_trim = self.config.editor.min_trim_s
        if self._drag == "start":
            self.trim_start = min(seconds, self.trim_end - min_trim)
        else:
            self.trim_end = max(seconds, self.trim_start + min_trim)
        self.trim_start = max(0.0, self.trim_start)
        self.trim_end = min(self.duration, self.trim_end)
        self.trimmed.emit(self.trim_start, self.trim_end)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = self.config.editor.trim_step_s
        key = event.key()
        if key == Qt.Key.Key_I or (key == Qt.Key.Key_BracketLeft):
            self.trim_in_at_playhead()
            return
        if key == Qt.Key.Key_O or (key == Qt.Key.Key_BracketRight):
            self.trim_out_at_playhead()
            return
        if key == Qt.Key.Key_Left:
            self.seeked.emit(max(0.0, self.playhead - step))
            return
        if key == Qt.Key.Key_Right:
            self.seeked.emit(min(self.duration, self.playhead + step))
            return
        if key in {Qt.Key.Key_X, Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.toggle_word_at_playhead()
            return
        super().keyPressEvent(event)


class PreviewPlayer(QWidget):
    """Play, pause, scrub, zoomed 9:16 canvas, and the word timeline."""

    position_changed = Signal(float)
    media_ready = Signal()
    media_failed = Signal(str)
    audio_changed = Signal(bool)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        tokens = load_tokens()
        layout.setSpacing(tokens.space.xs)
        self.canvas = CanvasPreview(config)
        self.play = make_button("Play", "secondary")
        self.play.setAccessibleName("Play")
        self.clock = QLabel("0:00")
        self.clock.setObjectName("hint")
        self.scrub = QSlider(Qt.Orientation.Horizontal)
        self.scrub.setRange(0, 1000)
        self.scrub.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.scrub.setAccessibleName("Scrub")
        row = QHBoxLayout()
        row.addWidget(self.play)
        row.addWidget(self.scrub, 1)
        row.addWidget(self.clock)
        self.timeline = Timeline(config)
        layout.addWidget(self.canvas, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addLayout(row)
        layout.addWidget(self.timeline)
        self.play.clicked.connect(self.toggle)
        self.scrub.sliderMoved.connect(self._scrub)
        self.scrub.sliderPressed.connect(self._scrub_start)
        self.scrub.sliderReleased.connect(self._scrub_end)
        self.timeline.seeked.connect(self._seek_with_sound)
        self._duration_ms = 0
        self._playing = False
        self._scrubbing = False
        self._resume_after_scrub = False
        self._preview_burst = False
        self._source = ""
        self.has_audio = True
        if QVideoWidget is not None and QMediaPlayer is not None:
            self.player = QMediaPlayer()
            self.audio = QAudioOutput()
            self.audio.setVolume(1.0)
            self.audio.setMuted(False)
            self.player.setAudioOutput(self.audio)
            self.player.setVideoOutput(self.canvas.video)
            self.player.positionChanged.connect(self._on_position)
            self.player.durationChanged.connect(self._on_duration)
            self.player.playbackStateChanged.connect(self._on_state)
            self.player.mediaStatusChanged.connect(self._on_media)
            self.player.errorOccurred.connect(self._on_error)
        else:
            self.player = None

    def toggle(self) -> None:
        """Play or pause the current file."""
        if self.player is None or not self._source:
            return
        if self._playing:
            self.player.pause()
        else:
            self.player.play()

    def seek(self, seconds: float) -> None:
        """Jump to a time in the preview."""
        if self.player is None:
            self.timeline.set_playhead(seconds)
            return
        self.player.setPosition(int(seconds * 1000))

    def _seek_with_sound(self, seconds: float) -> None:
        """Seek and play a short burst so the jump is audible."""
        self.seek(seconds)
        if self.player is None or self._playing or self._scrubbing:
            return
        self._preview_burst = True
        self.player.play()
        QTimer.singleShot(self.config.editor.scrub_burst_ms, self._pause_after_preview)

    def _pause_after_preview(self) -> None:
        if self.player is None or self._scrubbing or not self._preview_burst:
            return
        self._preview_burst = False
        self.player.pause()

    def _scrub_start(self) -> None:
        """Start playback for the drag so scrubbing is audible."""
        self._scrubbing = True
        self._resume_after_scrub = self._playing
        if self.player is not None and not self._playing:
            self.player.play()

    def _scrub_end(self) -> None:
        """Stop the scrub preview unless the clip was already playing."""
        self._scrubbing = False
        if self.player is not None and not self._resume_after_scrub:
            self.player.pause()
        self._resume_after_scrub = False

    def load(self, path: str) -> None:
        """Open a local file. Does not autoplay, so the editor stays still until Play."""
        self._source = path
        self.has_audio = True
        if self.player is None:
            self.media_ready.emit()
            return
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.pause()
        self.play.setText("Play")
        self.play.setAccessibleName("Play")
        self._playing = False

    def clear(self) -> None:
        """Stop the preview and forget the current file."""
        self._source = ""
        self._duration_ms = 0
        self._playing = False
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        self.play.setText("Play")
        self.play.setAccessibleName("Play")

    def _scrub(self, value: int) -> None:
        if self._duration_ms <= 0:
            return
        self.seek(value / 1000 * (self._duration_ms / 1000))
        if self.player is not None and self._scrubbing and self.player.playbackState() != self.player.PlaybackState.PlayingState:
            self.player.play()

    def _on_duration(self, duration: int) -> None:
        self._duration_ms = max(0, duration)
        if self._duration_ms > 0:
            self._publish_audio()
            self.media_ready.emit()

    def _on_media(self, status) -> None:
        if self.player is None:
            return
        loaded = {
            self.player.MediaStatus.LoadedMedia,
            self.player.MediaStatus.BufferedMedia,
            self.player.MediaStatus.BufferingMedia,
        }
        if status in loaded:
            self._publish_audio()
            self.media_ready.emit()
        if status == self.player.MediaStatus.InvalidMedia:
            self.media_failed.emit("This clip file could not be opened. Re-render it, or go back.")

    def _on_error(self, _error, message: str = "") -> None:
        detail = message or "This clip file could not be opened. Re-render it, or go back."
        self.media_failed.emit(detail)

    def _publish_audio(self) -> None:
        if self.player is None:
            return
        has_audio = True
        if hasattr(self.player, "hasAudio"):
            has_audio = bool(self.player.hasAudio())
        if has_audio != self.has_audio:
            self.has_audio = has_audio
            self.audio_changed.emit(has_audio)
        else:
            self.has_audio = has_audio
            self.audio_changed.emit(has_audio)

    def _on_position(self, position: int) -> None:
        seconds = position / 1000
        if self._duration_ms > 0 and not self.scrub.isSliderDown():
            self.scrub.setValue(int(position / self._duration_ms * 1000))
        minutes, secs = divmod(int(seconds), 60)
        self.clock.setText(f"{minutes}:{secs:02d}")
        self.timeline.set_playhead(seconds)
        self.canvas._refresh_blur()
        self.position_changed.emit(seconds)

    def _on_state(self, state) -> None:
        playing = False
        if self.player is not None:
            playing = state == self.player.PlaybackState.PlayingState
        self._playing = playing
        label = "Pause" if playing else "Play"
        self.play.setText(label)
        self.play.setAccessibleName(label)
        from clipforge.gui.widgets import fit_labeled_button

        fit_labeled_button(self.play)
