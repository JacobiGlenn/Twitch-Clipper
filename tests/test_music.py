"""Background music stays off by default and only uses licensed local tracks."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import yaml
from PySide6.QtWidgets import QApplication

from clipforge.audio.library import available_tracks
from clipforge.audio.licenses import SourceRecord, check_text, load_sources, verify_sources
from clipforge.audio.manifest import TrackRecord, load_manifest, usable_track
from clipforge.audio.match import choose_track
from clipforge.audio.mix import MusicMix, mix_filters
from clipforge.audio.session import choose_mix
from clipforge.audio.settings import load_music_settings
from clipforge.core.models import EDL, EDLSegment, LayoutPlan, WordToken
from clipforge.edit.captions import write_ass
from clipforge.gui.main_window import MainWindow
from clipforge.ingest.probe import probe_media
from clipforge.render.encode import _audio_graph, render_body
from clipforge.render.loudness import correct_loudness
from clipforge.render.validate import validate_output
from tests.media_builder import build_render_fixture, write_wav


def test_music_defaults_are_off() -> None:
    settings = load_music_settings()
    assert settings.enabled is False
    assert 0 < settings.music_level < settings.source_audio_level


def test_disabled_job_does_not_need_a_library(app_config) -> None:
    mix, note = choose_mix(
        app_config,
        enabled=False,
        duration_s=8,
        game="valorant",
        category="clutch_skill",
    )
    assert mix is None
    assert note == ""


def test_valorant_clutch_prefers_high_energy_electronic() -> None:
    settings = load_music_settings()
    tracks = [
        TrackRecord(
            id="calm",
            title="Calm",
            artist="A",
            source_url="https://example.test/calm",
            filename="calm.mp3",
            license="CC BY 4.0",
            license_source="incompetech",
            attribution="Calm credit",
            attribution_required=True,
            commercial_use=True,
            social_platform_use=True,
            bpm=90,
            energy=0.3,
            tags=["electronic", "relaxed"],
            path="/tmp/calm.mp3",
        ),
        TrackRecord(
            id="clutch",
            title="Clutch",
            artist="A",
            source_url="https://example.test/clutch",
            filename="clutch.mp3",
            license="CC BY 4.0",
            license_source="incompetech",
            attribution="Clutch credit",
            attribution_required=True,
            commercial_use=True,
            social_platform_use=True,
            bpm=140,
            energy=0.9,
            tags=["electronic", "driving", "aggressive", "phonk"],
            path="/tmp/clutch.mp3",
        ),
    ]
    picked = choose_track(tracks, settings, game="valorant", category="clutch_skill")
    assert picked is not None
    assert picked.id == "clutch"
    funny = choose_track(tracks, settings, game="valorant", category="funny")
    assert funny is not None


def test_catalog_rows_require_a_known_license() -> None:
    sources = load_sources()
    for track in load_manifest():
        assert usable_track(track, sources)
        assert track.commercial_use
        assert track.social_platform_use
        if track.attribution_required:
            assert track.attribution
    bad = load_manifest()[0].model_copy(update={"license_source": "unknown-library"})
    assert usable_track(bad, sources) is False


def test_license_check_fails_when_a_phrase_disappears() -> None:
    record = SourceRecord(
        key="demo",
        name="Demo",
        license_url="https://example.test/license",
        license="CC0",
        downloadable=True,
        required_phrases=("commercial purposes",),
        file_required_phrases=(),
        notes="",
    )
    assert check_text(record, "use even for commercial purposes").ok
    failed = check_text(record, "personal use only")
    assert failed.ok is False
    assert failed.missing == ("commercial purposes",)


def test_verify_sources_uses_the_fetched_page() -> None:
    pages = {
        "https://example.test/a": "commercial purposes and streaming",
    }

    def fetch(url: str) -> str:
        return pages[url]

    record = SourceRecord(
        key="a",
        name="A",
        license_url="https://example.test/a",
        license="CC0",
        downloadable=True,
        required_phrases=("commercial purposes",),
        file_required_phrases=(),
        notes="",
    )
    checks = verify_sources({"a": record}, fetch=fetch)
    assert checks[0].ok


def test_folder_without_manifest_is_ignored(tmp_path, app_config) -> None:
    folder = tmp_path / "mine"
    folder.mkdir()
    (folder / "song.mp3").write_bytes(b"not audio")
    settings = load_music_settings()
    assert available_tracks(app_config, settings, folder=folder) == []


def test_user_manifest_loads_a_licensed_file(tmp_path, app_config) -> None:
    folder = tmp_path / "mine"
    folder.mkdir()
    (folder / "song.mp3").write_bytes(b"audio")
    payload = {
        "tracks": [
            {
                "id": "mine",
                "title": "Mine",
                "artist": "Me",
                "source_url": "https://example.test/mine",
                "filename": "song.mp3",
                "license": "CC BY 4.0",
                "license_source": "incompetech",
                "attribution": "Mine credit",
                "attribution_required": True,
                "commercial_use": True,
                "social_platform_use": True,
                "bpm": 128,
                "energy": 0.8,
                "tags": ["electronic"],
            }
        ]
    }
    (folder / "manifest.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    tracks = available_tracks(app_config, load_music_settings(), folder=folder)
    assert [track.id for track in tracks] == ["mine"]


def test_audio_graph_skips_ducking_when_music_is_off(app_config) -> None:
    edl = EDL(segments=[EDLSegment(src_start=0, src_end=4)], punchline_ts=1, source_start=0, source_end=4)
    plain = _audio_graph(edl, app_config, 0, [], None)
    assert "sidechaincompress" not in plain
    mix = MusicMix(
        path=Path("/tmp/track.mp3"),
        duration_s=4,
        music_level=0.2,
        source_level=1.0,
        track_id="demo",
        attribution="",
        attribution_required=False,
    )
    mixed = _audio_graph(edl, app_config, 0, [], None, music=mix)
    assert "sidechaincompress" in mixed
    assert "[1:a]" in mixed
    parts, label = mix_filters("ajoin", mix, load_music_settings(), 48000)
    assert label == "amixed"
    assert any("sidechaincompress" in part for part in parts)


def test_gui_music_controls_start_off(app_config) -> None:
    _app = QApplication.instance() or QApplication([])
    window = MainWindow(app_config, skip_wizard=True)
    assert window.options.music.enabled.isChecked() is False
    assert window.options.music.music_level.isEnabled() is False
    assert window.review.music.enabled.isChecked() is False
    window.options.music.enabled.setChecked(True)
    assert window.options.music.music_level.isEnabled() is True
    assert window.options.music.music_value.text().endswith("%")
    assert "Ducking" in window.options.music.ducking.text()
    assert window.options.music.verify.isEnabled() is True
    window.options.music.enabled.setChecked(False)
    assert window.options.music.verify.isEnabled() is False


def test_music_panel_track_credit_and_job_states() -> None:
    from clipforge.audio.licenses import LicenseCheck
    from clipforge.gui.music_panel import MusicPanel

    _app = QApplication.instance() or QApplication([])
    panel = MusicPanel()
    panel.show()
    panel.enabled.setChecked(True)
    assert panel.tracks.count() >= 1 or panel.empty.isVisible()
    if panel.tracks.count():
        panel.tracks.setCurrentRow(0)
        assert "License:" in panel.license.text()
        assert panel.credit.text()
    panel.apply_verify_result(
        [
            LicenseCheck("incompetech", True, ()),
            LicenseCheck("wikimedia_cc0", True, ()),
        ]
    )
    assert panel.state() == "ready"
    assert "match" in panel.status.text()
    panel.apply_verify_result([LicenseCheck("incompetech", False, ("missing",))])
    assert panel.state() == "error"
    assert panel.error.isVisible()
    panel.apply_download_result([])
    assert panel.state() == "error"
    panel.apply_job_error("Music setup failed. Check the network and try again.")
    assert "try again" in panel.status.text().lower() or "failed" in panel.chip.text().lower()


def test_mixed_clip_passes_loudness_validation(tmp_path, app_config) -> None:
    fixture = build_render_fixture(tmp_path / "src", app_config)
    music_wav = tmp_path / "bed.wav"
    rate = 16000
    times = np.arange(rate * 6) / rate
    write_wav(music_wav, (0.2 * np.sin(2 * np.pi * 220 * times)).astype(np.float32), rate)
    probe = probe_media(fixture["video"], app_config)
    edl = EDL(segments=[EDLSegment(src_start=8, src_end=30)], punchline_ts=16, source_start=8, source_end=30)
    ass = tmp_path / "clip.ass"
    words = [
        WordToken(text="watch", start=0.2, end=1.0, index=0),
        WordToken(text="this", start=1.0, end=2.0, index=1),
        WordToken(text="moment", start=2.0, end=5.0, index=2),
        WordToken(text="again", start=8.0, end=10.0, index=3),
        WordToken(text="right", start=10.0, end=12.0, index=4),
        WordToken(text="now", start=16.0, end=18.5, index=5),
    ]
    write_ass([words[:3], words[3:5], words[5:]], ass, app_config.caption_styles["pop"], app_config.platforms["tiktok"], app_config, "Watch This Moment")
    dest = tmp_path / "mixed.mp4"
    mix = MusicMix(
        path=music_wav,
        duration_s=edl.duration_s,
        music_level=0.22,
        source_level=1.0,
        track_id="fixture",
        attribution="",
        attribution_required=False,
    )
    render_body(
        fixture["video"],
        dest,
        edl,
        probe,
        LayoutPlan(layout="blur_fill"),
        ass,
        app_config,
        "libx264",
        audio_index=0,
        bleeps=[],
        music=mix,
    )
    correct_loudness(dest, app_config)
    problems = validate_output(dest, app_config, app_config.platforms["tiktok"], body_s=edl.duration_s, outro_s=0)
    assert problems == []
