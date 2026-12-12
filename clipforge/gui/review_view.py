"""Clip editor. Preview, caption placement, zoom, trim, and re-render."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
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
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import Card, EmptyState, StatusChip, ToastBar, fit_labeled_button, make_button


class ReviewView(QWidget):
    """Finished clips as a simple editor. Every control writes to the clip JSON."""

    rerender_requested = Signal(str)
    export_requested = Signal(str)
    back = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        tokens = load_tokens()
        self._current: Path | None = None
        self._metadata: ClipMetadata | None = None
        self._folder: Path | None = None
        self._dirty_words: list[WordToken] = []
        self._dirty = False
        self._loading_clip = False
        self._applying = False
        self._media_missing = False
        self._leave_answer: str | None = None
        self.platforms: dict[str, QCheckBox] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.lg, tokens.space.md, tokens.space.lg, tokens.space.md)
        layout.setSpacing(tokens.space.sm)
        header = QHBoxLayout()
        header.setSpacing(tokens.space.sm)
        self.back_button = make_button("Back", "secondary")
        self.back_button.setAccessibleName("Back")
        self.back_button.setToolTip("Back to the screen that opened this clip")
        title = QLabel("Edit clip")
        title.setObjectName("stageTitle")
        self.status_chip = StatusChip("Idle")
        self.status = QLabel("Pick a clip.")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.save_button = make_button("Save", "primary")
        self.save_button.setAccessibleName("Save")
        self.rerender = make_button("Re-render", "secondary")
        self.rerender.setAccessibleName("Re-render")
        self.export_button = make_button("Export", "secondary")
        self.export_button.setAccessibleName("Export")
        header.addWidget(self.back_button)
        header.addWidget(title)
        header.addWidget(self.status_chip)
        header.addWidget(self.status, 1)
        header.addWidget(self.save_button)
        header.addWidget(self.rerender)
        header.addWidget(self.export_button)
        body = QHBoxLayout()
        body.setSpacing(tokens.space.md)
        rail = QVBoxLayout()
        rail.setSpacing(tokens.space.xs)
        rail_host = QWidget()
        rail_host.setObjectName("toolRail")
        rail_host.setLayout(rail)
        self.play_tool = make_button("Play", "secondary")
        self.captions = QCheckBox("Subtitles")
        self.captions.setObjectName("captionsToggle")
        self.captions.setChecked(True)
        self.captions.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.captions.setToolTip("Show or hide spoken captions on the preview")
        self.trim_in_button = make_button("Trim in", "secondary")
        self.trim_out_button = make_button("Trim out", "secondary")
        self.cut_word_button = make_button("Cut word", "secondary")
        self.trim_in_button.setToolTip("Set the start of the clip to the playhead")
        self.trim_out_button.setToolTip("Set the end of the clip to the playhead")
        self.cut_word_button.setToolTip("Cut or restore the word under the playhead")
        for button in (self.play_tool, self.trim_in_button, self.trim_out_button, self.cut_word_button):
            rail.addWidget(button)
        rail.addWidget(self.captions)
        rail.addStretch(1)
        self.list = QListWidget()
        self.list.setMinimumWidth(tokens.space.xxl * 4)
        self.list.setMaximumWidth(tokens.space.xxl * 5)
        self.list.setAccessibleName("Clips")
        self.player = PreviewPlayer(config)
        inspector_host = QWidget()
        inspector = QVBoxLayout(inspector_host)
        inspector.setContentsMargins(0, 0, 0, 0)
        inspector.setSpacing(tokens.space.sm)
        look = Card()
        look_layout = QVBoxLayout(look)
        look_title = QLabel("Look")
        look_title.setObjectName("clipTitle")
        self.hook_edit = QLineEdit()
        self.hook_edit.setPlaceholderText("Three word hook")
        self.hook_edit.setAccessibleName("Hook title")
        zoom_label = QLabel("Zoom")
        zoom_label.setObjectName("hint")
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(int(round(config.editor.zoom_min * 100)), int(round(config.editor.zoom_max * 100)))
        self.zoom.setValue(int(round(config.editor.zoom_default * 100)))
        self.zoom.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.zoom.setAccessibleName("Zoom")
        self.zoom_value = QLabel("")
        self.zoom_value.setObjectName("hint")
        pan_label = QLabel("Pan")
        pan_label.setObjectName("hint")
        self.pan = QSlider(Qt.Orientation.Horizontal)
        self.pan.setRange(0, 100)
        self.pan.setValue(int(round(config.editor.pan_default * 100)))
        self.pan.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.pan.setAccessibleName("Pan")
        self.pan_value = QLabel("")
        self.pan_value.setObjectName("hint")
        layout_label = QLabel("Layout")
        layout_label.setObjectName("hint")
        self.layout_pick = QComboBox()
        self.layout_pick.addItem("Gameplay", "blur_fill")
        self.layout_pick.addItem("Facecam + gameplay", "stack")
        self.layout_pick.addItem("Follow the action", "smart_pan")
        self.layout_pick.setAccessibleName("Layout")
        hint = QLabel("Drag captions or the hook. Arrow keys nudge the selected text. Space plays. I and O trim.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        look_layout.addWidget(look_title)
        look_layout.addWidget(QLabel("Hook title"))
        look_layout.addWidget(self.hook_edit)
        look_layout.addWidget(zoom_label)
        look_layout.addWidget(self.zoom)
        look_layout.addWidget(self.zoom_value)
        look_layout.addWidget(pan_label)
        look_layout.addWidget(self.pan)
        look_layout.addWidget(self.pan_value)
        look_layout.addWidget(layout_label)
        look_layout.addWidget(self.layout_pick)
        look_layout.addWidget(hint)
        sound = Card()
        sound_layout = QVBoxLayout(sound)
        sound_title = QLabel("Sound")
        sound_title.setObjectName("clipTitle")
        self.audio_note = QLabel("")
        self.audio_note.setObjectName("hint")
        self.audio_note.setWordWrap(True)
        self.audio_note.hide()
        self.music = MusicPanel()
        sound_layout.addWidget(sound_title)
        sound_layout.addWidget(self.audio_note)
        sound_layout.addWidget(self.music)
        rating = Card()
        rating_layout = QVBoxLayout(rating)
        rating_title = QLabel("Rating")
        rating_title.setObjectName("clipTitle")
        self.feedback = FeedbackPanel(config)
        for star in self.feedback.stars:
            star.setFixedWidth(tokens.hit.min_px)
            star.setMinimumHeight(tokens.hit.min_px)
        rating_layout.addWidget(rating_title)
        rating_layout.addWidget(self.feedback)
        inspector.addWidget(look)
        inspector.addWidget(sound)
        inspector.addWidget(rating)
        inspector.addStretch(1)
        inspector_scroll = QScrollArea()
        inspector_scroll.setWidgetResizable(True)
        inspector_scroll.setFrameShape(QFrame.Shape.NoFrame)
        inspector_scroll.setWidget(inspector_host)
        inspector_scroll.setMinimumWidth(tokens.space.xxl * 5)
        inspector_scroll.setMaximumWidth(tokens.space.xxl * 7)
        self.empty = EmptyState("No clip open", "Open a clip from the list, or go back.")
        self.empty.action.clicked.connect(self._request_back)
        self.preview_stack = QWidget()
        preview_layout = QVBoxLayout(self.preview_stack)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addWidget(self.player, 1)
        preview_layout.addWidget(self.empty, 1)
        self.empty.hide()
        body.addWidget(rail_host)
        body.addWidget(self.list)
        body.addWidget(self.preview_stack, 1)
        body.addWidget(inspector_scroll)
        self.toast = ToastBar()
        layout.addLayout(header)
        layout.addLayout(body, 1)
        layout.addWidget(self.toast)
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.timeout.connect(self._load_timed_out)
        self.list.currentItemChanged.connect(self._open_item)
        self.save_button.clicked.connect(self._save)
        self.rerender.clicked.connect(self._rerender)
        self.export_button.clicked.connect(self._export)
        self.back_button.clicked.connect(self._request_back)
        self.play_tool.clicked.connect(self.player.toggle)
        self.trim_in_button.clicked.connect(self._trim_in)
        self.trim_out_button.clicked.connect(self._trim_out)
        self.cut_word_button.clicked.connect(self._cut_word)
        self.captions.toggled.connect(self._captions_toggled)
        self.zoom.valueChanged.connect(self._zoom_changed)
        self.pan.valueChanged.connect(self._pan_changed)
        self.layout_pick.currentIndexChanged.connect(self._layout_changed)
        self.hook_edit.textChanged.connect(self._mark_dirty)
        self.hook_edit.editingFinished.connect(self._hook_changed)
        self.player.canvas.placement_changed.connect(self._placement_changed)
        self.player.timeline.trimmed.connect(self._trim_changed)
        self.player.timeline.word_cut.connect(self._word_cut)
        self.player.position_changed.connect(self._sync_caption_text)
        self.player.media_ready.connect(self._media_ready)
        self.player.media_failed.connect(self._media_failed)
        self.player.audio_changed.connect(self._audio_changed)
        self.player.play.clicked.connect(self._sync_play_tool)
        self.music.enabled.toggled.connect(self._mark_dirty)
        self.music.music_level.valueChanged.connect(self._mark_dirty)
        self.music.source_level.valueChanged.connect(self._mark_dirty)
        self._bind_shortcuts()
        self._refresh_values()
        self._set_actions_enabled(False)
        self._show_empty("No clip open", "Open a finished clip from the list, or go back.", "Back")
        self._set_chip("idle", "Idle")

    def load_folder(self, folder: Path) -> None:
        """List rendered clip JSON files under the destination, including run folders."""
        self._folder = folder
        self._loading_clip = True
        self._set_chip("running", "Loading")
        self.status.setText("Loading clips…")
        self.list.blockSignals(True)
        self.list.clear()
        self.list.blockSignals(False)
        if not folder.is_dir():
            self._loading_clip = False
            self._current = None
            self._metadata = None
            self._set_actions_enabled(False)
            self._show_empty("Folder missing", "That clip folder is not on disk. Go back and open the run again.", "Back")
            self._set_chip("failed", "Failed")
            self.status.setText("That clip folder is not on disk.")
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
            label = str(payload.get("hook_title") or payload.get("clip_id") or path.stem)
            item = QListWidgetItem(str(label))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(label))
            self.list.addItem(item)
        self._loading_clip = False
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self._current = None
            self._metadata = None
            self._set_actions_enabled(False)
            self._show_empty("No clips yet", "No rendered clips in this folder yet. Go back and wait for a run to finish.", "Back")
            self._set_chip("idle", "Idle")
            self.status.setText("No rendered clips in this folder yet.")

    def current_path(self) -> Path | None:
        """JSON path of the open clip."""
        return self._current

    def is_dirty(self) -> bool:
        """True when the open clip has unsaved editor changes."""
        return self._dirty

    def collect_edit(self) -> ClipEdit:
        """Read the editor controls into a ClipEdit."""
        if self._metadata is not None:
            platforms = [self._metadata.platform]
        else:
            platforms = []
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
        dumped = edit.model_dump()
        dumped["captions_enabled"] = self.captions.isChecked()
        payload["edit"] = dumped
        payload["captions_enabled"] = self.captions.isChecked()
        if edit.hook_title:
            payload["hook_title"] = edit.hook_title
        self._current.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        self._dirty = False
        self.save_button.setEnabled(False)
        self._set_chip("done", "Saved")
        self.status.setText("Saved.")
        self.toast.show_message("Saved.")
        return self._current

    def reload_current(self) -> None:
        """Reload the open clip after a re-render."""
        if self._current is None:
            return
        item = self.list.currentItem()
        self._open_item(item)

    def confirm_leave(self) -> bool:
        """Ask before leaving unsaved edits. True means the caller may leave."""
        if not self._dirty:
            return True
        answer = self._leave_answer
        if answer is None:
            box = QMessageBox(self)
            box.setWindowTitle("Unsaved changes")
            box.setText("This clip has unsaved changes.")
            box.setInformativeText("Save them before you leave?")
            save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(save)
            box.exec()
            clicked = box.clickedButton()
            if clicked is save:
                answer = "save"
            elif clicked is cancel or clicked is None:
                answer = "cancel"
            else:
                answer = "discard"
        if answer == "cancel":
            return False
        if answer == "save":
            return self.save_edit() is not None
        self._dirty = False
        return True

    def _bind_shortcuts(self) -> None:
        context = Qt.ShortcutContext.WidgetWithChildrenShortcut
        play = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        play.setContext(context)
        play.activated.connect(self._shortcut_play)
        save = QShortcut(QKeySequence.StandardKey.Save, self)
        save.setContext(context)
        save.activated.connect(self._save)
        trim_in = QShortcut(QKeySequence(Qt.Key.Key_I), self)
        trim_in.setContext(context)
        trim_in.activated.connect(lambda: self._shortcut_action(self._trim_in))
        trim_out = QShortcut(QKeySequence(Qt.Key.Key_O), self)
        trim_out.setContext(context)
        trim_out.activated.connect(lambda: self._shortcut_action(self._trim_out))
        cut = QShortcut(QKeySequence(Qt.Key.Key_X), self)
        cut.setContext(context)
        cut.activated.connect(lambda: self._shortcut_action(self._cut_word))
        back = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        back.setContext(context)
        back.activated.connect(self._request_back)

    def _open_item(self, current: QListWidgetItem | None, previous: QListWidgetItem | None = None) -> None:
        if current is None:
            return
        if self._dirty and previous is not None and not self._loading_clip:
            if not self.confirm_leave():
                self.list.blockSignals(True)
                self.list.setCurrentItem(previous)
                self.list.blockSignals(False)
                return
        text = current.data(Qt.ItemDataRole.UserRole)
        if not text:
            return
        path = Path(str(text))
        self._current = path
        self._loading_clip = True
        self._applying = True
        self._set_chip("running", "Loading")
        self.status.setText("Opening clip…")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            metadata = ClipMetadata.model_validate(raw)
        except (OSError, json.JSONDecodeError, ValueError):
            self._loading_clip = False
            self._applying = False
            self._metadata = None
            self._set_actions_enabled(False)
            self._show_empty("Clip file unreadable", "This clip JSON could not be read. Go back and open another clip.", "Back")
            self._set_chip("failed", "Failed")
            self.status.setText("This clip JSON could not be read.")
            return
        self._metadata = metadata
        self._dirty_words = list(metadata.words)
        edit = metadata.edit or ClipEdit()
        caption = edit.caption or default_caption_placement(self.config)
        hook = edit.hook or default_hook_placement(self.config)
        caption_text = " ".join(word.text for word in metadata.words[:4]) or "Captions"
        self.player.canvas.set_placements(caption, hook, metadata.hook_title, caption_text)
        captions_on = bool(metadata.captions_enabled)
        edit_raw = raw.get("edit") if isinstance(raw.get("edit"), dict) else {}
        if "captions_enabled" in edit_raw:
            captions_on = bool(edit_raw.get("captions_enabled"))
        elif "captions_enabled" in raw:
            captions_on = bool(raw.get("captions_enabled"))
        self.captions.blockSignals(True)
        self.captions.setChecked(captions_on)
        self.captions.blockSignals(False)
        self.player.canvas.set_captions_visible(captions_on)
        self.hook_edit.blockSignals(True)
        self.hook_edit.setText(metadata.hook_title)
        self.hook_edit.blockSignals(False)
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
        self._media_missing = not (preview and Path(str(preview)).is_file())
        self.music.enabled.blockSignals(True)
        self.music.music_level.blockSignals(True)
        self.music.source_level.blockSignals(True)
        self.music.enabled.setChecked(bool(edit.background_music))
        if edit.music_level is not None:
            self.music.music_level.setValue(int(round(edit.music_level * 100)))
        if edit.source_audio_level is not None:
            self.music.source_level.setValue(int(round(edit.source_audio_level * 100)))
        self.music.enabled.blockSignals(False)
        self.music.music_level.blockSignals(False)
        self.music.source_level.blockSignals(False)
        self.music.show_credit(metadata.music_attribution or "")
        self.feedback.load_clip(metadata, path)
        self._refresh_values()
        self._dirty = False
        self.save_button.setEnabled(False)
        self._applying = False
        if self._media_missing:
            self.player.clear()
            self._loading_clip = False
            self._set_actions_enabled(True)
            self.player.play.setEnabled(False)
            self.play_tool.setEnabled(False)
            self.export_button.setEnabled(False)
            self._show_empty(
                "Clip file missing",
                "The video for this clip is not on disk. Re-render it if the source is still available, or go back.",
                "Back",
            )
            self._set_chip("failed", "Failed")
            self.status.setText("The clip file is missing. Re-render after the source is available.")
            return
        self._hide_empty()
        self._set_actions_enabled(True)
        self.save_button.setEnabled(False)
        self.player.load(str(preview))
        self._load_timer.start(self.config.editor.load_timeout_ms)

    def _sync_caption_text(self, seconds: float) -> None:
        words = [word.text for word in self._dirty_words if word.start <= seconds <= word.end + self.config.captions.hold_gap_s]
        if words:
            self.player.canvas.caption_text = " ".join(words[: self.config.captions.max_words_per_chunk])
            self.player.canvas.update()

    def _zoom_changed(self, value: int) -> None:
        self.player.canvas.set_zoom(value / 100, self.pan.value() / 100)
        self._refresh_values()
        self._mark_dirty()

    def _pan_changed(self, value: int) -> None:
        self.player.canvas.set_zoom(self.zoom.value() / 100, value / 100)
        self._refresh_values()
        self._mark_dirty()

    def _layout_changed(self) -> None:
        layout = self.layout_pick.currentData()
        if layout == "stack":
            self.status.setText("Facecam layout applies on Re-render when a facecam rectangle is stored.")
        else:
            self.status.setText("Layout applies on Re-render.")
        self._mark_dirty()

    def _hook_changed(self) -> None:
        words = self.hook_edit.text().split()
        if len(words) != 3:
            self.status.setText("The hook title needs exactly three words.")
            if self._metadata:
                self.hook_edit.blockSignals(True)
                self.hook_edit.setText(self._metadata.hook_title)
                self.hook_edit.blockSignals(False)
            return
        title = " ".join(words)
        self.player.canvas.hook_title = title
        self.player.canvas.update()

    def _placement_changed(self) -> None:
        self.status.setText("Caption position will apply on Re-render.")
        self._mark_dirty()

    def _trim_changed(self, start: float, end: float) -> None:
        self.status.setText(f"Trim {start:.1f}s – {end:.1f}s. Re-render to cut the file.")
        self._mark_dirty()

    def _word_cut(self, index: int) -> None:
        if index in self.player.timeline.cut:
            self.status.setText("Word marked to cut. Re-render to remove it.")
        else:
            self.status.setText("Word kept.")
        self._mark_dirty()

    def _captions_toggled(self, on: bool) -> None:
        self.player.canvas.set_captions_visible(on)
        self.status.setText("Subtitles on." if on else "Subtitles off. Re-render to burn that into the file.")
        self._mark_dirty()

    def _trim_in(self) -> None:
        if self._current is None:
            return
        self.player.timeline.trim_in_at_playhead()

    def _trim_out(self) -> None:
        if self._current is None:
            return
        self.player.timeline.trim_out_at_playhead()

    def _cut_word(self) -> None:
        if self._current is None:
            return
        if self.player.timeline.toggle_word_at_playhead() is None:
            self.status.setText("Move the playhead onto a word, then cut it.")

    def _typing(self) -> bool:
        focus = self.focusWidget()
        return isinstance(focus, QLineEdit)

    def _shortcut_play(self) -> None:
        if self._typing():
            return
        self.player.toggle()

    def _shortcut_action(self, action) -> None:
        if self._typing():
            return
        action()

    def _save(self) -> None:
        path = self.save_edit()
        if path is None:
            self.status.setText("Open a clip first.")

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

    def _request_back(self) -> None:
        if not self.confirm_leave():
            return
        self.back.emit()

    def _mark_dirty(self, *_args) -> None:
        if self._applying or self._current is None:
            return
        self._dirty = True
        self.save_button.setEnabled(True)
        if self.status_chip.text() != "Loading":
            self._set_chip("idle", "Unsaved")

    def _media_ready(self) -> None:
        if self._media_missing or self._current is None:
            return
        self._load_timer.stop()
        self._loading_clip = False
        if not self._dirty:
            self._set_chip("done", "Ready")
            self.status.setText(self._metadata.hook_title if self._metadata else "Ready.")
        self._sync_play_tool()

    def _media_failed(self, message: str) -> None:
        if self._media_missing or self._current is None:
            return
        self._load_timer.stop()
        self._loading_clip = False
        self._set_chip("failed", "Failed")
        self.status.setText(message)
        self.toast.show_message(message)

    def _load_timed_out(self) -> None:
        if not self._loading_clip or self._media_missing:
            return
        self._loading_clip = False
        if self.player._duration_ms > 0:
            self._media_ready()
            return
        self._set_chip("done", "Ready")
        if self._metadata:
            self.status.setText(self._metadata.hook_title)

    def _audio_changed(self, has_audio: bool) -> None:
        if has_audio:
            self.audio_note.hide()
            return
        self.audio_note.setText("This clip has no audio. Play still shows the picture, and scrubbing will be silent.")
        self.audio_note.show()
        self.status.setText("This clip has no audio.")

    def _sync_play_tool(self) -> None:
        label = self.player.play.text() or "Play"
        self.play_tool.setText(label)
        fit_labeled_button(self.play_tool)

    def _refresh_values(self) -> None:
        self.zoom_value.setText(f"{self.zoom.value() / 100:.2f}×")
        self.pan_value.setText(f"{self.pan.value()}%")

    def _set_actions_enabled(self, on: bool) -> None:
        for widget in (
            self.save_button,
            self.rerender,
            self.export_button,
            self.play_tool,
            self.trim_in_button,
            self.trim_out_button,
            self.cut_word_button,
            self.captions,
            self.hook_edit,
            self.zoom,
            self.pan,
            self.layout_pick,
            self.player.play,
            self.player.scrub,
        ):
            widget.setEnabled(on)
        self.save_button.setEnabled(bool(on and self._dirty))

    def _show_empty(self, title: str, detail: str, action: str | None) -> None:
        self.player.hide()
        self.empty.show_state(title, detail, action)
        self.empty.show()

    def _hide_empty(self) -> None:
        self.empty.hide()
        self.player.show()

    def _set_chip(self, tone: str, text: str) -> None:
        self.status_chip.set_tone(tone, text)
