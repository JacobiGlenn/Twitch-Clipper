"""End-to-end local run: three platform files, reports, and a resume that skips finished stages."""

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


def test_local_fixture_renders_three_platforms(tmp_path, app_config) -> None:
    fixture = build_render_fixture(tmp_path / "src", app_config)
    dest = tmp_path / "out"
    summary = Pipeline(app_config).run(_request(dest, fixture))
    assert summary.clips_rendered >= 1
    runs = [path for path in dest.iterdir() if path.is_dir() and not path.name.startswith(".")]
    assert runs
    run = runs[0]
    assert (run / "report.md").is_file()
    assert (run / "report.html").is_file()
    assert (run / "index.csv").is_file()
    assert "cannot guarantee" in (run / "report.md").read_text(encoding="utf-8").lower() or "copyright" in (run / "report.md").read_text(encoding="utf-8").lower()
    stems = {}
    for platform, suffix in (("tiktok", "_TT"), ("instagram_reels", "_IG"), ("facebook_reels", "_FB")):
        videos = [path for path in (run / platform).glob("*.mp4") if path.stem.endswith(suffix)]
        assert videos, platform
        assert videos[0].name.endswith(f"{suffix}.mp4")
        meta = json.loads(videos[0].with_suffix(".json").read_text(encoding="utf-8"))
        assert meta["hook_title"].count(" ") == 2 or len(meta["hook_title"].split()) == 3
        assert "twitch.tv/videos" in meta["deep_link"] or meta["vod_id"]
        stems.setdefault(meta["clip_id"], set()).add(platform)
        post = videos[0].with_name(videos[0].stem + "_post.txt").read_text(encoding="utf-8")
        assert "fixturecaster" in post
    assert any(len(platforms) == 3 for platforms in stems.values())
    transcript = next((run / "_work").rglob("transcript.json"))
    stamp = transcript.stat().st_mtime_ns
    Pipeline(app_config).run(_request(dest, fixture))
    assert transcript.stat().st_mtime_ns == stamp
