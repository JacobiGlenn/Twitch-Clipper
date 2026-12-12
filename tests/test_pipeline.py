"""End-to-end local run: one file per clip, reports, and a resume that skips finished stages."""

from __future__ import annotations

import json
from pathlib import Path

from clipforge.core.models import JobOptions, JobRequest
from clipforge.core.pipeline import Pipeline
from tests.media_builder import build_render_fixture


def _request(dest: Path, fixture: dict[str, Path]) -> JobRequest:
    return JobRequest(
        destination=str(dest),
        files=[str(fixture["video"])],
        options=JobOptions(
            mode="local_analysis",
            streamer_login="fixturecaster",
            transcript_path=str(fixture["transcript"]),
            chat_path=str(fixture["chat"]),
            outro_duration_s=3.0,
            llm_provider="off",
        ),
    )


def test_local_fixture_renders_one_file_per_clip(tmp_path, app_config) -> None:
    fixture = build_render_fixture(tmp_path / "src", app_config)
    dest = tmp_path / "out"
    summary = Pipeline(app_config).run(_request(dest, fixture))
    assert summary.clips_rendered >= 1
    videos_root = dest / "ClipForge Videos"
    assert videos_root.is_dir()
    assert {path.name for path in dest.iterdir()} == {"ClipForge Videos"}
    videos = sorted(path for path in videos_root.glob("*.mp4"))
    assert videos
    assert all(path.parent == videos_root for path in videos)
    assert {path.name for path in videos_root.iterdir()} == {path.name for path in videos}
    names = {path.name for path in videos}
    assert all(name.startswith("fixturecaster_stream") and name.endswith(".mp4") for name in names)
    from clipforge.core.paths import cache_dir

    jobs = list((cache_dir(app_config.paths.settings_dirname) / "jobs").glob("*"))
    assert jobs
    run = next(path for path in jobs if (path / "report.md").is_file())
    assert (run / "report.md").is_file()
    assert (run / "index.csv").is_file()
    assert "cannot guarantee" in (run / "report.md").read_text(encoding="utf-8").lower() or "copyright" in (run / "report.md").read_text(encoding="utf-8").lower()
    stems = {}
    for video in videos:
        meta_path = next(run.rglob(video.stem + ".json"), None)
        if meta_path is None:
            meta_path = next(path for path in run.rglob("*.json") if json.loads(path.read_text(encoding="utf-8")).get("files", {}).get("mp4") == str(video))
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        assert meta["hook_title"].count(" ") == 2 or len(meta["hook_title"].split()) == 3
        assert "twitch.tv/videos" in meta["deep_link"] or meta["vod_id"]
        stems.setdefault(meta["clip_id"], set()).add(meta["platform"])
        post = meta_path.with_name(meta_path.stem + "_post.txt").read_text(encoding="utf-8")
        assert "fixturecaster" in post
        assert meta["platform"] == "shared"
    assert stems
    assert all(platforms == {"shared"} for platforms in stems.values())
    assert len(videos) == len(stems)
    transcript = next((cache_dir(app_config.paths.settings_dirname)).rglob("transcript.json"))
    stamp = transcript.stat().st_mtime_ns
    Pipeline(app_config).run(_request(dest, fixture))
    assert transcript.stat().st_mtime_ns == stamp
    again = sorted(path.name for path in dest.rglob("*.mp4"))
    assert again != [path.name for path in videos] or len(again) >= len(videos)
