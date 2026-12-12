"""Clip editor. Preview, caption placement, zoom, trim, and re-render."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from clipforge.core.config import AppConfig
from clipforge.core.models import ClipEdit, ClipMetadata, WordToken
from clipforge.edit.captions import default_caption_placement, default_hook_placement
from clipforge.gui.feedback_panel import FeedbackPanel
from clipforge.gui.music_panel import MusicPanel
from clipforge.gui.player import PreviewPlayer


class ReviewView(QWidget):
    """Finished clips as a simple editor. Every control writes to the clip JSON."""

    rerender_requested = Signal(str)
    export_requested = Signal(str)
    back = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._current: Path | None = None
        self._metadata: ClipMetadata | None = None
        self._folder: Path | None = None
        self._dirty_words: list[WordToken] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.back_button = QPushButton("Back to progress")
        self.back_button.setObjectName("textButton")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        title = QLabel("Edit clip")
        title.setObjectName("stageTitle")
        self.rerender = QPushButton("Re-render")
        self.rerender.setObjectName("textButton")
        self.rerender.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_button = QPushButton("Export")
        self.export_button.setObjectName("primary")
        self.export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        header.addWidget(self.back_button)
        header.addStretch(1)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.rerender)
        header.addWidget(self.export_button)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.list = QListWidget()
        self.list.setMinimumWidth(200)
        self.list.setMaximumWidth(260)
        self.player = PreviewPlayer(config)
        inspector_host = QWidget()
        inspector = QVBoxLayout(inspector_host)
        inspector.setContentsMargins(0, 0, 0, 0)
        inspector.setSpacing(8)
        self.status = QLabel("Pick a clip.")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.hook_edit = QLineEdit()
        self.hook_edit.setPlaceholderText("Three word hook")
        zoom_label = QLabel("Zoom")
        zoom_label.setObjectName("hint")
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(int(round(config.editor.zoom_min * 100)), int(round(config.editor.zoom_max * 100)))
        self.zoom.setValue(int(round(config.editor.zoom_default * 100)))
        pan_label = QLabel("Pan")
        pan_label.setObjectName("hint")
        self.pan = QSlider(Qt.Orientation.Horizontal)
        self.pan.setRange(0, 100)
        self.pan.setValue(int(round(config.editor.pan_default * 100)))
        layout_label = QLabel("Layout")
        layout_label.setObjectName("hint")
        self.layout_pick = QComboBox()
        self.layout_pick.addItem("Gameplay", "blur_fill")
        self.layout_pick.addItem("Facecam + gameplay", "stack")
        self.layout_pick.addItem("Follow the action", "smart_pan")
        platforms_label = QLabel("Platforms")
        platforms_label.setObjectName("hint")
        self.platforms: dict[str, QCheckBox] = {}
        platform_box = QVBoxLayout()
        for key, preset in config.platforms.items():
            box = QCheckBox(key.replace("_", " "))
            box.setChecked(True)
            box.toggled.connect(self._platforms_changed)
            self.platforms[key] = box
            platform_box.addWidget(box)
        hint = QLabel("Drag captions or the hook on the preview. Click a word on the timeline to cut it. Drag the orange handles to trim.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        inspector.addWidget(self.status)
        inspector.addWidget(QLabel("Hook title"))
        inspector.addWidget(self.hook_edit)
        inspector.addWidget(zoom_label)
        inspector.addWidget(self.zoom)
        inspector.addWidget(pan_label)
        inspector.addWidget(self.pan)
        inspector.addWidget(layout_label)
        inspector.addWidget(self.layout_pick)
        inspector.addWidget(platforms_label)
        inspector.addLayout(platform_box)
        self.music = MusicPanel()
        inspector.addWidget(self.music)
        inspector.addWidget(hint)
        self.feedback = FeedbackPanel(config)
        inspector.addWidget(self.feedback)
        inspector.addStretch(1)
        inspector_scroll = QScrollArea()
        inspector_scroll.setWidgetResizable(True)
        inspector_scroll.setFrameShape(QFrame.Shape.NoFrame)
        inspector_scroll.setWidget(inspector_host)
        inspector_scroll.setMinimumWidth(250)
        inspector_scroll.setMaximumWidth(320)
        body.addWidget(self.list)
        body.addWidget(self.player, 1)
        body.addWidget(inspector_scroll)
        layout.addLayout(header)
        layout.addLayout(body, 1)
        self.list.currentItemChanged.connect(self._open_item)
        self.rerender.clicked.connect(self._rerender)
        self.export_button.clicked.connect(self._export)
        self.back_button.clicked.connect(self.back.emit)
        self.zoom.valueChanged.connect(self._zoom_changed)
        self.pan.valueChanged.connect(self._pan_changed)
        self.layout_pick.currentIndexChanged.connect(self._layout_changed)
        self.hook_edit.editingFinished.connect(self._hook_changed)
        self.player.canvas.placement_changed.connect(self._placement_changed)
        self.player.timeline.trimmed.connect(self._trim_changed)
        self.player.timeline.word_cut.connect(self._word_cut)
        self.player.position_changed.connect(self._sync_caption_text)

    def load_folder(self, folder: Path) -> None:
        """List rendered clip JSON files under the destination, including run folders."""
        self._folder = folder
        self.list.clear()
        if not folder.is_dir():
            return
        for path in sorted(folder.rglob("*.json")):
            if any(part.startswith("_") for part in path.parts):
                continue
            if path.name in {"run_summary.json"}:
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not payload.get("files", {}).get("mp4"):
                continue
            label = f"{payload.get('clip_id', path.stem)} · {payload.get('platform', path.parent.name)}"
            item = QListWidgetItem(str(label))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(path.name)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.status.setText("No rendered clips in this folder yet.")

    def current_path(self) -> Path | None:
        """JSON path of the open clip."""
        return self._current

    def collect_edit(self) -> ClipEdit:
        """Read the editor controls into a ClipEdit."""
        platforms = [key for key, box in self.platforms.items() if box.isChecked()]
        hook = self.hook_edit.text().strip()
        words = hook.split()
        hook_title = " ".join(words) if len(words) == 3 else None
        return ClipEdit(
            caption=self.player.canvas.caption,
            hook=self.player.canvas.hook,
            hook_title=hook_title,
            zoom=self.zoom.value() / 100,
            pan_fraction=self.pan.value() / 100,
            layout=str(self.layout_pick.currentData()),
            trim_start_s=self.player.timeline.trim_start,
            trim_end_s=self.player.timeline.trim_end,
            cut_word_indices=sorted(self.player.timeline.cut),
            platforms=platforms,
            background_music=self.music.enabled.isChecked(),
            music_level=self.music.music_gain(),
            source_audio_level=self.music.source_gain(),
        )

    def save_edit(self) -> Path | None:
        """Write caption words and the editor overrides into the clip JSON."""
        if self._current is None or self._metadata is None:
            return None
        payload = json.loads(self._current.read_text(encoding="utf-8"))
        payload["words"] = [word.model_dump() for word in (self._dirty_words or self._metadata.words)]
        edit = self.collect_edit()
        payload["edit"] = edit.model_dump()
        if edit.hook_title:
            payload["hook_title"] = edit.hook_title
        self._current.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return self._current

    def reload_current(self) -> None:
        """Reload the open clip after a re-render."""
        if self._current is None:
            return
        item = self.list.currentItem()
        self._open_item(item)

    def _open_item(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None = None) -> None:
        if current is None:
            return
        text = current.data(Qt.ItemDataRole.UserRole)
        if not text:
            return
        path = Path(str(text))
        self._current = path
        metadata = ClipMetadata.model_validate_json(path.read_text(encoding="utf-8"))
        self._metadata = metadata
        self._dirty_words = list(metadata.words)
        edit = metadata.edit or ClipEdit()
        caption = edit.caption or default_caption_placement(self.config)
        hook = edit.hook or default_hook_placement(self.config)
        caption_text = " ".join(word.text for word in metadata.words[:4]) or "Captions"
        self.player.canvas.set_placements(caption, hook, metadata.hook_title, caption_text)
        self.hook_edit.setText(metadata.hook_title)
        self.zoom.blockSignals(True)
        self.pan.blockSignals(True)
        self.layout_pick.blockSignals(True)
        self.zoom.setValue(int(round((edit.zoom or self.config.editor.zoom_default) * 100)))
        self.pan.setValue(int(round((edit.pan_fraction or self.config.editor.pan_default) * 100)))
        layout_name = edit.layout or metadata.layout or "blur_fill"
        index = max(0, self.layout_pick.findData(layout_name if layout_name in {"blur_fill", "stack", "smart_pan"} else "blur_fill"))
        self.layout_pick.setCurrentIndex(index)
        self.zoom.blockSignals(False)
        self.pan.blockSignals(False)
        self.layout_pick.blockSignals(False)
        self.player.canvas.set_zoom(self.zoom.value() / 100, self.pan.value() / 100)
        duration = metadata.clip_length_s or max((word.end for word in metadata.words), default=self.config.editor.min_trim_s)
        self.player.timeline.set_clip(metadata.words, duration, set(edit.cut_word_indices))
        if edit.trim_start_s is not None:
            self.player.timeline.trim_start = edit.trim_start_s
        if edit.trim_end_s is not None:
            self.player.timeline.trim_end = edit.trim_end_s
        mp4 = metadata.files.get("mp4")
        source = metadata.files.get("source")
        preview = mp4 if mp4 and Path(mp4).is_file() else source
        if preview and Path(preview).is_file():
            self.player.load(preview)
            self.status.setText(path.name)
        else:
            self.status.setText("The clip file is missing. Re-render after the source is available.")
        preset = self.config.platforms.get(metadata.platform)
        if preset:
            self.player.canvas.set_safe(preset.safe_top, preset.safe_bottom, preset.safe_left, preset.safe_right)
        for key, box in self.platforms.items():
            box.blockSignals(True)
            if edit.platforms:
                box.setChecked(key in edit.platforms)
            else:
                box.setChecked(True)
            box.blockSignals(False)
        self.music.enabled.setChecked(bool(edit.background_music))
        if edit.music_level is not None:
            self.music.music_level.setValue(int(round(edit.music_level * 100)))
        if edit.source_audio_level is not None:
            self.music.source_level.setValue(int(round(edit.source_audio_level * 100)))
        self.music.show_credit(metadata.music_attribution or "")
        self.feedback.load_clip(metadata, path)

    def _sync_caption_text(self, seconds: float) -> None:
        words = [word.text for word in self._dirty_words if word.start <= seconds <= word.end + self.config.captions.hold_gap_s]
        if words:
            self.player.canvas.caption_text = " ".join(words[: self.config.captions.max_words_per_chunk])
            self.player.canvas.update()

    def _zoom_changed(self, value: int) -> None:
        self.player.canvas.set_zoom(value / 100, self.pan.value() / 100)

    def _pan_changed(self, value: int) -> None:
        self.player.canvas.set_zoom(self.zoom.value() / 100, value / 100)

    def _layout_changed(self) -> None:
        layout = self.layout_pick.currentData()
        if layout == "stack":
            self.status.setText("Facecam layout applies on Re-render when a facecam rectangle is stored.")
        else:
            self.status.setText("Layout applies on Re-render.")

    def _hook_changed(self) -> None:
        words = self.hook_edit.text().split()
        if len(words) != 3:
            self.status.setText("The hook title needs exactly three words.")
            if self._metadata:
                self.hook_edit.setText(self._metadata.hook_title)
            return
        title = " ".join(words)
        self.player.canvas.hook_title = title
        self.player.canvas.update()

    def _placement_changed(self) -> None:
        self.status.setText("Caption position will apply on Re-render.")

    def _trim_changed(self, start: float, end: float) -> None:
        self.status.setText(f"Trim {start:.1f}s – {end:.1f}s. Re-render to cut the file.")

    def _word_cut(self, index: int) -> None:
        if index in self.player.timeline.cut:
            self.status.setText("Word marked to cut. Re-render to remove it.")
        else:
            self.status.setText("Word kept.")

    def _platforms_changed(self) -> None:
        if not any(box.isChecked() for box in self.platforms.values()):
            sender = self.sender()
            if isinstance(sender, QCheckBox):
                sender.blockSignals(True)
                sender.setChecked(True)
                sender.blockSignals(False)
            self.status.setText("Keep at least one platform on.")

    def _rerender(self) -> None:
        path = self.save_edit()
        if path is None:
            self.status.setText("Open a clip first.")
            return
        self.rerender_requested.emit(str(path))

    def _export(self) -> None:
        path = self.save_edit()
        if path is None:
            self.status.setText("Open a clip first.")
            return
        self.export_requested.emit(str(path))
