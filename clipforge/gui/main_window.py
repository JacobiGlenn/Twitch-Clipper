"""Main window. The destination step is the only active control until a folder is chosen."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from clipforge.core.config import AppConfig
from clipforge.core.events import ProgressEvent
from clipforge.core.models import JobOptions, JobRequest
from clipforge.core.settings import load_settings, save_settings
from clipforge.gui.drop_zone import DropZone
from clipforge.gui.job_view import JobView
from clipforge.gui.options_panel import OptionsPanel
from clipforge.gui.review_view import ReviewView


class _RunThread(QThread):
    """Runs Pipeline off the UI thread."""

    event = Signal(object)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, config: AppConfig, request: JobRequest) -> None:
        super().__init__()
        self.config = config
        self.request = request
        self.pipeline = None

    def run(self) -> None:  # noqa: D102
        from clipforge.core.errors import ClipForgeError
        from clipforge.core.pipeline import Pipeline

        def sink(progress: ProgressEvent) -> None:
            self.event.emit(progress)

        self.pipeline = Pipeline(self.config, on_event=sink)
        try:
            summary = self.pipeline.run(self.request)
        except ClipForgeError as exc:
            self.failed.emit(exc.user_message)
            return
        except Exception:
            self.failed.emit("The run failed. Details are in the log file, not this window.")
            return
        self.finished_ok.emit(summary.source)

    def cancel(self) -> None:
        """Ask the pipeline to stop."""
        if self.pipeline is not None:
            self.pipeline.cancel()


class MainWindow(QMainWindow):
    """Destination, drop, options, job progress, and review."""

    def __init__(self, config: AppConfig, skip_wizard: bool = False) -> None:
        super().__init__()
        self.config = config
        self.setWindowTitle("ClipForge")
        self.resize(1100, 760)
        self.destination: Path | None = None
        self.sources: list[str] = []
        self._thread: _RunThread | None = None
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self._build_setup()
        self._build_job()
        self.review = ReviewView()
        self.review.rerender_requested.connect(self._rerender_captions)
        self.stack.addWidget(self.review)
        if not skip_wizard:
            settings = load_settings(config)
            if settings.destination:
                self.set_destination(Path(settings.destination))

    def _build_setup(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.choose = QPushButton("Choose destination folder")
        self.choose.setObjectName("chooseDestination")
        self.path_chip = QLabel("No destination")
        self.path_chip.setObjectName("destinationChip")
        self.space_label = QLabel("")
        self.drop = DropZone()
        self.options = OptionsPanel(self.config)
        self.start = QPushButton("Start")
        self.start.setEnabled(False)
        layout.addWidget(self.choose)
        layout.addWidget(self.path_chip)
        layout.addWidget(self.space_label)
        layout.addWidget(self.drop)
        layout.addWidget(self.options)
        layout.addWidget(self.start)
        self.choose.clicked.connect(self._pick_destination)
        self.drop.urls_dropped.connect(self._take_urls)
        self.drop.files_dropped.connect(self._take_files)
        self.start.clicked.connect(self._start)
        self.stack.addWidget(page)

    def _build_job(self) -> None:
        self.job_view = JobView()
        self.job_view.cancel_button.clicked.connect(self._cancel)
        self.open_folder = QPushButton("Open destination")
        self.open_review = QPushButton("Review")
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.addWidget(self.job_view)
        row = QHBoxLayout()
        row.addWidget(self.open_folder)
        row.addWidget(self.open_review)
        layout.addLayout(row)
        self.open_review.clicked.connect(lambda: self.stack.setCurrentWidget(self.review))
        self.stack.addWidget(box)

    def set_destination(self, path: Path) -> None:
        """Mark the folder, show free space, and enable the drop zone."""
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".clipforge_write_test"
        try:
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError:
            QMessageBox.warning(self, "ClipForge", f"Cannot write to {path}.")
            return
        self.destination = path
        free = shutil.disk_usage(path).free
        self.path_chip.setText(str(path))
        self.space_label.setText(f"Free space: {free // 1_000_000} MB")
        self.drop.set_ready(True)
        self.start.setEnabled(True)
        settings = load_settings(self.config)
        settings.destination = str(path)
        save_settings(self.config, settings)

    def _pick_destination(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose destination folder")
        if chosen:
            self.set_destination(Path(chosen))

    def _take_urls(self, urls: list[str]) -> None:
        self.sources = urls
        self.drop.setText(urls[0])

    def _take_files(self, files: list[str]) -> None:
        self.sources = files
        self.drop.setText("\n".join(files))

    def _start(self) -> None:
        if self.destination is None or not self.sources:
            QMessageBox.information(self, "ClipForge", "Choose a destination and a source first.")
            return
        url = self.sources[0] if self.sources[0].startswith("http") else None
        files = [] if url else self.sources
        options = JobOptions(
            mode=self.options.mode.currentText(),  # type: ignore[arg-type]
            platforms=self.options.selected_platforms(),
            min_length_s=self.options.min_length.value(),
            max_length_s=self.options.max_length.value(),
            max_clips=self.options.max_clips.value() or None,
            sensitivity=self.options.sensitivity.value(),
            caption_style=self.options.caption_style.currentText(),
            outro_enabled=self.options.outro.isChecked(),
            outro_duration_s=self.options.outro_seconds.value(),
            llm_provider=self.options.llm.currentText(),  # type: ignore[arg-type]
            streamer_login=self.options.streamer.text().strip() or None,
        )
        request = JobRequest(destination=str(self.destination), url=url, files=files, options=options)
        self._thread = _RunThread(self.config, request)
        self._thread.event.connect(self.job_view.add_event)
        self._thread.failed.connect(lambda message: QMessageBox.warning(self, "ClipForge", message))
        self._thread.finished_ok.connect(self._done)
        self.stack.setCurrentWidget(self.job_view.parentWidget())
        self._thread.start()

    def _cancel(self) -> None:
        if self._thread is not None:
            self._thread.cancel()

    def _rerender_captions(self, metadata_path: str) -> None:
        """Burn the edited words into the selected clip again."""
        import json

        from clipforge.core.errors import ClipForgeError
        from clipforge.core.models import WordToken
        from clipforge.core.pipeline import rerender_words

        path = Path(metadata_path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        words = [WordToken.model_validate(word) for word in payload.get("words") or []]
        try:
            rerender_words(self.config, path, words)
        except ClipForgeError as exc:
            QMessageBox.warning(self, "ClipForge", exc.user_message)

    def _done(self, _source: str) -> None:
        if self.destination is not None:
            self.review.load_folder(self.destination)
        self.stack.setCurrentWidget(self.review)


def launch(config: AppConfig | None = None) -> None:
    """Start the Qt application."""
    import sys

    from PySide6.QtWidgets import QApplication

    from clipforge.core.config import load_config

    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow(config or load_config())
    window.show()
    app.exec()
