"""The home screen is one box, defaults, and a live results grid."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from clipforge.core.events import ProgressEvent
from clipforge.core.models import ClipMetadata
from clipforge.core.paths import default_files_dir
from clipforge.gui.clip_cards import card_from_clip_file, cards_from_event, cards_from_folder
from clipforge.gui.main_window import MainWindow


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _clip_json(path: Path, clip_id: int, platform: str, title: str = "Watch This Moment") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    mp4 = path.with_suffix(".mp4")
    mp4.write_bytes(b"fake")
    jpg = path.with_suffix(".jpg")
    jpg.write_bytes(
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    )
    meta = ClipMetadata(
        clip_id=clip_id,
        platform=platform,
        streamer="tester",
        source_start="0:00:01",
        source_end="0:00:12",
        source_start_s=1,
        source_end_s=12,
        clip_length_s=11,
        outro_length_s=0,
        virality_score=8.4,
        reasons=["loud", "chat spike"],
        biggest_retention_risk="none",
        primary_category="funny",
        categories=["funny"],
        platform_fit={platform: 8},
        hook_title=title,
        layout="stack",
        files={"mp4": str(mp4)},
    )
    path.write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def test_link_box_is_the_way_in(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    from clipforge import __version__

    assert window.windowTitle() == f"ClipForge {__version__}"
    assert window.version_eyebrow.text() == __version__
    assert window.link_input.placeholderText().startswith("https://www.twitch.tv/videos/")
    assert window.start.text() == "Find clips"
    assert window.start.isEnabled() is False
    assert window.options.isHidden()
    assert window.more.text() == "Advanced"
    window.set_destination(tmp_path)
    window.link_input.setText("https://www.twitch.tv/videos/1")
    assert window.start.isEnabled() is True
    assert window._source() == ("https://www.twitch.tv/videos/1", True)
    window.link_input.setText("twitch.tv/videos/1")
    assert window._source() == ("https://twitch.tv/videos/1", True)
    window.link_input.setText("https://www.twitch.tv/videos/2956233994")
    assert window._source() == ("https://www.twitch.tv/videos/2956233994", True)
    assert window.game_value() == app_config.gui.default_game
    assert window.clip_limit() == app_config.gui.default_max_clips
    assert window.clip_count.prefix().startswith("Clips")
    assert "free" in window.space_label.text()
    assert window.job_view.back_button.text() == "Back"
    assert window.job_view.cancel_button.text() == "Cancel"
    assert "Get the video" in window.job_view.checklist.text()
    assert "Analyze" in window.job_view.checklist.text()
    assert "Pick moments" in window.job_view.checklist.text()
    assert "Render" in window.job_view.checklist.text()
    assert window.review.back_button.text() == "Back to progress"
    assert window.review.rerender.text() == "Re-render"
    assert window.review.export_button.text() == "Export"
    assert window.review.player.play.text() == "Play"
    assert window.review.zoom.minimum() < 100
    assert window.review.zoom.maximum() > 100
    assert window.stack.currentWidget() is window.home_page


def test_advanced_drawer_holds_the_rest(app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    assert window.options.isHidden()
    window.more.setChecked(True)
    assert window.options.isHidden() is False
    assert window.options.min_length.value() == app_config.selection.clip_min_s
    window.more.setChecked(False)
    assert window.options.isHidden()


def test_empty_and_error_copy(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    assert "Clips from this video" in window.results.empty.text()
    window._find_clips()
    assert window.banner.isHidden() is False
    assert "empty" in window.banner.text().lower()
    assert "Paste a Twitch" in window.next_action.text()
    window._failed("That VOD is private or expired.")
    assert window.banner.text() == "That VOD is private or expired."
    assert window.stack.currentWidget() is window.job_page
    assert window.job_view.status_chip.text() == "Failed"


def test_results_fill_from_pipeline_events(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    tiktok = _clip_json(tmp_path / "run" / "tiktok" / "001_clip.json", 1, "tiktok", "Nice One Ace")
    instagram = _clip_json(tmp_path / "run" / "instagram_reels" / "001_clip.json", 1, "instagram_reels", "Nice One Ace")
    window._on_event(
        ProgressEvent(
            job_id="job",
            stage="render",
            message="Rendered tiktok",
            fraction=0.8,
            kind="clip_ready",
            payload={"file": str(tiktok.with_suffix(".mp4")), "thumb": str(tiktok.with_suffix(".jpg")), "clip_id": 1},
        )
    )
    assert window.results.count() == 1
    card = window.results.card(1)
    assert card is not None
    assert card.hook_title == "Nice One Ace"
    assert card.score == 8.4
    assert card.duration_s == 11
    assert card.platforms == ["tiktok"]
    window._on_event(
        ProgressEvent(
            job_id="job",
            stage="render",
            message="Rendered instagram",
            fraction=0.9,
            payload={"file": str(instagram.with_suffix(".mp4")), "platform": "instagram_reels", "clip_id": 1},
        )
    )
    card = window.results.card(1)
    assert card is not None
    assert "instagram_reels" in card.platforms
    window.results.select_all(True)
    assert len(window.results.selected()) == 1
    window._export_selected()
    exported = list((tmp_path / app_config.gui.export_folder_name).glob("*.mp4"))
    assert exported


def test_click_opens_review(tmp_path, app_config) -> None:
    _app()
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    json_path = _clip_json(tmp_path / "run" / "tiktok" / "002_clip.json", 2, "tiktok")
    window.results.upsert(card_from_clip_file(json_path, app_config))
    window._open_clip(2)
    assert window.stack.currentWidget() is window.review_page
    assert window.review.list.count() >= 1


def test_progressive_payload_without_files(app_config) -> None:
    event = ProgressEvent(
        job_id="job",
        stage="select",
        message="Found a moment",
        fraction=0.4,
        payload={
            "clip_id": 7,
            "hook_title": "Clutch Round Win",
            "score": 9.1,
            "duration_s": 14,
            "platforms": ["tiktok", "instagram_reels"],
        },
    )
    cards = cards_from_event(event, app_config)
    assert len(cards) == 1
    assert cards[0].clip_id == 7
    assert cards[0].hook_title == "Clutch Round Win"
    assert cards[0].platforms == ["tiktok", "instagram_reels"]


def test_scrub_starts_playback_so_the_jump_can_be_heard(tmp_path, app_config) -> None:
    import time

    from clipforge.core.ffmpeg import run_ffmpeg
    from clipforge.gui.player import PreviewPlayer

    app = _app()
    video = tmp_path / "scrub.mp4"
    run_ffmpeg(
        app_config,
        [
            "-f", "lavfi", "-i", "testsrc=size=160x90:rate=8:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(video),
        ],
    )
    player = PreviewPlayer(app_config)
    if player.player is None:
        return
    player.load(str(video))
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline and player._duration_ms <= 0:
        app.processEvents()
        time.sleep(0.02)
    if player._duration_ms <= 0:
        raise AssertionError("the preview never loaded a duration, so scrub audio could not be checked")
    assert player.audio.volume() == 1.0
    assert player.audio.isMuted() is False
    player._scrub_start()
    player._scrub(500)
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and player.player.playbackState() != player.player.PlaybackState.PlayingState:
        app.processEvents()
        time.sleep(0.02)
    assert player.player.playbackState() == player.player.PlaybackState.PlayingState
    player._scrub_end()
    assert player._scrubbing is False


def test_folder_rebuild(tmp_path, app_config) -> None:
    _clip_json(tmp_path / "show" / "tiktok" / "003_clip.json", 3, "tiktok")
    _clip_json(tmp_path / "show" / "facebook_reels" / "003_clip.json", 3, "facebook_reels")
    cards = cards_from_folder(tmp_path, app_config)
    assert len(cards) == 1
    assert set(cards[0].platforms) == {"tiktok", "facebook_reels"}


def test_default_folder_is_files() -> None:
    assert default_files_dir().name == "Files"


def test_gui_defaults_live_in_yaml(app_config) -> None:
    assert app_config.gui.default_max_clips == 8
    assert app_config.gui.default_game == "valorant"
    assert "tiktok" in app_config.gui.default_platforms
