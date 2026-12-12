"""Video overview. Every clip from one run, with keep, delete, hook edits, and one caption spot."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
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
from clipforge.core.models import ClipMetadata
from clipforge.edit.captions import default_hook_placement
from clipforge.gui.player import CanvasPreview
from clipforge.gui.widgets import download_button, fit_labeled_button, keep_button


def _small_button(text: str, name: str = "textButton") -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class ClipTile(QFrame):
    """One clip: picture, editable hook, score, length, platforms, and keep or delete."""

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
        self.setMinimumWidth(config.overview.card_width)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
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
        self.hook = QLineEdit()
        self.hook.setObjectName("hookEdit")
        self.hook.setToolTip("Hook title. Changing it re-renders this clip.")
        self.badges = QLabel()
        self.badges.setObjectName("clipBadges")
        self.badges.setWordWrap(True)
        self.state = QLabel()
        self.state.setObjectName("hint")
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.keep = keep_button()
        self.download = download_button()
        self.delete = _small_button("Delete", "textButton")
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
        layout.addWidget(self.hook)
        layout.addWidget(self.badges)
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
        self.badges.setText("")
        self.badges.hide()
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
        else:
            self.thumb.setText("No preview")

    def _fit_action_width(self, config: AppConfig) -> None:
        """Keep the card at least as wide as Keep, Download, and Delete."""
        margins = self.layout().contentsMargins()
        gap = 6
        needed = (
            margins.left()
            + margins.right()
            + self.keep.minimumWidth()
            + self.download.minimumWidth()
            + self.delete.minimumWidth()
            + gap * 2
        )
        self.setMinimumWidth(max(config.overview.card_width, needed))

    def _hook_done(self) -> None:
        text = " ".join(self.hook.text().split())
        if text and text != self._hook_shown:
            self.hook_edited.emit(self.clip_id, text)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.clip_id)
            if self.childAt(event.position().toPoint()) is self.thumb:
                self.open_requested.emit(self.clip_id)
        super().mousePressEvent(event)


class OverviewView(QWidget):
    """All clips from one video. Keep, download, delete with undo, and one caption spot for all."""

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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.back_button = _small_button("Back")
        self.title = QLabel("Clips")
        self.title.setObjectName("stageTitle")
        self.confirm_all = _small_button("Confirm all", "primary")
        self.delete_rejected = _small_button("Delete rejected", "secondary")
        self.download_kept = _small_button("Download kept", "secondary")
        header.addWidget(self.back_button)
        header.addSpacing(12)
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.delete_rejected)
        header.addWidget(self.download_kept)
        header.addWidget(self.confirm_all)
        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        undo_row = QHBoxLayout()
        self.undo_label = QLabel("")
        self.undo_label.setObjectName("hint")
        self.undo_button = _small_button("Undo delete", "secondary")
        self.trash_button = _small_button("Empty trash")
        undo_row.addWidget(self.undo_label)
        undo_row.addWidget(self.undo_button)
        undo_row.addStretch(1)
        undo_row.addWidget(self.trash_button)
        self.undo_row = QWidget()
        self.undo_row.setLayout(undo_row)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(config.overview.grid_gap)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.grid_host)
        side = QVBoxLayout()
        side.setSpacing(8)
        side_title = QLabel("Caption position")
        side_title.setObjectName("hint")
        self.canvas = CanvasPreview(config)
        side_hint = QLabel("Pick a clip, drag its captions where you want them, then use that spot for every clip.")
        side_hint.setObjectName("hint")
        side_hint.setWordWrap(True)
        self.apply_all = _small_button("Apply to all clips", "secondary")
        self.open_editor = _small_button("Open in editor")
        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        side.addWidget(side_title)
        side.addWidget(self.canvas, alignment=Qt.AlignmentFlag.AlignHCenter)
        side.addWidget(side_hint)
        side.addWidget(self.apply_all)
        side.addWidget(self.open_editor)
        side.addWidget(self.status)
        side.addStretch(1)
        side_host = QWidget()
        side_host.setLayout(side)
        side_host.setFixedWidth(config.editor.preview_width + 24)
        side_host.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        body.addWidget(self.scroll, 1)
        body.addWidget(side_host)
        layout.addLayout(header)
        layout.addWidget(self.summary)
        layout.addWidget(self.undo_row)
        layout.addLayout(body, 1)
        self.back_button.clicked.connect(self.back.emit)
        self.confirm_all.clicked.connect(self.keep_all)
        self.delete_rejected.clicked.connect(self.remove_rejected)
        self.download_kept.clicked.connect(self.download_all_kept)
        self.undo_button.clicked.connect(self.undo_delete)
        self.trash_button.clicked.connect(self.empty_trash)
        self.apply_all.clicked.connect(self.apply_caption_to_all)
        self.open_editor.clicked.connect(self._open_selected)
        self.undo_row.hide()

    # ----- loading -----

    def load_folder(self, folder: Path) -> None:
        """Show the clips of a run folder, or of the newest run under a destination."""
        clip_trash.purge_expired(self.config)
        run = overview.latest_run_folder(folder)
        self.run_dir = run
        self._undo.clear()
        self._selected = None
        self._rebuild()

    def clips(self) -> list[overview.OverviewClip]:
        """Clips in display order."""
        return [self._clips[clip_id] for clip_id in self._order]

    def tile(self, clip_id: int) -> ClipTile | None:
        """The widget for one clip."""
        return self._tiles.get(clip_id)

    def _rebuild(self) -> None:
        for tile in self._tiles.values():
            self.grid.removeWidget(tile)
            tile.setParent(None)
            tile.deleteLater()
        self._tiles.clear()
        self._clips.clear()
        self._order.clear()
        clips = overview.load_clips(self.run_dir) if self.run_dir else []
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
        self._relayout()
        if self._selected not in self._clips:
            self._selected = self._order[0] if self._order else None
        if self._selected is not None:
            self.select(self._selected)
        else:
            self.status.setText("No clips in this folder.")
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
        self._relayout()

    def _refresh_summary(self) -> None:
        clips = self.clips()
        kept = sum(1 for clip in clips if clip.status == "kept")
        pending = len(clips) - kept
        name = self.run_dir.name if self.run_dir else ""
        if clips:
            self.summary.setText(f"{name}   ·   {len(clips)} clips   ·   {kept} kept   ·   {pending} to decide")
        else:
            self.summary.setText(f"{name}   ·   No clips" if name else "No clips")
        self.confirm_all.setEnabled(pending > 0)
        self.delete_rejected.setEnabled(pending > 0)
        self.download_kept.setEnabled(kept > 0)
        self.apply_all.setEnabled(bool(clips))
        self.open_editor.setEnabled(self._selected is not None)
        trash = clip_trash.list_trash(self.config)
        self.trash_button.setVisible(bool(trash))
        if self._undo:
            self.undo_label.setText(f"{len(self._undo)} clip{'s' if len(self._undo) != 1 else ''} in the trash. Undo brings the last one back.")
            self.undo_row.show()
        else:
            self.undo_row.hide()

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
            except Exception:
                pass
        self.canvas.set_placements(caption, hook, clip.hook_title, caption_text)
        for key, tile in self._tiles.items():
            tile.setProperty("selected", key == clip_id)
            tile.style().unpolish(tile)
            tile.style().polish(tile)
        self.open_editor.setEnabled(True)

    def apply_caption_to_all(self) -> None:
        """Store the canvas caption spot on every clip and ask for a re-render of each."""
        if self.run_dir is None:
            return
        placement = self.canvas.caption.model_copy()
        overview.apply_caption_to_all(self.run_dir, placement)
        targets = overview.render_targets(self.run_dir)
        self.status.setText(f"Caption spot saved for {len(targets)} clip{'s' if len(targets) != 1 else ''}. Re-rendering.")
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
        self.status.setText(f"Kept {len(changed)} clip{'s' if len(changed) != 1 else ''}.")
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
        self._rebuild()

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

    def undo_delete(self) -> None:
        """Bring back the most recently deleted clip."""
        if self.run_dir is None or not self._undo:
            return
        entry_id = self._undo.pop()
        overview.restore_clip(self.config, self.run_dir, entry_id)
        self.status.setText("Clip restored.")
        self._rebuild()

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
