"""Video overview: clip listing, keep and delete with trash, hook edits, and one caption spot."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from clipforge.core import clip_trash, overview
from clipforge.core.models import ClipMetadata, TextPlacement
from clipforge.gui.main_window import MainWindow
from clipforge.gui.overview_view import OverviewView


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _write_clip(run: Path, clip_id: int, platform: str, hook: str, score: float) -> Path:
    folder = run / platform
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{clip_id:03d}_{platform}"
    mp4 = folder / f"{stem}.mp4"
    mp4.write_bytes(b"\x00" * 64)
    (folder / f"{stem}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    (folder / f"{stem}.srt").write_text("1\n", encoding="utf-8")
    (folder / f"{stem}_post.txt").write_text(hook, encoding="utf-8")
    metadata = ClipMetadata(
        clip_id=clip_id,
        platform=platform,
        streamer="tester",
        source_start="0:10",
        source_end="0:40",
        source_start_s=10,
        source_end_s=40,
        clip_length_s=30,
        outro_length_s=3,
        virality_score=score,
        reasons=["loud", "chat spike"],
        biggest_retention_risk="slow open",
        primary_category="funny",
        categories=["funny"],
        platform_fit={platform: 8.0},
        hook_title=hook,
        layout="blur_fill",
        words=[{"text": "hello", "start": 0.0, "end": 0.4, "index": 0}],
        files={"mp4": str(mp4), "json": str(folder / f"{stem}.json")},
    )
    path = folder / f"{stem}.json"
    path.write_text(metadata.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def run_dir(tmp_path) -> Path:
    run = tmp_path / "tester_123_20261212"
    run.mkdir()
    (run / "run_summary.json").write_text("{}", encoding="utf-8")
    _write_clip(run, 1, "tiktok", "Big Play Here", 8.4)
    _write_clip(run, 1, "instagram_reels", "Big Play Here", 8.4)
    _write_clip(run, 2, "tiktok", "Chat Lost It", 6.1)
    _write_clip(run, 3, "tiktok", "Wild Ending Clip", 5.2)
    return run


def test_load_groups_platforms_and_finds_latest_run(run_dir, tmp_path) -> None:
    clips = overview.load_clips(run_dir)
    assert [clip.clip_id for clip in clips] == [1, 2, 3]
    assert clips[0].platforms == ["instagram_reels", "tiktok"]
    assert clips[0].thumb and clips[0].thumb.endswith(".jpg")
    assert clips[0].duration_s == 33
    assert clips[0].review_path().endswith(".json")
    assert overview.latest_run_folder(tmp_path) == run_dir
    assert overview.is_run_folder(run_dir)


def test_destination_of_videos_finds_the_cache_run(tmp_path, app_config) -> None:
    from clipforge.core.paths import cache_dir

    dest = tmp_path / "videos"
    dest.mkdir()
    (dest / "Shroud_stream2956233994_TikTok1.mp4").write_bytes(b"clip")
    job = cache_dir(app_config.paths.settings_dirname) / "jobs" / "job-overview"
    job.mkdir(parents=True)
    (job / "run_summary.json").write_text("{}", encoding="utf-8")
    platform = job / "tiktok"
    platform.mkdir()
    video = dest / "Shroud_stream2956233994_TikTok1.mp4"
    metadata = ClipMetadata(
        clip_id=1,
        platform="tiktok",
        streamer="Shroud",
        source_start="0:10",
        source_end="0:18",
        source_start_s=10,
        source_end_s=18,
        clip_length_s=8,
        outro_length_s=3,
        virality_score=8.0,
        reasons=["loud"],
        biggest_retention_risk="slow open",
        primary_category="clutch_skill",
        categories=["clutch_skill"],
        platform_fit={"tiktok": 8.0},
        hook_title="Big Play Here",
        layout="stack",
        files={"mp4": str(video)},
    )
    (platform / "clip.json").write_text(metadata.model_dump_json(indent=2) + "\n", encoding="utf-8")
    thumbs = job / "thumbs"
    thumbs.mkdir()
    (thumbs / "Shroud_stream2956233994_TikTok1.jpg").write_bytes(b"jpg")
    import os
    import time

    later = time.time() + 30
    os.utime(job, (later, later))
    found = overview.latest_run_folder(dest)
    assert found == job
    clips = overview.load_clips(found)
    assert clips[0].mp4_paths["tiktok"] == str(video)
    assert clips[0].thumb == str(thumbs / "Shroud_stream2956233994_TikTok1.jpg")
    assert {path.name for path in dest.iterdir()} == {video.name}


def test_keep_and_confirm_all_persist(run_dir) -> None:
    overview.keep_clip(run_dir, 2)
    assert [clip.status for clip in overview.load_clips(run_dir)] == ["pending", "kept", "pending"]
    assert overview.keep_all(run_dir) == [1, 3]
    assert all(clip.status == "kept" for clip in overview.load_clips(run_dir))
    assert overview.rejected_clips(run_dir) == []
    assert len(overview.kept_files(run_dir)) == 4


def test_delete_moves_files_to_trash_and_restore_brings_them_back(app_config, run_dir) -> None:
    clip = overview.load_clips(run_dir)[0]
    files = clip.files()
    assert any(path.suffix == ".mp4" for path in files)
    assert any(path.name.endswith("_post.txt") for path in files)
    entry = overview.delete_clip(app_config, run_dir, clip, now=1000.0)
    assert not any(path.exists() for path in files)
    assert [item.clip_id for item in overview.load_clips(run_dir)] == [2, 3]
    assert [item.entry_id for item in clip_trash.list_trash(app_config)] == [entry.entry_id]
    restored = overview.restore_clip(app_config, run_dir, entry.entry_id)
    assert len(restored) == len(files)
    assert all(path.exists() for path in files)
    assert [item.clip_id for item in overview.load_clips(run_dir)] == [1, 2, 3]
    assert overview.load_clips(run_dir)[0].status == "pending"
    assert clip_trash.list_trash(app_config) == []


def test_trash_expires_after_keep_time(app_config, run_dir) -> None:
    clip = overview.load_clips(run_dir)[2]
    entry = overview.delete_clip(app_config, run_dir, clip, now=1000.0)
    keep = app_config.overview.trash_keep_s
    assert clip_trash.purge_expired(app_config, now=1000.0 + keep - 1) == []
    assert clip_trash.purge_expired(app_config, now=1000.0 + keep) == [entry.entry_id]
    assert clip_trash.list_trash(app_config) == []
    assert not (clip_trash.trash_root(app_config) / entry.entry_id).exists()


def test_delete_rejected_only_touches_clips_not_kept(app_config, run_dir) -> None:
    overview.keep_clip(run_dir, 1)
    entries = overview.delete_rejected(app_config, run_dir, now=5.0)
    assert sorted(entry.clip_id for entry in entries) == [2, 3]
    remaining = overview.load_clips(run_dir)
    assert [clip.clip_id for clip in remaining] == [1]
    assert remaining[0].status == "kept"


def test_hook_edit_writes_every_platform_and_rejects_wrong_length(app_config, run_dir) -> None:
    written = overview.set_hook_title(app_config, run_dir, 1, "Huge  Clutch Play")
    assert len(written) == 2
    for path in written:
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["hook_title"] == "Huge Clutch Play"
        assert payload["edit"]["hook_title"] == "Huge Clutch Play"
    with pytest.raises(ValueError):
        overview.set_hook_title(app_config, run_dir, 1, "Too Short")
    assert overview.load_clips(run_dir)[0].hook_title == "Huge Clutch Play"


def test_apply_caption_to_all_writes_every_json(run_dir) -> None:
    placement = TextPlacement(y_fraction=0.8, x_fraction=0.4, scale=1.2)
    written = overview.apply_caption_to_all(run_dir, placement)
    assert len(written) == 4
    for path in written:
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["edit"]["caption"]["y_fraction"] == 0.8
        assert payload["edit"]["caption"]["x_fraction"] == 0.4
    assert len(overview.render_targets(run_dir)) == 3


def test_apply_music_to_all_writes_every_json(run_dir) -> None:
    written = overview.apply_music_to_all(run_dir, True, 0.4, 0.7)
    assert len(written) == 4
    for path in written:
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["edit"]["background_music"] is True
        assert payload["edit"]["music_level"] == 0.4
        assert payload["edit"]["source_audio_level"] == 0.7


def test_overview_view_lists_clips_and_edits_hook(app_config, run_dir) -> None:
    _app()
    view = OverviewView(app_config)
    view.load_folder(run_dir.parent)
    assert view.run_dir == run_dir
    assert [clip.clip_id for clip in view.clips()] == [1, 2, 3]
    tile = view.tile(1)
    assert tile is not None
    assert tile.hook.text() == "Big Play Here"
    assert tile.keep.text() == "Keep"
    assert tile.download.accessibleName() == "Download"
    assert tile.download.toolTip() == "Download"
    assert tile.score.text() == "8.4"
    rendered: list[str] = []
    view.rerender_requested.connect(rendered.append)
    tile.hook.setText("Huge Clutch Play")
    tile.hook.editingFinished.emit()
    assert len(rendered) == 1
    assert overview.load_clips(run_dir)[0].hook_title == "Huge Clutch Play"
    tile.hook.setText("nope")
    tile.hook.editingFinished.emit()
    assert len(rendered) == 1
    assert tile.hook.text() == "Huge Clutch Play"
    assert "three words" in view.status.text() or str(app_config.hook.words) in view.status.text()


def test_overview_view_delete_needs_confirm_and_undo_restores(app_config, run_dir, monkeypatch) -> None:
    _app()
    view = OverviewView(app_config)
    view.load_folder(run_dir)
    answers = iter([QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes])
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *args, **kwargs: next(answers)))
    view.delete_clip(2)
    assert len(view.clips()) == 3
    view.delete_clip(2)
    assert [clip.clip_id for clip in view.clips()] == [1, 3]
    assert not view.undo_row.isHidden()
    view.undo_delete()
    assert [clip.clip_id for clip in view.clips()] == [1, 2, 3]
    assert view.undo_row.isHidden()


def test_overview_view_keep_confirm_all_and_bulk_actions(app_config, run_dir, monkeypatch) -> None:
    _app()
    view = OverviewView(app_config)
    view.load_folder(run_dir)
    assert view.download_kept.isEnabled() is False
    view.keep_clip(1)
    assert view.tile(1).keep.text() == "Kept"
    assert view.download_kept.isEnabled() is True
    exported: list[list] = []
    view.export_requested.connect(exported.append)
    view.download_clip(2)
    assert view.tile(2).keep.text() == "Kept"
    assert len(exported) == 1 and exported[0][0].endswith(".mp4")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes))
    view.remove_rejected()
    assert [clip.clip_id for clip in view.clips()] == [1, 2]
    view.undo_delete()
    assert len(view.clips()) == 3
    view.keep_all()
    assert view.confirm_all.isEnabled() is False
    assert view.delete_rejected.isEnabled() is False
    view.download_all_kept()
    assert len(exported[-1]) == 4


def test_overview_view_applies_one_caption_spot_to_all(app_config, run_dir) -> None:
    _app()
    view = OverviewView(app_config)
    view.load_folder(run_dir)
    batches: list[list] = []
    view.rerender_all_requested.connect(batches.append)
    view.canvas.caption = TextPlacement(y_fraction=0.75, x_fraction=0.5, scale=1.0)
    view.apply_caption_to_all()
    assert len(batches) == 1 and len(batches[0]) == 3
    for clip in overview.load_clips(run_dir):
        payload = json.loads(Path(clip.review_path()).read_text(encoding="utf-8"))
        assert payload["edit"]["caption"]["y_fraction"] == 0.75
    opened: list[str] = []
    view.open_clip.connect(opened.append)
    view.select(3)
    view._open_selected()
    assert opened and opened[0].endswith(".json")


def test_main_window_opens_overview_after_a_run(app_config, run_dir) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(run_dir.parent)
    window._show_review()
    assert window.stack.currentWidget() is window.overview_page
    assert len(window.overview.clips()) == 3
    window.overview._open_selected()
    assert window.stack.currentWidget() is window.review_page
    assert window.review.current_path() is not None
    window.review.back.emit()
    assert window.stack.currentWidget() is window.overview_page
    window.overview.back.emit()
    assert window.stack.currentWidget() is window.job_page
    window._done("source")
    assert window.stack.currentWidget() is window.overview_page


def test_overview_empty_disables_bulk_actions(app_config, tmp_path) -> None:
    _app()
    empty = tmp_path / "empty-run"
    empty.mkdir()
    (empty / "run_summary.json").write_text("{}\n", encoding="utf-8")
    view = OverviewView(app_config)
    view.load_folder(empty)
    assert view.clips() == []
    assert view.empty.title.text() == "No clips in this video"
    assert view.confirm_all.isEnabled() is False
    assert view.delete_rejected.isEnabled() is False
    assert view.download_kept.isEnabled() is False
    assert view.done_button.isEnabled() is False
    assert view.title.text() == "Clips from this video"


def test_overview_loading_and_missing_folder_error(app_config, tmp_path) -> None:
    _app()
    view = OverviewView(app_config)
    view.show_loading()
    assert view.empty.title.text() == "Loading clips"
    assert view.confirm_all.isEnabled() is False
    assert view.chip.text() == "Loading"
    assert view.side_host.isHidden()
    assert view.trash_button.isHidden()
    assert view.done_button.isEnabled() is False
    view.load_folder(tmp_path / "missing-run")
    assert view.empty.title.text() == "Clips could not be opened"
    assert view.chip.text() == "Failed"
    assert view.done_button.isEnabled() is False
    assert not view.empty.action.isHidden()


def test_overview_partial_and_all_decided_done(app_config, run_dir) -> None:
    _app()
    view = OverviewView(app_config)
    view.load_folder(run_dir)
    assert view.chip.text() == "Decide"
    assert view.done_button.isEnabled() is False
    view.keep_clip(1)
    assert view.tile(1).keep.text() == "Kept"
    assert view.tile(1).keep.minimumWidth() >= view.tile(1).keep.fontMetrics().horizontalAdvance("Kept")
    assert "to decide" in view.summary.text()
    assert view.done_button.isEnabled() is False
    assert view.download_kept.isEnabled() is True
    view.keep_all()
    assert view.all_decided() is True
    assert view.chip.text() == "Done"
    assert view.done_button.isEnabled() is True
    assert view.confirm_all.isEnabled() is False
    finished: list[bool] = []
    view.back.connect(lambda: finished.append(True))
    view.finish()
    assert finished == [True]


def test_overview_missing_preview_is_card_empty_state(app_config, run_dir) -> None:
    _app()
    for path in run_dir.rglob("*.jpg"):
        path.unlink()
    view = OverviewView(app_config)
    view.load_folder(run_dir)
    tile = view.tile(1)
    assert tile is not None
    assert tile.preview_empty_title.text() == "No preview"
    assert not tile.preview_empty.isHidden()
    assert tile.thumb.isHidden()


def test_overview_music_apply_and_slider_values(app_config, run_dir) -> None:
    _app()
    view = OverviewView(app_config)
    view.load_folder(run_dir)
    assert "%" in view.music_level_value.text()
    view.music.enabled.setChecked(True)
    view.music.music_level.setValue(40)
    view.music.source_level.setValue(70)
    batches: list[list] = []
    view.rerender_all_requested.connect(batches.append)
    view.apply_music_to_all()
    assert batches and len(batches[0]) == 3
    payload = json.loads(Path(overview.load_clips(run_dir)[0].review_path()).read_text(encoding="utf-8"))
    assert payload["edit"]["background_music"] is True
    assert payload["edit"]["music_level"] == 0.4


def test_overview_no_platform_choice_on_tiles(app_config, run_dir) -> None:
    _app()
    view = OverviewView(app_config)
    view.load_folder(run_dir)
    tile = view.tile(1)
    assert tile is not None
    blob = " ".join(
        [
            tile.hook.text(),
            tile.state.text(),
            tile.keep.text(),
            tile.download.accessibleName(),
            view.title.text(),
            view.summary.text(),
        ]
    ).lower()
    for word in ("tiktok", "reels", "facebook", "instagram"):
        assert word not in blob
    assert tile.download.accessibleName() == "Download"
    assert tile.download.toolTip() == "Download"
    assert view.download_kept.text() == "Download kept"
    assert view.download_kept.minimumWidth() >= view.download_kept.fontMetrics().horizontalAdvance("Download kept")
    assert tile.keep.text() == "Keep"
    assert tile.keep.minimumWidth() >= tile.keep.fontMetrics().horizontalAdvance("Keep")
