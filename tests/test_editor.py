"""Editor overrides change captions, zoom, trim, and the review controls."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QApplication

from clipforge.core.models import ClipEdit, ClipMetadata, EDL, EDLSegment, LayoutPlan, MediaProbe, TextPlacement, VideoStreamInfo, WordToken
from clipforge.core.pipeline import apply_clip_edit, export_clip_files
from clipforge.edit.captions import write_ass
from clipforge.edit.edl import apply_output_trim, apply_word_cuts
from clipforge.edit.reframe import reframe_filter
from clipforge.gui.main_window import MainWindow


def test_ass_honors_caption_and_hook_placement(tmp_path, app_config) -> None:
    preset = app_config.platforms["tiktok"]
    style = app_config.caption_styles[preset.caption_style]
    words = [WordToken(text="Hello", start=0.0, end=0.4, index=0), WordToken(text="there", start=0.4, end=0.8, index=1)]
    dest = tmp_path / "clip.ass"
    write_ass(
        [words],
        dest,
        style,
        preset,
        app_config,
        "Watch This Moment",
        caption=TextPlacement(y_fraction=0.42, scale=1.25, x_fraction=0.4),
        hook_place=TextPlacement(y_fraction=0.12, scale=0.8, x_fraction=0.5),
    )
    text = dest.read_text(encoding="utf-8")
    y = int(app_config.encode.height * 0.42)
    x = int(app_config.encode.width * 0.4)
    assert f"\\pos({x},{y})" in text
    assert "\\fscx125" in text
    hook_y = int(app_config.encode.height * 0.12)
    assert f"\\pos({app_config.encode.width // 2},{hook_y})" in text


def test_zoom_out_uses_blur_fill(app_config) -> None:
    probe = MediaProbe(
        path="x.mp4",
        duration_s=1,
        video=VideoStreamInfo(width=1280, height=720, fps=30, avg_fps=30),
    )
    plan = LayoutPlan(layout="smart_pan", zoom=0.7, pan_fraction=0.25)
    graph = reframe_filter(plan, probe, app_config, prefix="", tag="0")
    assert "boxblur" in graph
    assert "overlay=" in graph


def test_zoom_in_crops_tighter(app_config) -> None:
    probe = MediaProbe(
        path="x.mp4",
        duration_s=1,
        video=VideoStreamInfo(width=1280, height=720, fps=30, avg_fps=30),
    )
    plan = LayoutPlan(layout="smart_pan", zoom=1.4, pan_fraction=0.8, pan_x=10)
    graph = reframe_filter(plan, probe, app_config, prefix="", tag="0")
    assert "crop=" in graph
    assert "[comp0]" in graph


def test_trim_and_word_cut_shrink_the_edl(app_config) -> None:
    edl = EDL(
        segments=[EDLSegment(src_start=10, src_end=20)],
        punchline_ts=14,
        source_start=10,
        source_end=20,
    )
    trimmed = apply_output_trim(edl, 1.0, 8.0)
    assert trimmed.duration_s == 7.0
    cut = apply_word_cuts(trimmed, [(12.0, 12.4)])
    assert cut.duration_s < trimmed.duration_s


def test_apply_clip_edit_updates_layout_and_words(app_config) -> None:
    words = [
        WordToken(text="one", start=0.0, end=0.4, index=0),
        WordToken(text="two", start=0.5, end=0.9, index=1),
        WordToken(text="three", start=1.0, end=1.4, index=2),
    ]
    metadata = ClipMetadata(
        clip_id=1,
        platform="tiktok",
        streamer="caster",
        source_start="0:00",
        source_end="0:10",
        source_start_s=0,
        source_end_s=10,
        clip_length_s=10,
        outro_length_s=0,
        virality_score=7,
        reasons=["a", "b"],
        biggest_retention_risk="slow",
        primary_category="funny",
        categories=["funny"],
        platform_fit={"tiktok": 8},
        hook_title="Watch This Moment",
        layout="blur_fill",
        words=words,
        edit=ClipEdit(
            caption=TextPlacement(y_fraction=0.5, scale=1.1),
            zoom=0.8,
            pan_fraction=0.2,
            layout="smart_pan",
            trim_start_s=0.2,
            trim_end_s=2.0,
            cut_word_indices=[1],
        ),
    )
    edl = EDL(segments=[EDLSegment(src_start=0, src_end=10)], punchline_ts=1, source_start=0, source_end=10)
    layout = LayoutPlan(layout="blur_fill")
    metadata, edl, layout = apply_clip_edit(app_config, metadata, edl, layout)
    assert layout.zoom == 0.8
    assert layout.layout == "smart_pan"
    assert all(word.text != "two" for word in metadata.words)
    assert edl.duration_s < 10


def test_review_editor_loads_a_clip(tmp_path, app_config) -> None:
    _app = QApplication.instance() or QApplication([])
    window = MainWindow(app_config, skip_wizard=True)
    run = tmp_path / "run"
    platform = run / "tiktok"
    platform.mkdir(parents=True)
    mp4 = platform / "clip.mp4"
    mp4.write_bytes(b"not-a-real-mp4")
    payload = {
        "clip_id": 1,
        "platform": "tiktok",
        "streamer": "caster",
        "source_start": "0:00",
        "source_end": "0:08",
        "source_start_s": 0,
        "source_end_s": 8,
        "clip_length_s": 8,
        "outro_length_s": 0,
        "virality_score": 7,
        "reasons": ["clear payoff", "audible speech"],
        "biggest_retention_risk": "slow hook",
        "primary_category": "funny",
        "categories": ["funny"],
        "platform_fit": {"tiktok": 8},
        "hook_title": "Watch This Moment",
        "layout": "blur_fill",
        "words": [{"text": "hello", "start": 0.2, "end": 0.6, "index": 0}],
        "files": {"mp4": str(mp4), "json": str(platform / "clip.json")},
    }
    (platform / "clip.json").write_text(json.dumps(payload), encoding="utf-8")
    window.review.load_folder(run)
    assert window.review.list.count() == 1
    assert window.review.player.timeline.words[0].text == "hello"
    window.review.zoom.setValue(70)
    window.review.player.timeline.cut.add(0)
    window.review.player.canvas.caption = TextPlacement(y_fraction=0.33, scale=1.2)
    saved = window.review.save_edit()
    assert saved is not None
    edit = json.loads(saved.read_text(encoding="utf-8"))["edit"]
    assert edit["zoom"] == 0.7
    assert edit["caption"]["y_fraction"] == 0.33
    assert 0 in edit["cut_word_indices"]
    window.review.player.toggle()
    assert window.review.rerender.isEnabled()


def test_export_copies_enabled_platforms(tmp_path) -> None:
    run = tmp_path / "run"
    tiktok = run / "tiktok"
    instagram = run / "instagram_reels"
    tiktok.mkdir(parents=True)
    instagram.mkdir(parents=True)
    tt = tiktok / "a.mp4"
    ig = instagram / "b.mp4"
    tt.write_bytes(b"tt")
    ig.write_bytes(b"ig")
    base = {
        "clip_id": 3,
        "streamer": "caster",
        "source_start": "0:00",
        "source_end": "0:08",
        "source_start_s": 0,
        "source_end_s": 8,
        "clip_length_s": 8,
        "outro_length_s": 0,
        "virality_score": 7,
        "reasons": ["clear payoff", "audible speech"],
        "biggest_retention_risk": "slow hook",
        "primary_category": "funny",
        "categories": ["funny"],
        "platform_fit": {"tiktok": 8},
        "hook_title": "Watch This Moment",
        "layout": "blur_fill",
        "edit": {"platforms": ["tiktok"]},
    }
    (tiktok / "a.json").write_text(json.dumps({**base, "platform": "tiktok", "files": {"mp4": str(tt)}}), encoding="utf-8")
    (instagram / "b.json").write_text(
        json.dumps({**base, "platform": "instagram_reels", "files": {"mp4": str(ig)}}),
        encoding="utf-8",
    )
    dest = tmp_path / "export"
    copied = export_clip_files(tiktok / "a.json", dest)
    assert [path.name for path in copied] == ["a.mp4"]
    assert (dest / "a.mp4").read_bytes() == b"tt"
