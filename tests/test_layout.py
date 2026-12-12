"""Stack layout keeps the facecam crop on top of the frame."""

from __future__ import annotations

from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.models import FaceRect, LayoutPlan, MediaProbe, VideoStreamInfo
from clipforge.edit.reframe import reframe_filter


def test_stack_puts_facecam_on_top(tmp_path, app_config) -> None:
    source = tmp_path / "frame.mp4"
    run_ffmpeg(
        app_config,
        [
            "-f", "lavfi", "-i", "color=c=blue:s=1280x720:d=1:r=30",
            "-f", "lavfi", "-i", "color=c=red:s=320x180:d=1:r=30",
            "-filter_complex", "[0:v][1:v]overlay=40:30",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(source),
        ],
    )
    probe = MediaProbe(
        path=str(source),
        duration_s=1,
        video=VideoStreamInfo(width=1280, height=720, fps=30, avg_fps=30),
    )
    plan = LayoutPlan(layout="stack", facecam=FaceRect(x=40, y=30, w=320, h=180))
    graph = reframe_filter(plan, probe, app_config, prefix="", tag="0")
    out = tmp_path / "stack.mp4"
    run_ffmpeg(
        app_config,
        ["-i", str(source), "-filter_complex", graph.replace("[vin0]", "[0:v]"), "-map", "[vout0]", "-frames:v", "1", "-c:v", "libx264", "-preset", "ultrafast", str(out)],
    )
    raw = tmp_path / "top.raw"
    run_ffmpeg(app_config, ["-i", str(out), "-vf", "crop=40:40:540:80", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", str(raw)])
    pixels = raw.read_bytes()
    red = sum(1 for i in range(0, len(pixels), 3) if pixels[i] > 180 and pixels[i + 2] < 80)
    assert red > 100
