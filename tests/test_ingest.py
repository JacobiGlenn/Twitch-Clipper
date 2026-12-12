"""URL parsing, section planning, chat normalisation, and download errors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from clipforge.core.errors import VodUnavailableError
from clipforge.ingest.chat import load_chat
from clipforge.ingest.downloader import YtDlpDownloader
from clipforge.ingest.sections import format_td_time, format_ytdlp_section, plan_sections
from clipforge.core.errors import ClipForgeError, VodUnavailableError
from clipforge.ingest.twitch_meta import classify_download_error
from clipforge.ingest.urlparse import parse_twitch_url


def test_parse_vod_and_clip() -> None:
    vod = parse_twitch_url("https://www.twitch.tv/videos/1234567890?t=1h2m3s")
    assert vod.kind == "vod"
    assert vod.vod_id == "1234567890"
    assert vod.start_hint_s > 3600
    clip = parse_twitch_url("https://clips.twitch.tv/KindSlug")
    assert clip.kind == "clip"
    assert clip.clip_slug == "KindSlug"
    bare = parse_twitch_url("twitch.tv/videos/1234567890")
    assert bare.url.startswith("https://")
    mobile = parse_twitch_url("https://m.twitch.tv/videos/1234567890?t=10s")
    assert mobile.vod_id == "1234567890"
    assert mobile.start_hint_s == 10
    channel = parse_twitch_url("https://www.twitch.tv/someone/video/1234567890")
    assert channel.vod_id == "1234567890"
    mobile_clip = parse_twitch_url("https://m.twitch.tv/someone/clip/KindSlug")
    assert mobile_clip.clip_slug == "KindSlug"


def test_sections_merge_and_formats() -> None:
    ranges = plan_sections([(10.0, 20.0), (40.0, 50.0)], pad_s=12, duration_s=100, merge_gap_s=2)
    assert ranges[0][0] == 0
    assert ranges[0][1] > 40
    assert format_ytdlp_section(10, 70).startswith("*")
    assert format_td_time(12) == "12.000s"


def test_chat_json_and_text(tmp_path: Path) -> None:
    raw = {
        "comments": [
            {
                "content_offset_seconds": 4.5,
                "commenter": {"display_name": "Ada"},
                "message": {
                    "body": "KEKW",
                    "emoticons": [{"begin": 0, "end": 3}],
                    "fragments": [{"emote": {"emoticon_id": "25"}, "text": "KEKW"}],
                    "user_badges": [{"_id": "mod"}],
                },
            }
        ]
    }
    path = tmp_path / "chat.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    log = load_chat(path, offset_s=1)
    assert log.messages[0].t == pytest.approx(5.5)
    assert log.messages[0].emotes
    text = tmp_path / "chat.txt"
    text.write_text("12.0 viewer: hello\n", encoding="utf-8")
    plain = load_chat(text)
    assert plain.messages[0].text == "hello"


def test_url_formats_request_picture_and_sound(app_config) -> None:
    assert "+ba" in app_config.tools.ytdlp_format_full
    assert "+ba" in app_config.tools.ytdlp_format_skim_video


def test_mp4_merge_failure_is_not_a_raw_ffmpeg_dump() -> None:
    error = classify_download_error("ERROR: Postprocessing: ffmpeg exited with merge to mp4")
    assert "picture and sound" in error.user_message


def test_clip_metadata_does_not_invent_a_vod_id() -> None:
    from clipforge.ingest.twitch_meta import metadata_from_info

    parsed = parse_twitch_url("https://www.twitch.tv/someone/clip/KindSlug")
    meta = metadata_from_info(parsed, {"id": "1781766988", "uploader": "Someone", "uploader_id": "someone", "duration": 22})
    assert meta.clip_slug == "KindSlug"
    assert meta.vod_id == "KindSlug"
    parent = metadata_from_info(parsed, {"id": "1781766988", "video_id": "v2956233994", "duration": 22})
    assert parent.vod_id == "2956233994"


def test_forbidden_vod_is_unavailable() -> None:
    error = classify_download_error("HTTP Error 403: Forbidden")
    assert isinstance(error, VodUnavailableError)
    assert "refused" in error.user_message.lower()


def test_missing_ffmpeg_names_the_tool() -> None:
    error = classify_download_error("You have requested downloading the video partially, but ffmpeg is not installed.")
    assert "ffmpeg" in error.user_message.lower()
    assert "picture and sound" not in error.user_message


def test_bad_links_name_the_problem() -> None:
    live = classify_download_error("This video is a live stream")
    assert "live" in live.user_message.lower()
    network = classify_download_error("Temporary failure in name resolution")
    assert "network" in network.user_message.lower()
    silent = classify_download_error("The download has no audio")
    assert "sound" in silent.user_message.lower()


def test_partial_download_sees_ffmpeg_when_path_has_none(monkeypatch) -> None:
    from yt_dlp.downloader.external import FFmpegFD

    from clipforge.core.ffmpeg import expose_ffmpeg

    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert FFmpegFD.available() is False
    expose_ffmpeg()
    assert FFmpegFD.available() is True


def test_sub_only_is_a_clear_error() -> None:
    error = classify_download_error("unauthorized_entitlements")
    assert isinstance(error, VodUnavailableError)
    assert "subscriber" in error.user_message.lower()


def test_downloader_uses_section_ranges(monkeypatch, tmp_path: Path) -> None:
    seen: dict = {}

    class FakeYDL:
        def __init__(self, opts):
            seen["opts"] = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            (tmp_path / "source.mp4").write_bytes(b"fake")

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYDL)
    downloader = YtDlpDownloader()
    blocked = classify_download_error("HTTP Error 403: Forbidden")
    assert isinstance(blocked, VodUnavailableError)
    assert "refused" in blocked.user_message
    missing_ffmpeg = classify_download_error("ffmpeg is not installed")
    assert isinstance(missing_ffmpeg, ClipForgeError)
    assert "ffmpeg" in missing_ffmpeg.user_message.lower()
    downloader.download(
        "https://www.twitch.tv/videos/1",
        tmp_path / "source.mp4",
        fmt="best",
        sections=[(1.0, 4.0)],
        cookies=None,
        config=None,  # type: ignore[arg-type]
    )
    assert "download_ranges" in seen["opts"]
