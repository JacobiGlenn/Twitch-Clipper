"""Optional licensed background music: tracks, levels, ducking, and download status."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from clipforge.audio.download import download_verified
from clipforge.audio.library import available_tracks, library_dir
from clipforge.audio.licenses import load_sources, verify_sources
from clipforge.audio.manifest import TrackRecord, load_manifest, usable_track
from clipforge.audio.session import credit_line
from clipforge.audio.settings import MusicSettings, load_music_settings
from clipforge.core.config import load_config
from clipforge.core.errors import ClipForgeError
from clipforge.core.logging import log_event, logger as app_logger
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import Card, EmptyState, StatusChip, fit_labeled_button, make_button

logger = app_logger()


class _MusicJob(QObject):
    """Verify license pages or download catalog files off the UI thread."""

    finished = Signal(str, object)
    failed = Signal(str)

    def __init__(self, kind: str) -> None:
        super().__init__()
        self.kind = kind

    def run(self) -> None:
        """Run the verify or download job."""
        try:
            if self.kind == "verify":
                self.finished.emit("verify", verify_sources())
                return
            written = download_verified(load_config())
            self.finished.emit("download", written)
        except ClipForgeError as exc:
            self.failed.emit(exc.user_message)
        except Exception:
            self.failed.emit("Music setup failed. Check the network and try again.")


class MusicPanel(QWidget):
    """Editor and Advanced controls. Music stays off until the box is checked."""

    def __init__(self) -> None:
        super().__init__()
        self.settings: MusicSettings = load_music_settings()
        self._state = "empty"
        self._thread: QThread | None = None
        self._job: _MusicJob | None = None
        self._selected: TrackRecord | None = None
        tokens = load_tokens()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, tokens.space.xs, 0, 0)
        outer.setSpacing(tokens.space.sm)
        self.card = Card()
        self.card.setAccessibleName("Background music")
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.sm)
        head = QHBoxLayout()
        title = QLabel("Background music")
        title.setObjectName("clipTitle")
        self.chip = StatusChip("Off")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.chip)
        hint = QLabel("Optional licensed tracks. Off unless you turn it on. No sound plays in this window.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.enabled = QCheckBox("Use background music")
        self.enabled.setChecked(self.settings.enabled)
        self.enabled.setAccessibleName("Use background music")
        self.empty = EmptyState(
            "No licensed tracks on disk",
            "Verify the license pages, then download the catalog. ClipForge will not mix a track without a license record.",
        )
        self.tracks = QListWidget()
        self.tracks.setAccessibleName("Licensed tracks")
        self.tracks.setMinimumHeight(tokens.hit.min_px * 3)
        license_label = QLabel("License and credit")
        license_label.setObjectName("hint")
        self.license = QLabel("Pick a track to see its license and credit.")
        self.license.setObjectName("hint")
        self.license.setWordWrap(True)
        self.credit = QLabel("Credit for a track appears here when the license requires it.")
        self.credit.setObjectName("hint")
        self.credit.setWordWrap(True)
        music_row = QHBoxLayout()
        music_label = QLabel("Music level")
        music_label.setObjectName("hint")
        self.music_value = QLabel("")
        self.music_value.setObjectName("hint")
        music_row.addWidget(music_label)
        music_row.addStretch(1)
        music_row.addWidget(self.music_value)
        self.music_level = QSlider(Qt.Orientation.Horizontal)
        self.music_level.setRange(0, 100)
        self.music_level.setValue(int(round(self.settings.music_level * 100)))
        self.music_level.setAccessibleName("Music level")
        source_row = QHBoxLayout()
        source_label = QLabel("Game and stream audio")
        source_label.setObjectName("hint")
        self.source_value = QLabel("")
        self.source_value.setObjectName("hint")
        source_row.addWidget(source_label)
        source_row.addStretch(1)
        source_row.addWidget(self.source_value)
        self.source_level = QSlider(Qt.Orientation.Horizontal)
        self.source_level.setRange(0, 100)
        self.source_level.setValue(int(round(self.settings.source_audio_level * 100)))
        self.source_level.setAccessibleName("Game and stream audio")
        duck = self.settings.duck
        self.ducking = QLabel(
            f"Ducking is on while music is used. Music drops under speech "
            f"(ratio {duck.ratio:g}, attack {duck.attack_ms:g} ms, release {duck.release_ms:g} ms)."
        )
        self.ducking.setObjectName("hint")
        self.ducking.setWordWrap(True)
        actions = QHBoxLayout()
        actions.setSpacing(tokens.space.sm)
        self.verify = make_button("Verify licenses", "secondary")
        self.download = make_button("Download tracks", "secondary")
        actions.addWidget(self.verify)
        actions.addWidget(self.download)
        actions.addStretch(1)
        self.status = QLabel("Licenses have not been checked in this session.")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.error = QLabel("")
        self.error.setObjectName("errorBanner")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addLayout(head)
        layout.addWidget(hint)
        layout.addWidget(self.enabled)
        layout.addWidget(self.empty)
        layout.addWidget(self.tracks)
        layout.addWidget(license_label)
        layout.addWidget(self.license)
        layout.addWidget(self.credit)
        layout.addLayout(music_row)
        layout.addWidget(self.music_level)
        layout.addLayout(source_row)
        layout.addWidget(self.source_level)
        layout.addWidget(self.ducking)
        layout.addLayout(actions)
        layout.addWidget(self.error)
        layout.addWidget(self.status)
        outer.addWidget(self.card)
        self.enabled.toggled.connect(self._sync_enabled)
        self.music_level.valueChanged.connect(self._sync_values)
        self.source_level.valueChanged.connect(self._sync_values)
        self.tracks.currentItemChanged.connect(self._track_changed)
        self.verify.clicked.connect(self.start_verify)
        self.download.clicked.connect(self.start_download)
        self._sync_values()
        self.refresh_tracks()
        self._sync_enabled(self.enabled.isChecked())

    def state(self) -> str:
        """idle, verifying, downloading, ready, or error."""
        return self._state

    def music_gain(self) -> float:
        """Music slider as a 0–1 gain."""
        return self.music_level.value() / 100

    def source_gain(self) -> float:
        """Source slider as a 0–1 gain."""
        return self.source_level.value() / 100

    def show_credit(self, text: str) -> None:
        """Show the credit required by the chosen clip, or the empty credit line."""
        self.credit.setText(text or "Credit for a track appears here when the license requires it.")

    def refresh_tracks(self) -> None:
        """Reload catalog rows and mark which files are already on disk."""
        self.tracks.clear()
        catalog = [track for track in load_manifest() if usable_track(track)]
        on_disk: dict[str, TrackRecord] = {}
        try:
            config = load_config()
            for track in available_tracks(config, self.settings):
                on_disk[track.id] = track
                on_disk[track.filename] = track
        except Exception as exc:
            log_event(logger, "music_library_unreadable", error=type(exc).__name__)
        folder = None
        try:
            folder = library_dir(load_config(), self.settings)
        except Exception:
            folder = None
        ready = 0
        for track in catalog:
            present = track.id in on_disk or track.filename in on_disk
            if not present and folder is not None:
                present = (folder / track.filename).is_file()
            mark = "on disk" if present else "not downloaded"
            if present:
                ready += 1
            item = QListWidgetItem(f"{track.title} — {track.artist} — {track.license} — {mark}")
            item.setData(Qt.ItemDataRole.UserRole, track.id)
            item.setToolTip(track.attribution or f"{track.title} needs no credit line.")
            self.tracks.addItem(item)
        if ready == 0:
            self.empty.show()
            self.tracks.hide()
            self._state = "empty" if self._state not in {"verifying", "downloading", "error"} else self._state
            if self.enabled.isChecked():
                self.chip.set_tone("idle", "No tracks")
        else:
            self.empty.hide()
            self.tracks.show()
            if self._state not in {"verifying", "downloading", "error"}:
                self._state = "ready"
            if self.enabled.isChecked():
                self.chip.set_tone("done", "Ready")
        if self.tracks.count() and self.tracks.currentRow() < 0:
            self.tracks.setCurrentRow(0)

    def start_verify(self) -> None:
        """Check license pages. Status stays visible until the check ends."""
        if self._thread is not None and self._thread.isRunning():
            return
        self.error.hide()
        self._state = "verifying"
        self.chip.set_tone("running", "Verifying")
        self.status.setText("Checking license pages…")
        self.verify.setEnabled(False)
        self.download.setEnabled(False)
        self._start_job("verify")

    def start_download(self) -> None:
        """Download catalog tracks whose licenses still match."""
        if self._thread is not None and self._thread.isRunning():
            return
        self.error.hide()
        self._state = "downloading"
        self.chip.set_tone("running", "Downloading")
        self.status.setText("Downloading licensed tracks…")
        self.verify.setEnabled(False)
        self.download.setEnabled(False)
        self._start_job("download")

    def apply_verify_result(self, checks: object) -> None:
        """Show verify results. Used by the worker and by tests."""
        self.verify.setEnabled(True)
        self.download.setEnabled(True)
        rows = list(checks) if checks is not None else []
        failed = [item for item in rows if not getattr(item, "ok", False)]
        if not rows:
            self._fail("License pages could not be checked. Try again.")
            return
        if failed:
            names = ", ".join(getattr(item, "key", "source") for item in failed)
            self._fail(f"License check failed for {names}. Download stays blocked until the pages match.")
            return
        sources = load_sources()
        self._state = "ready"
        self.chip.set_tone("done", "Verified")
        self.status.setText(f"License pages match for {len(rows)} source{'s' if len(rows) != 1 else ''}.")
        log_event(logger, "music_verify_ok", source_count=len(sources))
        self._sync_enabled(self.enabled.isChecked())

    def apply_download_result(self, written: object) -> None:
        """Show download results. Used by the worker and by tests."""
        self.verify.setEnabled(True)
        self.download.setEnabled(True)
        paths = [Path(item) for item in (written or [])]
        if not paths:
            self._fail("No verified track could be downloaded. Check the license pages and try again.")
            return
        self.refresh_tracks()
        self._state = "ready"
        self.chip.set_tone("done", "Downloaded")
        self.status.setText(f"Downloaded {len(paths)} licensed track{'s' if len(paths) != 1 else ''}.")
        log_event(logger, "music_download_ok", count=len(paths))
        self._sync_enabled(self.enabled.isChecked())

    def apply_job_error(self, message: str) -> None:
        """Show a failed verify or download."""
        self.verify.setEnabled(True)
        self.download.setEnabled(True)
        self._fail(message)

    def _start_job(self, kind: str) -> None:
        thread = QThread(self)
        job = _MusicJob(kind)
        job.moveToThread(thread)
        thread.started.connect(job.run)
        job.finished.connect(self._job_finished)
        job.failed.connect(self.apply_job_error)
        job.finished.connect(thread.quit)
        job.failed.connect(thread.quit)
        thread.finished.connect(job.deleteLater)
        self._thread = thread
        self._job = job
        thread.start()

    def _job_finished(self, kind: str, payload: object) -> None:
        if kind == "verify":
            self.apply_verify_result(payload)
            return
        self.apply_download_result(payload)

    def _track_changed(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None = None) -> None:
        if current is None:
            self._selected = None
            self.license.setText("Pick a track to see its license and credit.")
            return
        track_id = str(current.data(Qt.ItemDataRole.UserRole) or "")
        match = next((track for track in load_manifest() if track.id == track_id), None)
        self._selected = match
        if match is None:
            self.license.setText("This track has no catalog record.")
            return
        credit = credit_line(match)
        self.license.setText(f"{match.title} by {match.artist}. License: {match.license}.")
        if credit:
            self.show_credit(credit)
            self.status.setText("Credit for this track is ready to keep with the clip.")
        else:
            self.show_credit("")
            self.status.setText(f"{match.title} does not require a credit line.")

    def _sync_values(self) -> None:
        self.music_value.setText(f"{self.music_level.value()}%")
        self.source_value.setText(f"{self.source_level.value()}%")
        self.music_level.setAccessibleDescription(f"{self.music_level.value()} percent")
        self.source_level.setAccessibleDescription(f"{self.source_level.value()} percent")

    def _sync_enabled(self, on: bool) -> None:
        self.music_level.setEnabled(on)
        self.source_level.setEnabled(on)
        self.tracks.setEnabled(on)
        self.verify.setEnabled(on and self._state not in {"verifying", "downloading"})
        self.download.setEnabled(on and self._state not in {"verifying", "downloading"})
        if not on:
            self.chip.set_tone("idle", "Off")
            self.status.setText("Background music is off. Turn it on to set levels and download tracks.")
        elif self._state == "empty":
            self.chip.set_tone("idle", "No tracks")
        elif self._state not in {"verifying", "downloading", "error"}:
            self.chip.set_tone("done" if self.tracks.count() else "idle", "Ready" if self.tracks.isVisible() else "No tracks")

    def _fail(self, message: str) -> None:
        self._state = "error"
        self.chip.set_tone("failed", "Failed")
        self.error.setText(message)
        self.error.show()
        self.status.setText(message)
        fit_labeled_button(self.verify)
        fit_labeled_button(self.download)
        log_event(logger, "music_setup_failed")
