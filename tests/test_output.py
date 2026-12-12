"""Final clip names stay unique and the template comes from config."""

from __future__ import annotations

from pathlib import Path

from clipforge.output.layout import final_clip_name, unique_output


def test_final_name_uses_yaml_template(app_config) -> None:
    name = final_clip_name(app_config, "Shroud", "2956233994", "facebook_reels", 1)
    assert name == "Shroud_stream2956233994_Facebook1.mp4"
    assert final_clip_name(app_config, "Shroud", "2956233994", "tiktok", 2) == "Shroud_stream2956233994_TikTok2.mp4"
    assert final_clip_name(app_config, "Shroud", "2956233994", "instagram_reels", 1) == "Shroud_stream2956233994_Instagram1.mp4"


def test_destination_cleanup_keeps_videos_and_other_user_files(tmp_path: Path, app_config) -> None:
    from clipforge.core.pipeline import Pipeline

    dest = tmp_path / "out"
    dest.mkdir()
    video = dest / "Shroud_stream2956233994_TikTok1.mp4"
    video.write_bytes(b"clip")
    (dest / ".Shroud_stream2956233994_TikTok1_0.50.png").write_bytes(b"png")
    (dest / "source.mp4.part").write_bytes(b"part")
    (dest / "notes.txt").write_text("keep", encoding="utf-8")
    (dest / "_incoming").mkdir()
    (dest / "_incoming" / "audio.m4a").write_bytes(b"tmp")
    Pipeline(app_config)._clean_destination(dest)
    assert video.is_file()
    assert (dest / "notes.txt").read_text(encoding="utf-8") == "keep"
    assert not (dest / "_incoming").exists()
    assert not (dest / ".Shroud_stream2956233994_TikTok1_0.50.png").exists()
    assert not (dest / "source.mp4.part").exists()


def test_failed_job_removes_only_what_it_created(tmp_path: Path, app_config, monkeypatch) -> None:
    from clipforge.core.errors import ClipForgeError
    from clipforge.core.models import JobOptions, JobRequest
    from clipforge.core.pipeline import Pipeline

    dest = tmp_path / "Downloads"
    dest.mkdir()
    existing = dest / "notes.txt"
    existing.write_text("keep", encoding="utf-8")
    old_clip = dest / "older_stream1_TikTok1.mp4"
    old_clip.write_bytes(b"old")

    def boom(self, request, source, job_id, store):
        created = dest / "ClipForge Videos" / "TikTok"
        created.mkdir(parents=True)
        (created / "coragypz_stream2956233994_TikTok1.mp4").write_bytes(b"partial")
        (dest / "_incoming").mkdir()
        (dest / "_incoming" / "source.mp4").write_bytes(b"tmp")
        raise ClipForgeError("Cancelled.")

    monkeypatch.setattr(Pipeline, "_run_source", boom)
    request = JobRequest(destination=str(dest), url="https://www.twitch.tv/videos/2956233994", options=JobOptions())
    try:
        Pipeline(app_config).run(request)
    except ClipForgeError as exc:
        assert exc.user_message == "Cancelled."
    else:
        raise AssertionError("the cancelled job should fail")
    assert existing.read_text(encoding="utf-8") == "keep"
    assert old_clip.read_bytes() == b"old"
    assert (dest / "ClipForge Videos" / "TikTok" / "coragypz_stream2956233994_TikTok1.mp4").is_file()
    assert not (dest / "_incoming").exists()


def test_success_keeps_one_folder_of_mp4s(tmp_path: Path, app_config) -> None:
    from clipforge.core.pipeline import Pipeline

    dest = tmp_path / "Downloads"
    dest.mkdir()
    (dest / "notes.txt").write_text("keep", encoding="utf-8")
    folder = dest / "ClipForge Videos" / "TikTok"
    folder.mkdir(parents=True)
    (folder / "coragypz_stream2956233994_TikTok1.mp4").write_bytes(b"clip")
    (folder / "notes.json").write_text("{}", encoding="utf-8")
    (dest / "_work").mkdir()
    pipeline = Pipeline(app_config)
    pipeline._destination_before = {"notes.txt"}
    pipeline._source_folder = dest / "ClipForge Videos"
    pipeline._source_before = set()
    pipeline._clean_destination(dest, succeeded=True)
    assert (dest / "notes.txt").read_text(encoding="utf-8") == "keep"
    assert not (dest / "_work").exists()
    assert (folder / "coragypz_stream2956233994_TikTok1.mp4").is_file()
    assert not (folder / "notes.json").exists()


def test_stale_job_cache_is_removed_after_an_hour(tmp_path: Path, app_config, monkeypatch) -> None:
    import os
    import time

    from clipforge.core.paths import cache_dir, purge_stale_cache

    monkeypatch.setenv("CLIPFORGE_HOME", str(tmp_path / "home"))
    root = cache_dir(app_config.paths.settings_dirname)
    old = root / "jobs" / "old-job"
    fresh = root / "jobs" / "fresh-job"
    old.mkdir(parents=True)
    fresh.mkdir(parents=True)
    (old / "clipforge-note.txt").write_text("old", encoding="utf-8")
    stale = time.time() - app_config.paths.cache_keep_s - 5
    os.utime(old, (stale, stale))
    purge_stale_cache(app_config.paths.settings_dirname, app_config.paths.cache_keep_s)
    assert not old.exists()
    assert fresh.is_dir()


def test_review_folder_is_created(tmp_path: Path, app_config) -> None:
    from clipforge.core.models import Candidate, MomentJudgement
    from clipforge.core.pipeline import Pipeline

    run_dir = tmp_path / "job"
    run_dir.mkdir()
    candidate = Candidate(
        clip_id=1,
        start=0,
        end=8,
        punchline_ts=2,
        score=8,
        judgement=MomentJudgement(keep=True, start=0, end=8, punchline_ts=2),
    )
    Pipeline(app_config)._write_review([candidate], run_dir)
    assert (run_dir / "_review" / "review_001.json").is_file()


def test_collision_does_not_overwrite(tmp_path: Path) -> None:
    first = tmp_path / "Shroud_stream2956233994_TikTok1.mp4"
    first.write_bytes(b"original")
    second = unique_output(tmp_path, first.name)
    assert second.name == "Shroud_stream2956233994_TikTok1_2.mp4"
    assert first.read_bytes() == b"original"
