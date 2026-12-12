"""Library grouping, search, preview, missing files, and large-list paging."""

from __future__ import annotations

import os
import time
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QApplication, QMessageBox

from clipforge.core.library import (
    SORT_LONGEST,
    SORT_TITLE,
    grouped_items,
    list_library,
    matches_query,
    sort_items,
)
from clipforge.core.models import ClipMetadata
from clipforge.gui.main_window import MainWindow
from clipforge.gui.tokens import load_tokens
from clipforge.output.layout import videos_root


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _clip(
    folder: Path,
    name: str,
    title: str,
    *,
    streamer: str = "tester",
    vod_id: str = "111",
    duration: float = 12,
    thumb: bool = False,
    mtime: float | None = None,
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / f"{name}.mp4"
    video.write_bytes(b"clip")
    meta = ClipMetadata(
        clip_id=1,
        platform="shared",
        vod_id=vod_id,
        streamer=streamer,
        source_start="0:00",
        source_end="0:12",
        source_start_s=0,
        source_end_s=duration,
        clip_length_s=duration,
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
    if thumb:
        Image.new("RGB", (48, 86), (255, 106, 42)).save(video.with_suffix(".jpg"))
    if mtime is not None:
        os.utime(video, (mtime, mtime))
        os.utime(video.with_suffix(".json"), (mtime, mtime))
    return video


def test_library_groups_search_and_sort(tmp_path) -> None:
    folder = videos_root(tmp_path)
    now = time.time()
    _clip(folder, "a", "Alpha clutch", streamer="raze", vod_id="10", duration=8, mtime=now - 20)
    _clip(folder, "b", "Beta spray", streamer="raze", vod_id="10", duration=20, mtime=now - 10)
    _clip(folder, "c", "Gamma hold", streamer="jett", vod_id="22", duration=5, mtime=now)
    items = list_library(tmp_path)
    assert [item.title for item in sort_items(items, SORT_TITLE)] == ["Alpha clutch", "Beta spray", "Gamma hold"]
    assert sort_items(items, SORT_LONGEST)[0].title == "Beta spray"
    assert matches_query(items[0], "gamma") or any(matches_query(item, "gamma") for item in items)
    groups = grouped_items(sort_items(items, SORT_TITLE))
    labels = [label for _key, label, _members in groups]
    assert "raze · VOD 10" in labels
    assert "jett · VOD 22" in labels


def test_library_groups_and_search_on_screen(tmp_path, app_config) -> None:
    _app()
    folder = videos_root(tmp_path)
    _clip(folder, "a", "Alpha clutch", streamer="raze", vod_id="10", thumb=True)
    _clip(folder, "b", "Gamma hold", streamer="jett", vod_id="22")
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    window.library.reload()
    headings = [widget.text() for widget in window.library.host.findChildren(type(window.library.status)) if widget.objectName() == "clipTitle"]
    assert any("VOD 10" in text for text in headings)
    assert any("VOD 22" in text for text in headings)
    assert window.library.cards()[0].thumb.pixmap() is not None or window.library.cards()[0].thumb.text()
    window.library.search.setText("gamma")
    assert len(window.library.cards()) == 1
    assert window.library.cards()[0].title.text() == "Gamma hold"
    window.library.search.setText("no-such-clip")
    assert window.library.empty.title.text() == "No matching clips"
    assert window.library.cards() == []
    window.library.search.clear()
    assert len(window.library.cards()) == 2


def test_library_preview_and_missing_file(tmp_path, app_config) -> None:
    _app()
    folder = videos_root(tmp_path)
    video = _clip(folder, "live", "Big Play Here", thumb=True)
    missing_json = folder / "ghost.json"
    meta = ClipMetadata.model_validate_json(video.with_suffix(".json").read_text(encoding="utf-8"))
    missing_json.write_text(
        meta.model_copy(update={"hook_title": "Lost Clip", "files": {"mp4": str(folder / "ghost.mp4")}}).model_dump_json(indent=2)
        + "\n",
        encoding="utf-8",
    )
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    window.library.reload()
    titles = {card.title.text() for card in window.library.cards()}
    assert "Big Play Here" in titles
    assert "Lost Clip" in titles
    live = next(card for card in window.library.cards() if card.title.text() == "Big Play Here")
    window.library.open_clip(str(live.item.video))
    assert not window.library.preview.isHidden()
    assert window.library.preview.title.text() == "Big Play Here"
    assert window.library.preview.play.isEnabled()
    ghost = next(card for card in window.library.cards() if card.title.text() == "Lost Clip")
    assert ghost.item.missing
    assert ghost.play.isEnabled() is False
    assert ghost.download.isEnabled() is False
    window.library.open_clip(str(ghost.item.video))
    assert window.library.preview.failure.title.text() == "This clip file is missing"
    assert window.library.preview.play.isEnabled() is False
    window.library._download(str(ghost.item.video))
    assert "missing" in window.library.toast.label.text().lower()


def test_library_large_list_pages(tmp_path, app_config) -> None:
    _app()
    folder = videos_root(tmp_path)
    page = load_tokens().library.page_size
    for index in range(page + 3):
        _clip(folder, f"clip{index:03d}", f"Clip {index:03d}", vod_id="99")
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    window.library.reload()
    assert len(window.library.cards()) == page
    assert not window.library.more.isHidden()
    assert "Showing" in window.library.status.text()
    window.library.show_more()
    assert len(window.library.cards()) == page + 3
    assert window.library.more.isHidden()


def test_library_keep_refits_and_delete_undo(tmp_path, app_config, monkeypatch) -> None:
    _app()
    folder = videos_root(tmp_path)
    _clip(folder, "first", "Big Play Here")
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    window.library.reload()
    card = window.library.cards()[0]
    key = str(card.item.video)
    window.library._keep(key)
    kept = window.library.cards()[0]
    assert kept.keep.text() == "Kept"
    assert kept.keep.width() >= kept.keep.fontMetrics().horizontalAdvance("Kept")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes))
    window.library._delete(str(window.library.cards()[0].item.video))
    assert window.library.cards() == []
    assert not window.library.toast.isHidden()
    window.library.undo_delete()
    assert len(window.library.cards()) == 1


