"""Design system, tabs, library states, and clip action buttons."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from clipforge.core.library import list_library, rename_item
from clipforge.core.models import ClipMetadata
from clipforge.gui.logo import LogoMark, logo_font, logo_icon, render_logo
from clipforge.gui.main_window import MainWindow
from clipforge.gui.tokens import contrast_ratio, load_tokens
from clipforge.gui.widgets import download_button, keep_button
from clipforge.output.layout import videos_root


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _library_clip(folder: Path, name: str, title: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / f"{name}.mp4"
    video.write_bytes(b"clip")
    meta = ClipMetadata(
        clip_id=1,
        platform="shared",
        streamer="tester",
        source_start="0:00",
        source_end="0:12",
        source_start_s=0,
        source_end_s=12,
        clip_length_s=12,
        outro_length_s=0,
        virality_score=8.0,
        reasons=["loud"],
        biggest_retention_risk="none",
        primary_category="funny",
        categories=["funny"],
        platform_fit={"shared": 8},
        hook_title=title,
        layout="blur_fill",
        files={"mp4": str(video)},
    )
    video.with_suffix(".json").write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return video


def test_tokens_meet_aa_contrast() -> None:
    tokens = load_tokens()
    color = tokens.color
    assert contrast_ratio(color.text, color.bg) >= 4.5
    assert contrast_ratio(color.text_muted, color.bg) >= 4.5
    assert contrast_ratio(color.accent_text, color.accent) >= 4.5
    assert contrast_ratio(color.disabled_text, color.disabled_bg) >= 4.5
    assert contrast_ratio(color.error_text, color.error_bg) >= 4.5
    assert contrast_ratio(color.warning_text, color.warning) >= 4.5


def test_logo_uses_times_or_fallback() -> None:
    _app()
    font = logo_font(24)
    family = font.family()
    tokens = load_tokens()
    assert family in {tokens.logo.font_family, *tokens.logo.fallback_families}
    image = render_logo(64)
    assert image.width() == 64
    assert not image.isNull()


def test_logo_is_only_the_orange_circle() -> None:
    _app()
    tokens = load_tokens()
    size = 128
    image = render_logo(size)
    assert image.pixelColor(0, 0).alpha() == 0
    assert image.pixelColor(size - 1, 0).alpha() == 0
    assert image.pixelColor(0, size - 1).alpha() == 0
    assert image.pixelColor(size - 1, size - 1).alpha() == 0
    center = image.pixelColor(size // 2, size // 2)
    assert center.alpha() == 255
    assert center.red() > 200
    opaque = []
    grey = 0
    for y in range(size):
        for x in range(size):
            color = image.pixelColor(x, y)
            if color.alpha() < 16:
                continue
            opaque.append((x, y))
            if abs(color.red() - color.green()) < 18 and abs(color.green() - color.blue()) < 18 and color.red() > 80:
                grey += 1
    assert grey == 0
    xs = [x for x, _y in opaque]
    ys = [y for _x, y in opaque]
    width = max(xs) - min(xs) + 1
    height = max(ys) - min(ys) + 1
    assert 0.84 * size <= width <= 0.96 * size
    assert 0.84 * size <= height <= 0.96 * size
    assert abs(tokens.logo.fill_ratio - 0.90) < 1e-6
    mark = LogoMark()
    grab = mark.grab().toImage()
    assert grab.pixelColor(0, 0).alpha() == 0
    icon = logo_icon(64)
    pix = icon.pixmap(64, 64).toImage()
    assert pix.pixelColor(0, 0).alpha() == 0


def test_tabs_switch_create_working_library(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    assert window.stack.currentWidget() is window.home_page
    assert window.version_eyebrow.text()
    assert window.shell.header.title.text() == "ClipForge"
    assert window.captions_toggle.text() == "Subtitles"
    window.shell.tabs.buttons["working"].click()
    assert window.stack.currentWidget() is window.job_page
    window.shell.tabs.buttons["library"].click()
    assert window.stack.currentWidget() is window.library_page
    window.shell.tabs.buttons["create"].click()
    assert window.stack.currentWidget() is window.home_page


def test_library_empty_loading_and_failure(tmp_path, app_config, monkeypatch) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.library.set_destination(None)
    assert window.library.empty.title.text() == "No folder yet"
    window.set_destination(tmp_path)
    window.library.reload()
    assert window.library.empty.title.text() == "No clips yet"
    assert window.library.empty.isVisible() or not window.library.empty.isHidden()

    def boom(_destination):
        raise OSError("unreadable")

    monkeypatch.setattr("clipforge.gui.library_view.library.list_library", boom)
    window.library.reload()
    assert window.library.empty.title.text() == "Library could not be read"


def test_library_rename_and_trash_undo(tmp_path, app_config, monkeypatch) -> None:
    _app()
    folder = videos_root(tmp_path)
    video = _library_clip(folder, "first", "Big Play Here")
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    window.library.reload()
    assert len(window.library.cards()) == 1
    item = list_library(tmp_path)[0]
    renamed = rename_item(item, "Chat Lost It")
    assert renamed.video.is_file()
    assert not video.exists()
    window.library.reload()
    assert window.library.cards()[0].title.text() == "Chat Lost It"
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes))
    key = str(window.library.cards()[0].item.video)
    window.library._delete(key)
    assert window.library.cards() == []
    assert not window.library.toast.isHidden()
    window.library.undo_delete()
    assert len(window.library.cards()) == 1


def test_working_done_and_failed_end_states(app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.job_view.reset()
    assert window.job_view.status_chip.text() == "Working"
    assert window.job_view.review_button.isEnabled() is False
    window.job_view.mark_done()
    assert window.job_view.status_chip.text() == "Done"
    assert window.job_view.review_button.isEnabled() is True
    window.job_view.mark_failed("The video could not be opened.")
    assert window.job_view.status_chip.text() == "Failed"
    assert window.job_view.detail.text() == "The video could not be opened."
    window.job_view.mark_cancelled()
    assert window.job_view.status_chip.text() == "Cancelled"


def test_keep_and_download_do_not_truncate_at_small_window(tmp_path, app_config) -> None:
    app = _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.setMinimumSize(app_config.gui.window_min_width, app_config.gui.window_min_height)
    window.resize(window.minimumWidth(), window.minimumHeight())
    window.show()
    app.processEvents()
    keep = keep_button()
    download = download_button()
    window.home_page.widget().layout().addWidget(keep)
    window.home_page.widget().layout().addWidget(download)
    app.processEvents()
    assert keep.text() == "Keep"
    assert keep.width() >= keep.fontMetrics().horizontalAdvance("Keep")
    assert keep.minimumWidth() >= keep.sizeHint().width() or keep.width() >= keep.minimumWidth()
    assert download.accessibleName() == "Download"
    assert download.toolTip() == "Download"
    assert download.width() >= download.minimumWidth()
    folder = videos_root(tmp_path)
    _library_clip(folder, "small", "Big Play Here")
    window.set_destination(tmp_path)
    window.shell.tabs.buttons["library"].click()
    app.processEvents()
    card = window.library.cards()[0]
    assert card.keep.text() == "Keep"
    assert card.keep.width() + 1 >= card.keep.fontMetrics().horizontalAdvance("Keep")
    assert card.download.accessibleName() == "Download"
    assert card.download.toolTip() == "Download"
    assert card.keep.width() >= card.keep.minimumWidth()
    assert card.download.width() >= card.download.minimumWidth()
    assert card.width() >= card.required_action_width()
    assert "facebook" not in json.dumps(list(window.review.platforms))
    assert window.review.platforms == {}


def test_overview_keep_and_download_fit_at_small_window(tmp_path, app_config) -> None:
    from clipforge.core.models import ClipMetadata

    app = _app()
    run = tmp_path / "tester_123_20261212"
    folder = run / "shared"
    folder.mkdir(parents=True)
    video = folder / "001_shared.mp4"
    video.write_bytes(b"clip")
    meta = ClipMetadata(
        clip_id=1,
        platform="shared",
        streamer="tester",
        source_start="0:00",
        source_end="0:12",
        source_start_s=0,
        source_end_s=12,
        clip_length_s=12,
        outro_length_s=0,
        virality_score=8.0,
        reasons=["loud"],
        biggest_retention_risk="none",
        primary_category="funny",
        categories=["funny"],
        platform_fit={"shared": 8},
        hook_title="Big Play Here",
        layout="blur_fill",
        files={"mp4": str(video)},
    )
    (folder / "001_shared.json").write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (run / "run_summary.json").write_text("{}\n", encoding="utf-8")
    window = MainWindow(app_config, skip_wizard=True)
    window.setMinimumSize(
        max(app_config.gui.window_min_width, app_config.editor.window_min_width),
        max(app_config.gui.window_min_height, app_config.editor.window_min_height),
    )
    window.resize(window.minimumWidth(), window.minimumHeight())
    window.show()
    window.set_destination(tmp_path)
    window.overview.load_folder(tmp_path)
    window.stack.setCurrentWidget(window.overview_page)
    app.processEvents()
    tile = window.overview.tile(1)
    assert tile is not None
    assert tile.keep.text() == "Keep"
    assert tile.keep.width() >= tile.keep.fontMetrics().horizontalAdvance("Keep")
    assert tile.keep.width() >= tile.keep.minimumWidth()
    assert tile.download.accessibleName() == "Download"
    assert tile.download.toolTip() == "Download"
    assert tile.download.width() >= tile.download.minimumWidth()
    row = tile.keep.minimumWidth() + tile.download.minimumWidth() + tile.delete.minimumWidth()
    assert tile.width() >= row
    window.overview.scroll.ensureWidgetVisible(tile.keep)
    app.processEvents()
    keep_top = tile.keep.mapTo(window, tile.keep.rect().topLeft())
    download_top = tile.download.mapTo(window, tile.download.rect().topLeft())
    assert 0 <= keep_top.y() and keep_top.y() + tile.keep.height() <= window.height()
    assert 0 <= download_top.x() and download_top.x() + tile.download.width() <= window.width()
    tile.keep.setText("Kept")
    from clipforge.gui.widgets import fit_labeled_button

    fit_labeled_button(tile.keep)
    tile._fit_action_width(app_config)
    app.processEvents()
    assert tile.keep.width() >= tile.keep.fontMetrics().horizontalAdvance("Kept")
    assert tile.width() >= tile.keep.minimumWidth() + tile.download.minimumWidth() + tile.delete.minimumWidth()
