"""Video overview. Every clip from one run, with keep, delete, hook edits, captions, and music."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from clipforge.core import clip_trash, overview
from clipforge.core.config import AppConfig
from clipforge.core.logging import log_event, logger
from clipforge.core.models import ClipMetadata
from clipforge.edit.captions import default_hook_placement
from clipforge.gui.music_panel import MusicPanel
from clipforge.gui.player import CanvasPreview
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import (
    Card,
    EmptyState,
    StatusChip,
    ToastBar,
    download_button,
    fit_labeled_button,
    keep_button,
    make_button,
)


class ClipTile(QFrame):
    """One clip: picture, editable hook, score, length, and keep or delete."""

    keep_requested = Signal(int)
    delete_requested = Signal(int)
    download_requested = Signal(int)
    open_requested = Signal(int)
    hook_edited = Signal(int, str)
    selected = Signal(int)

    def __init__(self, clip: overview.OverviewClip, config: AppConfig) -> None:
        super().__init__()
        self.clip_id = clip.clip_id
        self.setObjectName("clipTile")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        tokens = load_tokens()
        self.setMinimumWidth(config.overview.card_width)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.xs)
        head = QHBoxLayout()
        self.score = QLabel()
        self.score.setObjectName("clipScore")
        self.length = QLabel()
        self.length.setObjectName("hint")
        head.addWidget(self.score)
        head.addStretch(1)
        head.addWidget(self.length)
        self.thumb = QLabel()
        self.thumb.setObjectName("clipThumb")
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setFixedSize(config.overview.thumb_width, config.overview.thumb_height)
        self.thumb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_empty = QFrame()
        self.preview_empty.setObjectName("emptyState")
        empty_layout = QVBoxLayout(self.preview_empty)
        empty_layout.setContentsMargins(tokens.space.sm, tokens.space.sm, tokens.space.sm, tokens.space.sm)
        empty_layout.setSpacing(tokens.space.xs)
        self.preview_empty_title = QLabel("No preview")
        self.preview_empty_title.setObjectName("clipTitle")
        self.preview_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_empty_detail = QLabel("Open the clip to check the file.")
        self.preview_empty_detail.setObjectName("hint")
        self.preview_empty_detail.setWordWrap(True)
        self.preview_empty_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addStretch(1)
        empty_layout.addWidget(self.preview_empty_title)
        empty_layout.addWidget(self.preview_empty_detail)
        empty_layout.addStretch(1)
        self.preview_empty.setFixedSize(config.overview.thumb_width, config.overview.thumb_height)
        self.hook = QLineEdit()
        self.hook.setObjectName("hookEdit")
        self.hook.setAccessibleName("Hook title")
        self.hook.setToolTip("Hook title. Changing it re-renders this clip.")
        self.state = QLabel()
        self.state.setObjectName("hint")
        actions = QHBoxLayout()
        actions.setSpacing(tokens.space.sm)
        self.keep = keep_button()
        self.download = download_button()
        self.delete = make_button("Delete", "textButton")
        fit_labeled_button(self.keep)
        fit_labeled_button(self.download)
        fit_labeled_button(self.delete)
        self._fit_action_width(config)
        actions.addWidget(self.keep)
        actions.addWidget(self.download)
        actions.addStretch(1)
        actions.addWidget(self.delete)
        layout.addLayout(head)
        layout.addWidget(self.thumb, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.preview_empty, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.hook)
        layout.addWidget(self.state)
        layout.addLayout(actions)
        self.keep.clicked.connect(lambda: self.keep_requested.emit(self.clip_id))
        self.download.clicked.connect(lambda: self.download_requested.emit(self.clip_id))
        self.delete.clicked.connect(lambda: self.delete_requested.emit(self.clip_id))
        self.hook.editingFinished.connect(self._hook_done)
        self._hook_shown = ""
        self.apply(clip, config)

    def apply(self, clip: overview.OverviewClip, config: AppConfig) -> None:
        """Refresh every label from the clip."""
        decimals = config.overview.score_decimals
        self.score.setText(f"{clip.score:.{decimals}f}")
        self.length.setText(f"{clip.duration_s:.0f} s")
        self._hook_shown = clip.hook_title
        if self.hook.text() != clip.hook_title:
            self.hook.setText(clip.hook_title)
        kept = clip.status == "kept"
        note = "Kept" if kept else "Not decided"
        if clip.needs_review:
            note += "  ·  Check captions"
        self.state.setText(note)
        self.keep.setText("Kept" if kept else "Keep")
        self.keep.setAccessibleName("Kept" if kept else "Keep")
        self.keep.setToolTip("Already kept" if kept else "Keep this clip")
        fit_labeled_button(self.keep)
        self._fit_action_width(config)
        self.keep.setEnabled(not kept)
        self.setProperty("kept", kept)
        pixmap = QPixmap(clip.thumb) if clip.thumb else QPixmap()
        if not pixmap.isNull():
            self.thumb.setPixmap(
                pixmap.scaled(
                    config.overview.thumb_width,
                    config.overview.thumb_height,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            self.thumb.show()
            self.preview_empty.hide()
        else:
            self.thumb.clear()
            self.thumb.hide()
            self.preview_empty.show()

    def _fit_action_width(self, config: AppConfig) -> None:
        """Keep the card at least as wide as Keep, Download, and Delete."""
        tokens = load_tokens()
        margins = self.layout().contentsMargins()
        needed = (
            margins.left()
            + margins.right()
            + self.keep.minimumWidth()
            + self.download.minimumWidth()
            + self.delete.minimumWidth()
            + tokens.space.sm * 2
        )
        self.setMinimumWidth(max(config.overview.card_width, needed))

    def _hook_done(self) -> None:
        text = " ".join(self.hook.text().split())
        if text and text != self._hook_shown:
            self.hook_edited.emit(self.clip_id, text)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.clip_id)
            hit = self.childAt(event.position().toPoint())
            if hit is self.thumb or hit is self.preview_empty or (hit is not None and self.preview_empty.isAncestorOf(hit)):
                self.open_requested.emit(self.clip_id)
        super().mousePressEvent(event)


class OverviewView(QWidget):
    """All clips from one video. Keep, download, delete with undo, captions, and music."""

    back = Signal()
    open_clip = Signal(str)
    rerender_requested = Signal(str)
    rerender_all_requested = Signal(list)
    export_requested = Signal(list)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.run_dir: Path | None = None
        self._clips: dict[int, overview.OverviewClip] = {}
        self._tiles: dict[int, ClipTile] = {}
        self._order: list[int] = []
        self._selected: int | None = None
        self._undo: list[str] = []
        self._had_clips = False
        self._failed = False
        tokens = load_tokens()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.lg, tokens.space.md, tokens.space.lg, tokens.space.md)
        layout.setSpacing(tokens.space.sm)
        header = QHBoxLayout()
        self.back_button = make_button("Back", "textButton")
        self.title = QLabel("Clips from this video")
        self.title.setObjectName("stageTitle")
        self.chip = StatusChip("Decide")
        header.addWidget(self.back_button)
        header.addSpacing(tokens.space.sm)
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.chip)
        actions = QHBoxLayout()
        actions.setSpacing(tokens.space.sm)
        self.confirm_all = make_button("Confirm all", "primary")
        self.delete_rejected = make_button("Delete rejected", "secondary")
        self.download_kept = make_button("Download kept", "secondary")
        self.done_button = make_button("Done", "primary")
        self.trash_button = make_button("Empty trash", "secondary")
        for button in (self.confirm_all, self.delete_rejected, self.download_kept, self.done_button, self.trash_button):
            fit_labeled_button(button)
        actions.addWidget(self.confirm_all)
        actions.addWidget(self.delete_rejected)
        actions.addWidget(self.download_kept)
        actions.addWidget(self.done_button)
        actions.addStretch(1)
        actions.addWidget(self.trash_button)
        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        self.summary.setWordWrap(True)
        self.empty = EmptyState("No clips in this video", "Find clips from Create, then come back to keep or delete each one.")
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(config.overview.grid_gap)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.grid_host)
        side = QVBoxLayout()
        side.setSpacing(tokens.space.sm)
        caption_card = Card()
        caption_layout = QVBoxLayout(caption_card)
        caption_layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        caption_layout.setSpacing(tokens.space.xs)
        side_title = QLabel("Caption position")
        side_title.setObjectName("clipTitle")
        self.canvas = CanvasPreview(config)
        side_hint = QLabel("Pick a clip, drag its captions, then use that spot for every clip.")
        side_hint.setObjectName("hint")
        side_hint.setWordWrap(True)
        self.apply_all = make_button("Apply to all clips", "secondary")
        self.open_editor = make_button("Open in editor", "secondary")
        caption_layout.addWidget(side_title)
        caption_layout.addWidget(self.canvas, alignment=Qt.AlignmentFlag.AlignHCenter)
        caption_layout.addWidget(side_hint)
        caption_layout.addWidget(self.apply_all)
        caption_layout.addWidget(self.open_editor)
        music_card = Card()
        music_layout = QVBoxLayout(music_card)
        music_layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        music_layout.setSpacing(tokens.space.xs)
        music_title = QLabel("Background music")
        music_title.setObjectName("clipTitle")
        self.music = MusicPanel()
        self.music_level_value = QLabel("")
        self.music_level_value.setObjectName("hint")
        self.source_level_value = QLabel("")
        self.source_level_value.setObjectName("hint")
        self.apply_music = make_button("Apply music to all clips", "secondary")
        music_layout.addWidget(music_title)
        music_layout.addWidget(self.music)
        music_layout.addWidget(self.music_level_value)
        music_layout.addWidget(self.source_level_value)
        music_layout.addWidget(self.apply_music)
        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        side.addWidget(caption_card)
        side.addWidget(music_card)
        side.addWidget(self.status)
        side.addStretch(1)
        self.side_host = QWidget()
        self.side_host.setLayout(side)
        self.side_host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.body.setSpacing(tokens.space.md)
        self.body.addWidget(self.scroll, 1)
        self.body.addWidget(self.side_host)
        self.toast = ToastBar()
        self.toast.undo_requested.connect(self.undo_delete)
        self.undo_row = self.toast
        self.undo_button = self.toast.undo
        layout.addLayout(header)
        layout.addLayout(actions)
        layout.addWidget(self.summary)
        layout.addWidget(self.empty)
        layout.addLayout(self.body, 1)
        layout.addWidget(self.toast)
        self.back_button.clicked.connect(self.back.emit)
        self.confirm_all.clicked.connect(self.keep_all)
        self.delete_rejected.clicked.connect(self.remove_rejected)
        self.download_kept.clicked.connect(self.download_all_kept)
        self.done_button.clicked.connect(self.finish)
        self.trash_button.clicked.connect(self.empty_trash)
        self.apply_all.clicked.connect(self.apply_caption_to_all)
        self.open_editor.clicked.connect(self._open_selected)
        self.apply_music.clicked.connect(self.apply_music_to_all)
        self.empty.action.clicked.connect(self._retry)
        self.music.enabled.toggled.connect(self._refresh_music_values)
        self.music.music_level.valueChanged.connect(self._refresh_music_values)
        self.music.source_level.valueChanged.connect(self._refresh_music_values)
        self._refresh_music_values()
        self._set_actions_enabled(False)
        self.done_button.setEnabled(False)
        self.trash_button.setEnabled(False)
        self.trash_button.hide()
        self._show_empty("No clips in this video", "Find clips from Create, then come back to keep or delete each one.")
        self._arrange_body()

    # ----- loading and states -----

    def show_loading(self) -> None:
        """Show the loading empty state and disable bulk actions."""
        self._failed = False
        self.chip.set_tone("running", "Loading")
        self.summary.setText("Reading clips from this video.")
        self._show_empty("Loading clips", "Reading every clip from this video.")
        self.side_host.hide()
        self._set_actions_enabled(False)
        self.done_button.setEnabled(False)
        self._refresh_trash_button()

    def show_error(self, detail: str) -> None:
        """Show a failure state with Back as the next step."""
        self._failed = True
        self.chip.set_tone("failed", "Failed")
        self.summary.setText(detail)
        self.status.setText(detail)
        self._show_empty("Clips could not be opened", detail, "Back")
        self._set_actions_enabled(False)
        self.done_button.setEnabled(False)
        self.scroll.hide()
        self.side_host.hide()
        self._refresh_trash_button()
        log_event(logger(), "overview_load_failed")

    def load_folder(self, folder: Path) -> None:
        """Show the clips of a run folder, or of the newest run under a destination."""
        self.show_loading()
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
        try:
            if not folder.exists():
                raise OSError("missing")
            clip_trash.purge_expired(self.config)
            run = overview.latest_run_folder(folder)
        except OSError:
            self.run_dir = None
            self.show_error("ClipForge could not read this video's clip folder. Go back and try again.")
            return
        self.run_dir = run
        self._undo.clear()
        self._selected = None
        self._had_clips = False
        self._failed = False
        self._rebuild()

    def clips(self) -> list[overview.OverviewClip]:
        """Clips in display order."""
        return [self._clips[clip_id] for clip_id in self._order]

    def tile(self, clip_id: int) -> ClipTile | None:
        """The widget for one clip."""
        return self._tiles.get(clip_id)

    def all_decided(self) -> bool:
        """True when every remaining clip is kept, or every clip was deleted."""
        if self._failed:
            return False
        clips = self.clips()
        if not clips:
            return self._had_clips
        return all(clip.status == "kept" for clip in clips)

    def finish(self) -> None:
        """Leave the overview after every clip is decided."""
        if not self.all_decided():
            return
        self.status.setText("Every clip is decided.")
        self.back.emit()

    def _retry(self) -> None:
        if self._failed:
            self.back.emit()
            return
        if self.run_dir is not None:
            self.load_folder(self.run_dir)

    def _show_empty(self, title: str, detail: str, action: str | None = None) -> None:
        self.empty.show_state(title, detail, action)
        self.empty.show()
        self.scroll.hide()

    def _set_actions_enabled(self, on: bool) -> None:
        self.confirm_all.setEnabled(False)
        self.delete_rejected.setEnabled(False)
        self.download_kept.setEnabled(False)
        self.apply_all.setEnabled(on)
        self.apply_music.setEnabled(on)
        self.open_editor.setEnabled(on and self._selected is not None)

    def _rebuild(self) -> None:
        for tile in self._tiles.values():
            self.grid.removeWidget(tile)
            tile.setParent(None)
            tile.deleteLater()
        self._tiles.clear()
        self._clips.clear()
        self._order.clear()
        try:
            clips = overview.load_clips(self.run_dir) if self.run_dir else []
        except OSError:
            self.show_error("ClipForge could not read this video's clips. Go back and try again.")
            return
        for clip in clips:
            tile = ClipTile(clip, self.config)
            tile.keep_requested.connect(self.keep_clip)
            tile.delete_requested.connect(self.delete_clip)
            tile.download_requested.connect(self.download_clip)
            tile.open_requested.connect(self._open_clip)
            tile.hook_edited.connect(self.edit_hook)
            tile.selected.connect(self.select)
            self._clips[clip.clip_id] = clip
            self._tiles[clip.clip_id] = tile
            self._order.append(clip.clip_id)
        if clips:
            self._had_clips = True
        self._relayout()
        if self._selected not in self._clips:
            self._selected = self._order[0] if self._order else None
        if self._selected is not None:
            self.select(self._selected)
            self.empty.hide()
            self.scroll.show()
            self.side_host.show()
        elif self._had_clips:
            self._show_empty("Every clip was deleted", "Undo brings a clip back, or press Done to leave.")
            self.side_host.hide()
            self.status.setText("Every clip is decided.")
        else:
            self._show_empty(
                "No clips in this video",
                "This run did not keep any clips. Go back, or open Library for earlier videos.",
            )
            self.side_host.hide()
            self.status.setText("No clips in this video.")
        self._refresh_summary()

    def _relayout(self) -> None:
        while self.grid.count():
            self.grid.takeAt(0)
        tile_width = self.config.overview.card_width
        if self._tiles:
            tile_width = max(tile.minimumWidth() for tile in self._tiles.values())
        width = max(self.scroll.viewport().width(), tile_width)
        step = tile_width + self.config.overview.grid_gap
        columns = max(1, width // step)
        for index, clip_id in enumerate(self._order):
            self.grid.addWidget(self._tiles[clip_id], index // columns, index % columns)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._arrange_body()
        self._relayout()

    def _arrange_body(self) -> None:
        """Stack the caption and music cards under the grid on a small window."""
        tokens = load_tokens()
        stacked = self.width() > 0 and self.width() <= self.config.overview.stack_below_px
        if stacked:
            self.body.setDirection(QBoxLayout.Direction.TopToBottom)
            self.side_host.setMinimumWidth(0)
            self.side_host.setMaximumWidth(16777215)
        else:
            self.body.setDirection(QBoxLayout.Direction.LeftToRight)
            width = self.config.editor.preview_width + tokens.space.xl + tokens.space.lg
            self.side_host.setFixedWidth(width)
        if self._tiles:
            first = self._tiles[self._order[0]]
            self.scroll.ensureWidgetVisible(first.keep)

    def _refresh_summary(self) -> None:
        clips = self.clips()
        kept = sum(1 for clip in clips if clip.status == "kept")
        pending = sum(1 for clip in clips if clip.status != "kept")
        if self._failed:
            return
        if clips:
            left = f"{pending} to decide" if pending else "all decided"
            self.summary.setText(f"{len(clips)} clips   ·   {kept} kept   ·   {left}")
        elif self._had_clips:
            self.summary.setText("No clips left. Every clip is decided.")
        else:
            self.summary.setText("No clips")
        busy = bool(clips) and not self._failed
        self.confirm_all.setEnabled(busy and pending > 0)
        self.delete_rejected.setEnabled(busy and pending > 0)
        self.download_kept.setEnabled(busy and kept > 0)
        self.apply_all.setEnabled(busy)
        self.apply_music.setEnabled(busy)
        self.open_editor.setEnabled(self._selected is not None and busy)
        decided = self.all_decided()
        self.done_button.setEnabled(decided)
        if decided:
            self.chip.set_tone("done", "Done")
            self.confirm_all.setObjectName("secondary")
            fit_labeled_button(self.confirm_all)
            self.done_button.setObjectName("primary")
            fit_labeled_button(self.done_button)
        elif clips:
            self.chip.set_tone("running", "Decide")
            self.confirm_all.setObjectName("primary")
            fit_labeled_button(self.confirm_all)
            self.done_button.setObjectName("secondary")
            fit_labeled_button(self.done_button)
        elif self._had_clips:
            self.chip.set_tone("done", "Done")
        else:
            self.chip.set_tone("idle", "Empty")
        self.confirm_all.style().unpolish(self.confirm_all)
        self.confirm_all.style().polish(self.confirm_all)
        self.done_button.style().unpolish(self.done_button)
        self.done_button.style().polish(self.done_button)
        self._refresh_trash_button()

    def _refresh_trash_button(self) -> None:
        trash = clip_trash.list_trash(self.config)
        self.trash_button.setEnabled(bool(trash))
        self.trash_button.setVisible(bool(trash))

    def _refresh_music_values(self, *_args) -> None:
        music = self.music.music_level.value()
        source = self.music.source_level.value()
        self.music_level_value.setText(f"Music level  {music}%")
        self.source_level_value.setText(f"Game and stream audio  {source}%")
        on = self.music.enabled.isChecked()
        self.music_level_value.setEnabled(on)
        self.source_level_value.setEnabled(on)

    # ----- selection and caption spot -----

    def select(self, clip_id: int) -> None:
        """Show one clip's caption spot on the side canvas."""
        clip = self._clips.get(clip_id)
        if clip is None:
            return
        self._selected = clip_id
        path = clip.review_path()
        caption = overview.caption_placement(self.config, clip)
        hook = default_hook_placement(self.config)
        caption_text = "Captions"
        if path:
            try:
                metadata = ClipMetadata.model_validate_json(Path(path).read_text(encoding="utf-8"))
                if metadata.edit and metadata.edit.hook:
                    hook = metadata.edit.hook
                words = [word.text for word in metadata.words[: self.config.overview.preview_caption_words]]
                caption_text = " ".join(words) or caption_text
                if metadata.edit:
                    self.music.enabled.setChecked(bool(metadata.edit.background_music))
                    if metadata.edit.music_level is not None:
                        self.music.music_level.setValue(int(round(metadata.edit.music_level * 100)))
                    if metadata.edit.source_audio_level is not None:
                        self.music.source_level.setValue(int(round(metadata.edit.source_audio_level * 100)))
                self.music.show_credit(metadata.music_attribution or "")
            except Exception:
                pass
        self.canvas.set_placements(caption, hook, clip.hook_title, caption_text)
        for key, tile in self._tiles.items():
            tile.setProperty("selected", key == clip_id)
            tile.style().unpolish(tile)
            tile.style().polish(tile)
        self.open_editor.setEnabled(True)
        self._refresh_music_values()

    def apply_caption_to_all(self) -> None:
        """Store the canvas caption spot on every clip and ask for a re-render of each."""
        if self.run_dir is None:
            return
        placement = self.canvas.caption.model_copy()
        overview.apply_caption_to_all(self.run_dir, placement)
        targets = overview.render_targets(self.run_dir)
        self.status.setText(f"Caption spot saved for {len(targets)} clip{'s' if len(targets) != 1 else ''}. Re-rendering.")
        self.rerender_all_requested.emit([str(path) for path in targets])

    def apply_music_to_all(self) -> None:
        """Store the music mix on every clip and ask for a re-render of each."""
        if self.run_dir is None:
            return
        overview.apply_music_to_all(
            self.run_dir,
            self.music.enabled.isChecked(),
            self.music.music_gain(),
            self.music.source_gain(),
        )
        targets = overview.render_targets(self.run_dir)
        state = "on" if self.music.enabled.isChecked() else "off"
        self.status.setText(f"Background music {state} for {len(targets)} clip{'s' if len(targets) != 1 else ''}. Re-rendering.")
        self.rerender_all_requested.emit([str(path) for path in targets])

    # ----- hook -----

    def edit_hook(self, clip_id: int, text: str) -> None:
        """Save a new hook title and re-render only that clip."""
        if self.run_dir is None:
            return
        tile = self._tiles.get(clip_id)
        try:
            written = overview.set_hook_title(self.config, self.run_dir, clip_id, text)
        except ValueError as exc:
            self.status.setText(str(exc))
            clip = self._clips.get(clip_id)
            if tile is not None and clip is not None:
                tile.hook.setText(clip.hook_title)
            return
        if not written:
            return
        clip = self._clips[clip_id]
        clip.hook_title = " ".join(text.split())
        if tile is not None:
            tile.apply(clip, self.config)
        if self._selected == clip_id:
            self.canvas.hook_title = clip.hook_title
            self.canvas.update()
        self.status.setText(f"Re-rendering clip {clip_id} with the new hook.")
        self.rerender_requested.emit(str(written[0]))

    def refresh_clip(self, clip_id: int) -> None:
        """Reload one clip after a re-render."""
        if self.run_dir is None:
            return
        for clip in overview.load_clips(self.run_dir):
            if clip.clip_id == clip_id and clip_id in self._tiles:
                self._clips[clip_id] = clip
                self._tiles[clip_id].apply(clip, self.config)
                if self._selected == clip_id:
                    self.select(clip_id)

    # ----- keep, download, delete -----

    def keep_clip(self, clip_id: int) -> None:
        """Mark one clip kept."""
        if self.run_dir is None or clip_id not in self._clips:
            return
        overview.keep_clip(self.run_dir, clip_id)
        self._clips[clip_id].status = "kept"
        self._tiles[clip_id].apply(self._clips[clip_id], self.config)
        self._refresh_summary()

    def keep_all(self) -> None:
        """Confirm every clip that is still waiting."""
        if self.run_dir is None:
            return
        changed = overview.keep_all(self.run_dir)
        for clip_id in changed:
            self._clips[clip_id].status = "kept"
            self._tiles[clip_id].apply(self._clips[clip_id], self.config)
        self.status.setText(f"Kept {len(changed)} clip{'s' if len(changed) != 1 else ''}. Every clip is decided.")
        self._refresh_summary()

    def download_clip(self, clip_id: int) -> None:
        """Keep the clip and ask for its videos to be copied out."""
        clip = self._clips.get(clip_id)
        if clip is None:
            return
        self.keep_clip(clip_id)
        files = [text for text in clip.mp4_paths.values() if Path(text).is_file()]
        self.export_requested.emit(files)

    def download_all_kept(self) -> None:
        """Ask for every kept clip's videos to be copied out."""
        if self.run_dir is None:
            return
        self.export_requested.emit([str(path) for path in overview.kept_files(self.run_dir)])

    def _confirm(self, title: str, text: str) -> bool:
        answer = QMessageBox.question(
            self,
            title,
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _keep_days(self) -> str:
        seconds = self.config.overview.trash_keep_s
        day_s = self.config.overview.day_s
        hour_s = self.config.overview.hour_s
        if seconds >= day_s:
            whole = int(round(seconds / day_s))
            return f"{whole} day{'s' if whole != 1 else ''}"
        hours = max(1, int(round(seconds / hour_s)))
        return f"{hours} hour{'s' if hours != 1 else ''}"

    def delete_clip(self, clip_id: int) -> None:
        """Ask, then move one clip to the trash."""
        clip = self._clips.get(clip_id)
        if self.run_dir is None or clip is None:
            return
        if not self._confirm("Delete clip", f"Move \"{clip.hook_title}\" to the trash? You can undo, and it stays recoverable for {self._keep_days()}."):
            return
        entry = overview.delete_clip(self.config, self.run_dir, clip)
        self._undo.append(entry.entry_id)
        self.status.setText(f"Deleted \"{clip.hook_title}\".")
        log_event(logger(), "overview_clip_deleted", clip_id=clip_id)
        self._rebuild()
        self.toast.show_message(f"Moved \"{clip.hook_title}\" to the trash.", undo=True)

    def remove_rejected(self) -> None:
        """Ask, then trash every clip that was not kept."""
        if self.run_dir is None:
            return
        rejected = overview.rejected_clips(self.run_dir)
        if not rejected:
            return
        count = len(rejected)
        if not self._confirm("Delete rejected", f"Move {count} clip{'s' if count != 1 else ''} you did not keep to the trash? They stay recoverable for {self._keep_days()}."):
            return
        for entry in overview.delete_rejected(self.config, self.run_dir):
            self._undo.append(entry.entry_id)
        self.status.setText(f"Moved {count} clip{'s' if count != 1 else ''} to the trash.")
        self._rebuild()
        self.toast.show_message(f"Moved {count} clip{'s' if count != 1 else ''} to the trash.", undo=True)

    def undo_delete(self) -> None:
        """Bring back the most recently deleted clip."""
        if self.run_dir is None or not self._undo:
            return
        entry_id = self._undo.pop()
        overview.restore_clip(self.config, self.run_dir, entry_id)
        self.status.setText("Clip restored.")
        self._rebuild()
        if self._undo:
            self.toast.show_message("Clip restored.", undo=True)
        else:
            self.toast.hide()

    def empty_trash(self) -> None:
        """Ask, then remove every trashed clip for good."""
        trash = clip_trash.list_trash(self.config)
        if not trash:
            return
        count = len(trash)
        if not self._confirm("Empty trash", f"Permanently delete {count} clip{'s' if count != 1 else ''} from the trash? This cannot be undone."):
            return
        clip_trash.empty_trash(self.config)
        self._undo.clear()
        self.status.setText("Trash emptied.")
        self.toast.show_message("Trash emptied.")
        self._refresh_summary()

    # ----- editor -----

    def _open_clip(self, clip_id: int) -> None:
        clip = self._clips.get(clip_id)
        path = clip.review_path() if clip else None
        if path:
            self.open_clip.emit(path)

    def _open_selected(self) -> None:
        if self._selected is not None:
            self._open_clip(self._selected)