def test_library_actions_fit_at_minimum_window(tmp_path, app_config) -> None:
    app = _app()
    folder = videos_root(tmp_path)
    _clip(folder, "small", "Big Play Here")
    window = MainWindow(app_config, skip_wizard=True)
    window.setMinimumSize(app_config.gui.window_min_width, app_config.gui.window_min_height)
    window.resize(window.minimumWidth(), window.minimumHeight())
    window.show()
    window.set_destination(tmp_path)
    window.shell.tabs.buttons["library"].click()
    app.processEvents()
    card = window.library.cards()[0]
    assert card.keep.text() == "Keep"
    assert card.keep.width() + 1 >= card.keep.fontMetrics().horizontalAdvance("Keep")
    assert card.download.accessibleName() == "Download"
    assert card.download.toolTip() == "Download"
    assert card.width() >= card.required_action_width()
    assert card.keep.width() >= card.keep.minimumWidth()
    assert card.download.width() >= card.download.minimumWidth()
    window.library.scroll.ensureWidgetVisible(card.keep)
    app.processEvents()
    keep_top = card.keep.mapTo(window, card.keep.rect().topLeft())
    download_top = card.download.mapTo(window, card.download.rect().topLeft())
    assert 0 <= keep_top.y() and keep_top.y() + card.keep.height() <= window.height()
    assert 0 <= download_top.x() and download_top.x() + card.download.width() <= window.width()
    window.library.open_clip(str(card.item.video))
    app.processEvents()
    assert window.library.preview.play.width() >= window.library.preview.play.minimumWidth()
    assert window.library.preview.download.accessibleName() == "Download"
