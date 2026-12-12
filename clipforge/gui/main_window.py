"""Paste a link or drop a file, find clips, then open any card in review."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from clipforge import __version__
from clipforge.core.config import AppConfig
from clipforge.core.events import ProgressEvent
from clipforge.core.models import JobOptions, JobRequest
from clipforge.core.paths import default_files_dir
from clipforge.core.settings import load_settings, save_settings
from clipforge.gui.clip_cards import cards_from_event, cards_from_folder
from clipforge.gui.confirm_view import ConfirmView
from clipforge.feedback.store import FeedbackStore
from clipforge.gui.create_source import check_create_source
from clipforge.gui.drop_zone import DropZone
from clipforge.gui.feedback_review import FeedbackReviewView
from clipforge.gui.fonts import load_ui_fonts
from clipforge.gui.about_dialog import AboutDialog
from clipforge.gui.job_view import JobView
from clipforge.gui.library_view import LibraryView
from clipforge.gui.logo import logo_pixmap
from clipforge.gui.options_panel import OptionsPanel
from clipforge.gui.overview_view import OverviewView
from clipforge.gui.results_grid import ResultsGrid
from clipforge.gui.review_view import ReviewView
from clipforge.gui.shell import AppShell
from clipforge.gui.theme import style_sheet
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import BlastField, StatusChip, fit_labeled_button, make_button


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
        self._stop = False

    def run(self) -> None:  # noqa: D102
        from clipforge.core.errors import ClipForgeError
        from clipforge.core.pipeline import Pipeline

        def sink(progress: ProgressEvent) -> None:
            self.event.emit(progress)

        self.pipeline = Pipeline(self.config, on_event=sink)
        if self._stop:
            self.pipeline.cancel()
        try:
            summary = self.pipeline.run(self.request)
        except ClipForgeError as exc:
            self.failed.emit(exc.user_message)
            return
        except Exception:
            from clipforge.core.paths import cache_dir

            log_path = cache_dir(self.config.paths.settings_dirname) / "clipforge.log"
            self.failed.emit(f"The run failed. The log is {log_path}.")
            return
        self.finished_ok.emit(summary.source)

    def cancel(self) -> None:
        """Stop the download and any ffmpeg process, then the pipeline."""
        from clipforge.core.ffmpeg import kill_running
        from clipforge.ingest.downloader import request_cancel

        self._stop = True
        request_cancel()
        kill_running()
        if self.pipeline is not None:
            self.pipeline.cancel()


class MainWindow(QMainWindow):
    """One screen to start a run. Progress and review stay on their own pages."""

    def __init__(self, config: AppConfig, skip_wizard: bool = False) -> None:
        super().__init__()
        self.config = config
        self.setWindowTitle(f"ClipForge {__version__}")
        self.resize(
            max(config.gui.window_width, config.editor.window_width),
            max(config.gui.window_height, config.editor.window_height),
        )
        self.setMinimumSize(
            max(config.gui.window_min_width, config.editor.window_min_width),
            max(config.gui.window_min_height, config.editor.window_min_height),
        )
        load_ui_fonts()
        self.setStyleSheet(style_sheet())
        self.setWindowIcon(logo_pixmap(load_tokens().logo.header_px * 2))
        self.destination: Path | None = None
        self.file_paths: list[str] = []
        self._thread: _RunThread | None = None
        self._started = 0.0
        self._first_run = False
        self.stack = QStackedWidget()
        self.shell = AppShell()
        self.version_eyebrow = self.shell.header.version_eyebrow
        root = BlastField()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self.shell)
        root_layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.shell.tabs.changed.connect(self._on_tab)
        self._clock = QTimer(self)
        self._clock.setInterval(config.gui.clock_interval_ms)
        self._clock.timeout.connect(self._tick)
        self._build_setup()
        self._build_confirm()
        self._build_job()
        self.review = ReviewView(config)
        self.review.rerender_requested.connect(self._rerender_captions)
        self.review.export_requested.connect(self._export_clip)
        self.review.back.connect(self._back_from_review)
        self._review_return = "home"
        self.review_page = self.review
        self.stack.addWidget(self.review_page)
        self.feedback_review = FeedbackReviewView(config)
        self.feedback_review.back.connect(self._back_home)
        self.feedback_review_page = self.feedback_review
        self.stack.addWidget(self.feedback_review_page)
        self._refresh_feedback_prompt()
        self.overview = OverviewView(config)
        self.overview.back.connect(self._show_progress)
        self.overview.open_clip.connect(self._open_clip_in_editor)
        self.overview.rerender_requested.connect(self._rerender_from_overview)
        self.overview.rerender_all_requested.connect(self._rerender_many_from_overview)
        self.overview.export_requested.connect(self._export_files)
        self.overview_page = self.overview
        self.stack.addWidget(self.overview_page)
        self.library = LibraryView(config)
        self.library.open_folder.connect(self._open_destination)
        self.library.download_requested.connect(self._download_library_item)
        self.library_page = self.library
        self.stack.addWidget(self.library_page)
        if not skip_wizard:
            settings = load_settings(config)
            self._first_run = not settings.wizard_done and not settings.destination
            self.set_destination(Path(settings.destination) if settings.destination else default_files_dir())
            self._refresh_first_run()

    def _scroll(self, inner: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        return scroll

    def _build_setup(self) -> None:
        tokens = load_tokens()
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(tokens.space.xl, tokens.space.lg, tokens.space.xl, tokens.space.lg)
        column = QWidget()
        column.setMaximumWidth(self.config.gui.input_column_max_width)
        col = QVBoxLayout(column)
        col.setSpacing(tokens.space.sm)
        col.setContentsMargins(0, 0, 0, 0)
        hint = QLabel("Paste a Twitch link or drop a video. Finished clips land in ClipForge Videos. Nothing is posted.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.first_run = QLabel("Clips will save in ClipForge Videos inside the folder below. Change the folder only if you want another place.")
        self.first_run.setObjectName("firstRun")
        self.first_run.setWordWrap(True)
        self.first_run.hide()
        self.create_chip = StatusChip("Ready")
        self.create_status = QLabel("Paste a Twitch link or drop a video, then press Find clips.")
        self.create_status.setObjectName("hint")
        self.create_status.setWordWrap(True)
        self.banner = QLabel("")
        self.banner.setObjectName("errorBanner")
        self.banner.setWordWrap(True)
        self.banner.hide()
        self.next_action = QLabel("")
        self.next_action.setObjectName("hint")
        self.next_action.setWordWrap(True)
        self.next_action.hide()
        self.recover = make_button("Fix the start box", "secondary")
        self.recover.hide()
        self.drop = DropZone()
        self.link_input = self.drop.field
        self.start = make_button("Find clips", "primary")
        self.start.setEnabled(False)
        self.watch = make_button("Open Working", "secondary")
        self.watch.hide()
        self.cancel_home = make_button("Cancel", "textButton")
        self.cancel_home.hide()
        defaults = QHBoxLayout()
        defaults.setSpacing(tokens.space.sm)
        self.game = QComboBox()
        self.game.setObjectName("gameChip")
        self.game.setAccessibleName("Game")
        for key, label in self._game_choices():
            self.game.addItem(label, key)
        default_game = self.config.gui.default_game
        index = self.game.findData(default_game)
        if index >= 0:
            self.game.setCurrentIndex(index)
        self.clip_count = QSpinBox()
        self.clip_count.setObjectName("clipCount")
        self.clip_count.setRange(1, 100)
        self.clip_count.setValue(self.config.gui.default_max_clips)
        self.clip_count.setPrefix("Clips  ")
        self.clip_count.setAccessibleName("Clip count")
        self.options = OptionsPanel(self.config)
        self.options.hide()
        self.captions_toggle = self.options.captions
        self.captions_toggle.setObjectName("captionsToggle")
        self.captions_state = QLabel("On")
        self.captions_state.setObjectName("hint")
        self.captions_state.setAccessibleName("Subtitles state")
        defaults.addWidget(self.clip_count)
        defaults.addWidget(self.captions_toggle)
        defaults.addWidget(self.captions_state)
        defaults.addStretch(1)
        defaults.addWidget(self.game)
        self.path_chip = QLabel("Finished clips land in ClipForge Videos")
        self.path_chip.setObjectName("destinationChip")
        self.path_chip.setMinimumWidth(tokens.space.xxl * 5)
        self.path_chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._path_full = "Finished clips land in ClipForge Videos"
        self.space_label = QLabel("")
        self.space_label.setObjectName("spaceLabel")
        dest_row = QHBoxLayout()
        self.choose = make_button("Change folder", "textButton")
        self.choose.setObjectName("chooseDestination")
        dest_row.addWidget(self.path_chip, 1)
        dest_row.addWidget(self.choose)
        self.more = make_button("Advanced", "textButton")
        self.more.setCheckable(True)
        self.options.max_clips.setValue(self.config.gui.default_max_clips)
        self.unlimited = make_button("As many as it finds", "textButton")
        self.unlimited.setCheckable(True)
        self.test_one = make_button("Make one test clip", "secondary")
        self.test_one.setEnabled(False)
        self.review_ratings = make_button("Review ratings", "textButton")
        self.about = make_button("About", "textButton")
        self.feedback_prompt = QLabel("Time to review your feedback.")
        self.feedback_prompt.setObjectName("hint")
        self.feedback_prompt.setWordWrap(True)
        self.feedback_prompt.hide()
        results_head = QHBoxLayout()
        self.results_title = QLabel("Clips")
        self.results_title.setObjectName("stageTitle")
        self.select_all = make_button("Select all", "textButton")
        self.export_button = make_button("Export selected", "secondary")
        self.export_button.setEnabled(False)
        self.folder_button = make_button("Open folder", "secondary")
        results_head.addWidget(self.results_title)
        results_head.addStretch(1)
        results_head.addWidget(self.select_all)
        results_head.addWidget(self.export_button)
        results_head.addWidget(self.folder_button)
        self.results = ResultsGrid(self.config)
        self.results.set_empty_text("Clips from this video will show up here after a run finds them.")
        col.addWidget(hint)
        col.addWidget(self.first_run)
        col.addWidget(self.create_chip, alignment=Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self.create_status)
        col.addWidget(self.banner)
        col.addWidget(self.next_action)
        col.addWidget(self.recover, alignment=Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self.drop)
        col.addWidget(self.start)
        col.addWidget(self.watch)
        col.addWidget(self.cancel_home)
        col.addLayout(defaults)
        col.addLayout(dest_row)
        col.addWidget(self.space_label)
        col.addWidget(self.more, alignment=Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self.options)
        col.addWidget(self.unlimited, alignment=Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self.test_one)
        col.addWidget(self.feedback_prompt)
        col.addWidget(self.review_ratings, alignment=Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self.about, alignment=Qt.AlignmentFlag.AlignLeft)
        col.addLayout(results_head)
        col.addWidget(self.results)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(column, 1)
        row.addStretch(1)
        outer.addLayout(row)
        self.choose.clicked.connect(self._pick_destination)
        self.link_input.returnPressed.connect(self._find_clips)
        self.link_input.textChanged.connect(lambda _text: self._on_source_edited())
        self.drop.urls_dropped.connect(self._take_urls)
        self.drop.files_dropped.connect(self._take_files)
        self.more.toggled.connect(self._toggle_advanced)
        self.start.clicked.connect(self._find_clips)
        self.watch.clicked.connect(self._show_progress)
        self.cancel_home.clicked.connect(self._cancel)
        self.review_ratings.clicked.connect(self._show_feedback_review)
        self.about.clicked.connect(self._show_about)
        self.unlimited.toggled.connect(self._toggle_unlimited)
        self.test_one.clicked.connect(lambda: self._begin(test=True))
        self.clip_count.valueChanged.connect(self.options.max_clips.setValue)
        self.options.max_clips.valueChanged.connect(self._sync_count_from_options)
        self.captions_toggle.toggled.connect(self._refresh_captions_state)
        self.recover.clicked.connect(self._recover_start)
        self.results.opened.connect(self._open_clip)
        self.results.selection_changed.connect(self._refresh_export)
        self.select_all.clicked.connect(lambda: self.results.select_all(True))
        self.export_button.clicked.connect(self._export_selected)
        self.folder_button.clicked.connect(self._open_destination)
        self.home_page = self._scroll(page)
        self.stack.addWidget(self.home_page)
        self.unlimited.hide()
        self.test_one.hide()
        self._refresh_captions_state(self.captions_toggle.isChecked())
        self._refresh_results_actions()
        self._set_create_state("empty")
        self._apply_tab_order()

    def _build_confirm(self) -> None:
        self.confirm = ConfirmView()
        self.confirm.back.connect(self._back_home)
        self.confirm.confirmed.connect(lambda: self._begin(test=False))
        self.confirm.test_one.connect(lambda: self._begin(test=True))
        self.confirm_page = self.confirm
        self.stack.addWidget(self.confirm_page)

    def _build_job(self) -> None:
        self.job_view = JobView(self.config)
        self._last_request: JobRequest | None = None
        self.job_view.cancel_button.clicked.connect(self._cancel)
        self.job_view.back.connect(self._back_home)
        self.job_view.go_create.connect(self._back_home)
        self.job_view.open_folder.connect(self._open_destination)
        self.job_view.open_review.connect(self._show_review)
        self.job_view.open_library.connect(self._show_library)
        self.job_view.retry.connect(self._retry)
        self.job_view.open_log.connect(self._open_log)
        self.job_page = self._scroll(self.job_view)
        self.stack.addWidget(self.job_page)

    def _game_choices(self) -> list[tuple[str, str]]:
        choices = []
        for key in self.config.games:
            label = self.config.gui.game_labels.get(key) or self.config.games[key].label or key
            choices.append((key, label))
        if "general" not in {key for key, _label in choices}:
            choices.append(("general", self.config.gui.game_labels.get("general", "Anything")))
        return choices

    def _toggle_advanced(self, open_: bool) -> None:
        self.options.setVisible(open_)
        self.unlimited.setVisible(open_)
        self.test_one.setVisible(open_)

    def _toggle_unlimited(self, checked: bool) -> None:
        self.clip_count.setEnabled(not checked)
        self.options.max_clips.setEnabled(not checked)

    def _sync_count_from_options(self, value: int) -> None:
        if value <= 0:
            self.unlimited.setChecked(True)
            return
        self.unlimited.setChecked(False)
        if self.clip_count.value() != value:
            self.clip_count.setValue(value)

    def clip_limit(self) -> int | None:
        """None means keep every moment that clears the score."""
        if self.unlimited.isChecked() or self.options.max_clips.value() == 0:
            return None
        return int(self.clip_count.value())

    def game_value(self) -> str:
        """Game profile key."""
        return str(self.game.currentData() or self.config.gui.default_game)

    def set_destination(self, path: Path) -> None:
        """Mark the folder, show free space, and enable the drop zone."""
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".clipforge_write_test"
        try:
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError:
            self._show_error(f"Cannot write to {path}. Pick another folder.")
            return
        self.destination = path
        if hasattr(self, "library"):
            self.library.set_destination(path)
        free = shutil.disk_usage(path).free
        folder = "ClipForge Videos" if path == default_files_dir() else f"ClipForge Videos in {path}"
        self._path_full = f"Finished clips land in {folder}"
        self.path_chip.setToolTip(str(path))
        self._fit_path()
        self.space_label.setText(f"{free // 1_000_000_000} GB free")
        self.drop.set_ready(True)
        self._refresh_start()
        settings = load_settings(self.config)
        settings.destination = str(path)
        save_settings(self.config, settings)
        self._refresh_first_run()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_path()

    def _fit_path(self) -> None:
        width = max(80, self.path_chip.width() - 8)
        self.path_chip.setText(self.path_chip.fontMetrics().elidedText(self._path_full, Qt.TextElideMode.ElideMiddle, width))

    def _pick_destination(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose destination folder")
        if chosen:
            self.set_destination(Path(chosen))
            settings = load_settings(self.config)
            settings.wizard_done = True
            save_settings(self.config, settings)
            self._first_run = False
            self._refresh_first_run()

    def _refresh_first_run(self) -> None:
        self.first_run.setVisible(self._first_run)

    def _refresh_start(self) -> None:
        ready = self.destination is not None and bool(self.link_input.text().strip() or self.file_paths)
        running = self._thread is not None and self._thread.isRunning()
        busy = getattr(self, "_create_busy", False)
        self.start.setEnabled(ready and not running and not busy)
        self.test_one.setEnabled(ready and not running and not busy)

    def _refresh_export(self) -> None:
        has_clips = self.results.count() > 0
        self._refresh_results_actions()
        self.export_button.setEnabled(has_clips and bool(self.results.selected()))

    def _refresh_results_actions(self) -> None:
        has_clips = self.results.count() > 0
        self.select_all.setVisible(has_clips)
        self.export_button.setVisible(has_clips)
        self.folder_button.setVisible(has_clips)

    def _refresh_captions_state(self, checked: bool) -> None:
        self.captions_state.setText("On" if checked else "Off")
        self.captions_toggle.setAccessibleDescription("Subtitles on" if checked else "Subtitles off")

    def _apply_tab_order(self) -> None:
        order = [
            self.link_input,
            self.start,
            self.clip_count,
            self.captions_toggle,
            self.game,
            self.more,
            self.choose,
            self.unlimited,
            self.test_one,
            self.review_ratings,
            self.about,
        ]
        for first, second in zip(order, order[1:]):
            self.setTabOrder(first, second)

    def _on_source_edited(self) -> None:
        if self.file_paths and self.link_input.text().strip() != self.file_paths[0]:
            self.file_paths = []
        self._refresh_start()
        if self.banner.isHidden() and not getattr(self, "_create_busy", False):
            self._set_create_state("ready" if self.start.isEnabled() or self.link_input.text().strip() else "empty")

    def _take_urls(self, urls: list[str]) -> None:
        if urls:
            self.link_input.setText(urls[0])
            self.file_paths = []
            self._clear_error()
            self._set_create_state("ready")

    def _take_files(self, files: list[str]) -> None:
        self.file_paths = files
        if files:
            self.link_input.setText(files[0])
        self._refresh_start()
        checked = check_create_source(
            self.link_input.text(),
            self.file_paths,
            self.config,
            destination_ready=self.destination is not None,
        )
        if not checked.ok:
            self._show_error(checked.reason, checked.next_action)
            self._set_create_state("invalid")
            return
        self._clear_error()
        self._set_create_state("ready")

    def _source(self) -> tuple[str, bool] | None:
        checked = check_create_source(
            self.link_input.text(),
            self.file_paths,
            self.config,
            destination_ready=self.destination is not None,
        )
        if not checked.ok:
            self._show_error(checked.reason, checked.next_action)
            self._set_create_state("invalid" if self.link_input.text().strip() or self.file_paths else "empty")
            return None
        return str(checked.source), checked.is_url

    def _set_create_state(self, state: str, detail: str = "") -> None:
        """Show the Create end or in-progress line for empty, ready, checking, starting, or invalid."""
        self._create_state = state
        if state == "empty":
            self.create_chip.set_tone("idle", "Ready")
            self.create_status.setText("Paste a Twitch link or drop a video, then press Find clips.")
        elif state == "ready":
            self.create_chip.set_tone("idle", "Ready")
            self.create_status.setText("Find clips checks the source, then Working shows the run.")
        elif state == "validating":
            self.create_chip.set_tone("running", "Checking")
            self.create_status.setText(detail or "Checking the link or video.")
        elif state == "starting":
            self.create_chip.set_tone("running", "Starting")
            self.create_status.setText(detail or "Starting. Working shows the run.")
        elif state == "invalid":
            self.create_chip.set_tone("failed", "Needs a fix")
            self.create_status.setText(detail or "The start box needs a Twitch VOD link or a video file.")
        elif state == "running":
            self.create_chip.set_tone("running", "Working")
            self.create_status.setText("A run is in progress. Open Working to watch it, or cancel.")
        else:
            self.create_chip.set_tone("idle", "Ready")
            self.create_status.setText(detail)

    def _recover_start(self) -> None:
        self.link_input.setFocus()
        self.link_input.selectAll()

    def _open_destination(self) -> None:
        if self.destination is None:
            return
        import subprocess

        subprocess.run(["open", str(self.destination)], check=False)

    def _show_about(self) -> None:
        dialog = AboutDialog(self)
        dialog.exec()

    def _on_tab(self, key: str) -> None:
        """Show the page for a top-level tab."""
        if key == "working":
            self.stack.setCurrentWidget(self.job_page)
            return
        if key == "library":
            self._show_library()
            return
        self._back_home()

    def _show_library(self) -> None:
        """Open the Library tab from Working or the tab bar."""
        self.shell.tabs.select("library")
        if self.destination is not None:
            self.library.set_destination(self.destination)
        else:
            self.library.reload()
        self.stack.setCurrentWidget(self.library_page)

    def _back_home(self) -> None:
        if hasattr(self, "_preview_token"):
            self._preview_token += 1
        self._refresh_feedback_prompt()
        self.shell.tabs.select("create")
        self.stack.setCurrentWidget(self.home_page)

    def _show_progress(self) -> None:
        self.shell.tabs.select("working")
        self.stack.setCurrentWidget(self.job_page)

    def _show_feedback_review(self) -> None:
        self.feedback_review.refresh()
        self.feedback_prompt.hide()
        self.stack.setCurrentWidget(self.feedback_review_page)

    def _refresh_feedback_prompt(self) -> None:
        due = FeedbackStore(self.config).due_for_review()
        self.feedback_prompt.setVisible(due)

    def _show_review(self) -> None:
        if self.destination is not None:
            self.overview.load_folder(self.destination)
        self.stack.setCurrentWidget(self.overview_page)

    def _back_from_review(self) -> None:
        """Return to the screen that opened the editor."""
        if self._review_return == "overview":
            self.stack.setCurrentWidget(self.overview_page)
            return
        self._back_home()

    def _latest_run_dir(self) -> Path | None:
        """Newest run folder for the chosen destination, including the app cache."""
        if self.destination is None:
            return None
        from clipforge.core.overview import latest_run_folder

        return latest_run_folder(self.destination)

    def _open_clip_in_editor(self, metadata_path: str) -> None:
        """Open one clip from the overview in the review editor."""
        self._review_return = "overview"
        target = Path(metadata_path)
        self.review.load_folder(self.overview.run_dir or target.parent)
        for row in range(self.review.list.count()):
            item = self.review.list.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == str(target):
                self.review.list.setCurrentRow(row)
                break
        self.stack.setCurrentWidget(self.review_page)

    def _rerender_from_overview(self, metadata_path: str) -> None:
        """Re-render the one clip whose hook or captions changed on the overview."""
        from clipforge.core.errors import ClipForgeError
        from clipforge.core.pipeline import rerender_clip

        path = Path(metadata_path)
        self.overview.status.setText("Re-rendering this clip…")
        try:
            rerender_clip(self.config, path)
        except ClipForgeError as exc:
            self.overview.status.setText(exc.user_message)
            return
        clip_id = _clip_id_of(path)
        if clip_id is not None:
            self.overview.refresh_clip(clip_id)
        self.overview.status.setText("Re-render finished.")

    def _rerender_many_from_overview(self, paths: list) -> None:
        """Re-render every clip after one caption spot was applied to all."""
        from clipforge.core.errors import ClipForgeError
        from clipforge.core.pipeline import rerender_clip

        failed = 0
        for text in paths:
            self.overview.status.setText(f"Re-rendering {Path(str(text)).name}…")
            QApplication.processEvents()
            try:
                rerender_clip(self.config, Path(str(text)))
            except ClipForgeError:
                failed += 1
        if self.destination is not None:
            self.overview.load_folder(self.destination)
        if failed:
            self.overview.status.setText(f"{failed} clip{'s' if failed != 1 else ''} could not be re-rendered.")
        else:
            self.overview.status.setText("Every clip uses the new caption spot.")

    def _export_files(self, files: list) -> None:
        """Copy the chosen clip videos into a folder the user picks."""
        import shutil

        chosen = QFileDialog.getExistingDirectory(self, "Download clips", str(self.destination or Path.home()))
        if not chosen:
            return
        copied = 0
        for text in files:
            source = Path(str(text))
            if source.is_file():
                shutil.copy2(source, Path(chosen) / source.name)
                copied += 1
        self.overview.status.setText(f"Downloaded {copied} file{'s' if copied != 1 else ''}." if copied else "Nothing was downloaded.")

    def _open_clip(self, clip_id: int) -> None:
        card = self.results.card(clip_id)
        if card is None or self.destination is None:
            return
        self._review_return = "home"
        run = self._latest_run_dir()
        self.review.load_folder(run or self.destination)
        target = card.review_path()
        if target:
            for row in range(self.review.list.count()):
                item = self.review.list.item(row)
                if item is not None and str(item.data(Qt.ItemDataRole.UserRole)) == target:
                    self.review.list.setCurrentItem(item)
                    break
        self.stack.setCurrentWidget(self.review_page)

    def _find_clips(self) -> None:
        self._begin(test=False)

    def _begin(self, test: bool = False) -> None:
        self._create_busy = True
        self._refresh_start()
        self._set_create_state("validating")
        QApplication.processEvents()
        found = self._source()
        if found is None:
            self._create_busy = False
            self._refresh_start()
            return
        source, is_url = found
        self._set_create_state("starting")
        QApplication.processEvents()
        game = self.game_value()
        login = self.options.streamer.text().strip() or None
        if not is_url and not login:
            login = self.config.gui.local_streamer_fallback
        options = JobOptions(
            mode="local_analysis" if not is_url else self.options.mode_value(),  # type: ignore[arg-type]
            min_length_s=self._length_override(self.options.min_length.value(), self.config.selection.clip_min_s, game),
            max_length_s=self._length_override(self.options.max_length.value(), self.config.selection.clip_max_s, game),
            game=game,
            test_one=test,
            max_clips=3 if test else self.clip_limit(),
            sensitivity=self.options.sensitivity.value(),
            caption_style=self.options.caption_style.currentText(),
            captions_enabled=self.options.captions.isChecked(),
            outro_enabled=self.options.outro.isChecked(),
            outro_duration_s=self.options.outro_seconds.value(),
            llm_provider=self.options.llm_value(),  # type: ignore[arg-type]
            streamer_login=login,
            focus_windows=[],
            background_music=self.options.music.enabled.isChecked(),
            music_level=self.options.music.music_gain(),
            source_audio_level=self.options.music.source_gain(),
        )
        if is_url:
            request = JobRequest(destination=str(self.destination), url=source, files=[], options=options)
        else:
            request = JobRequest(destination=str(self.destination), url=None, files=[source], options=options)
        self._clear_error()
        self.results.clear()
        self.results.set_empty_text("Looking through the video. Clips will appear here as they are ready.")
        self.job_view.reset()
        self._started = time.monotonic()
        self._clock.start()
        self.watch.show()
        self.cancel_home.show()
        self._set_create_state("running")
        self._create_busy = False
        self.shell.tabs.select("working")
        self.stack.setCurrentWidget(self.job_page)
        self.start.setEnabled(False)
        self.test_one.setEnabled(False)
        settings = load_settings(self.config)
        settings.wizard_done = True
        save_settings(self.config, settings)
        self._first_run = False
        self._refresh_first_run()
        self._last_request = request
        self._thread = _RunThread(self.config, request)
        self._thread.event.connect(self._on_event)
        self._thread.failed.connect(self._failed)
        self._thread.finished_ok.connect(self._done)
        self._thread.start()

    def _retry(self) -> None:
        """Start the last request again from Working."""
        if self._last_request is None:
            self._back_home()
            return
        if self._thread is not None and self._thread.isRunning():
            return
        request = self._last_request
        self.results.clear()
        self.results.set_empty_text("Looking through the video. Clips will appear here as they are ready.")
        self.job_view.reset()
        self._started = time.monotonic()
        self._clock.start()
        self.watch.show()
        self.cancel_home.show()
        self.shell.tabs.select("working")
        self.stack.setCurrentWidget(self.job_page)
        self.start.setEnabled(False)
        self.test_one.setEnabled(False)
        self._thread = _RunThread(self.config, request)
        self._thread.event.connect(self._on_event)
        self._thread.failed.connect(self._failed)
        self._thread.finished_ok.connect(self._done)
        self._thread.start()

    def _log_path(self) -> str:
        from clipforge.core.paths import cache_dir

        return str(cache_dir(self.config.paths.settings_dirname) / "clipforge.log")

    def _open_log(self) -> None:
        """Reveal the run log. Failed jobs stay on Working and point here."""
        import subprocess

        path = self._log_path()
        subprocess.run(["open", "-R", path], check=False)

    def _on_event(self, event: object) -> None:
        if isinstance(event, ProgressEvent):
            self.job_view.add_event(event)
            for card in cards_from_event(event, self.config):
                self.results.upsert(card)
            self._refresh_export()

    def _length_override(self, value: float, default: float, game: str) -> float | None:
        """Leave the game profile in charge until the length box is actually changed."""
        if game != "general" and abs(value - default) < 0.05:
            return None
        return value

    def _tick(self) -> None:
        elapsed = time.monotonic() - self._started
        self.job_view.set_elapsed(elapsed)

    def _cancel(self) -> None:
        self.job_view.mark_cancelling()
        self.cancel_home.setEnabled(False)
        if self._thread is not None:
            self._thread.cancel()
            return
        from clipforge.core.ffmpeg import kill_running
        from clipforge.ingest.downloader import request_cancel

        request_cancel()
        kill_running()

    def _failed(self, message: str) -> None:
        self._clock.stop()
        self.cancel_home.hide()
        self.cancel_home.setEnabled(True)
        self._refresh_start()
        if message == "Cancelled.":
            self.job_view.mark_cancelled()
            self.results.set_empty_text("The run was cancelled. Paste a link when you want to try again.")
            self._show_error("The run was cancelled.", "Paste a Twitch link or drop a video, then press Find clips.")
            self._set_create_state("invalid", "The run was cancelled.")
            self.shell.tabs.select("working")
            self.stack.setCurrentWidget(self.job_page)
            return
        self.job_view.mark_failed(message, log_path=self._log_path())
        self._show_error(message, "Open Working for the failed end, or go back to Create and try another source.")
        self._set_create_state("invalid", message)
        self.shell.tabs.select("working")
        self.stack.setCurrentWidget(self.job_page)

    def _rerender_captions(self, metadata_path: str) -> None:
        """Re-encode the open clip with the editor overrides."""
        from clipforge.core.errors import ClipForgeError
        from clipforge.core.pipeline import rerender_clip

        path = Path(metadata_path)
        self.review.status.setText("Re-rendering this clip…")
        self.review.rerender.setEnabled(False)
        try:
            rerender_clip(self.config, path)
        except ClipForgeError as exc:
            self._show_error(exc.user_message)
            QMessageBox.warning(self, "ClipForge", exc.user_message)
            self.review.status.setText(exc.user_message)
        else:
            self.job_view.detail.setText("This clip was rendered again.")
            self.review.status.setText("Re-render finished.")
            self.review.reload_current()
        finally:
            self.review.rerender.setEnabled(True)

    def _export_clip(self, metadata_path: str) -> None:
        """Copy the selected platform files to a folder the user picks."""
        from clipforge.core.pipeline import export_clip_files

        chosen = QFileDialog.getExistingDirectory(self, "Export clip", str(self.destination or Path.home()))
        if not chosen:
            return
        copied = export_clip_files(Path(metadata_path), Path(chosen))
        if not copied:
            QMessageBox.warning(self, "ClipForge", "Nothing was exported. Re-render the clip first.")
            return
        self.review.status.setText(f"Exported {len(copied)} file{'s' if len(copied) != 1 else ''}.")

    def _done(self, _source: str) -> None:
        self._clock.stop()
        elapsed = time.monotonic() - self._started
        if self.destination is not None:
            run = self._latest_run_dir()
            self.review.load_folder(run or self.destination)
            self.overview.load_folder(self.destination)
            if self.results.count() == 0:
                for card in cards_from_folder(self.destination, self.config):
                    self.results.upsert(card)
            self.library.set_destination(self.destination)
        self._refresh_export()
        self.job_view.mark_done(clip_count=self.results.count())
        self.job_view.set_elapsed(elapsed)
        self.job_view.cancel_button.setEnabled(False)
        self.cancel_home.hide()
        self.cancel_home.setEnabled(True)
        self._refresh_start()
        self._clear_error()
        self._set_create_state("ready" if self.link_input.text().strip() else "empty")
        if self.results.count() == 0:
            self.results.set_empty_text("No clips cleared the score this time. Try Advanced and raise how many clips, or pick another video.")
        if self.overview.clips():
            self.stack.setCurrentWidget(self.overview_page)
        else:
            self.shell.tabs.select("working")
            self.stack.setCurrentWidget(self.job_page)

    def _download_library_item(self, video: str) -> None:
        """Copy one library clip to a folder the user picks."""
        source = Path(video)
        if not source.is_file():
            self.library.toast.show_message("That clip file is missing.")
            return
        chosen = QFileDialog.getExistingDirectory(self, "Download clip", str(self.destination or Path.home()))
        if not chosen:
            return
        shutil.copy2(source, Path(chosen) / source.name)
        self.library.toast.show_message(f"Downloaded {source.name}.")

    def _export_selected(self) -> None:
        chosen = self.results.selected()
        if not chosen or self.destination is None:
            self._show_error("Check the clips you want to export.")
            return
        folder = self.destination / self.config.gui.export_folder_name
        folder.mkdir(parents=True, exist_ok=True)
        copied = 0
        for card in chosen:
            for source in card.export_files():
                target = folder / source.name
                if target.exists():
                    target = folder / f"{source.parent.name}_{source.name}"
                shutil.copy2(source, target)
                copied += 1
        if copied == 0:
            self._show_error("Those clips are not ready to export yet.")
            return
        self._clear_error()
        self.banner.setObjectName("hint")
        self.banner.setText(f"Copied {copied} files to {folder}.")
        self.banner.show()
        import subprocess

        subprocess.run(["open", str(folder)], check=False)

    def _show_error(self, message: str, next_action: str = "Paste a Twitch link or drop a video, then press Find clips.") -> None:
        self.banner.setObjectName("errorBanner")
        self.banner.setText(message)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner.show()
        self.next_action.setText(next_action)
        self.next_action.show()
        self.recover.setText("Fix the start box")
        fit_labeled_button(self.recover)
        self.recover.show()

    def _clear_error(self) -> None:
        self.banner.clear()
        self.banner.hide()
        self.next_action.clear()
        self.next_action.hide()
        self.recover.hide()


def _clip_id_of(metadata_path: Path) -> int | None:
    """Clip id stored in a clip JSON, or None when the file cannot be read."""
    import json

    try:
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = payload.get("clip_id") if isinstance(payload, dict) else None
    return int(value) if isinstance(value, int) else None


def launch(config: AppConfig | None = None) -> None:
    """Start the Qt application. A second launch focuses the first window."""
    import sys

    from PySide6.QtWidgets import QApplication

    from clipforge.core.config import load_config
    from clipforge.gui.single_instance import InstanceGuard, prepare_runtime

    prepare_runtime()
    app = QApplication.instance() or QApplication(sys.argv)
    from clipforge.core.paths import purge_stale_cache
    from clipforge.gui.fonts import load_ui_fonts
    from clipforge.gui.logo import logo_pixmap
    from clipforge.gui.tokens import load_tokens

    loaded = config or load_config()
    guard = InstanceGuard(loaded.paths.settings_dirname)
    if not guard.acquire():
        guard.notify_existing()
        return
    app.aboutToQuit.connect(guard.release)
    app._clipforge_instance = guard  # type: ignore[attr-defined]
    purge_stale_cache(loaded.paths.settings_dirname, loaded.paths.cache_keep_s)
    load_ui_fonts()
    app.setStyleSheet(style_sheet())
    app.setWindowIcon(logo_pixmap(load_tokens().logo.icon_px))
    window = MainWindow(loaded)
    guard.bind_window(window)
    window.show()
    app.exec()
