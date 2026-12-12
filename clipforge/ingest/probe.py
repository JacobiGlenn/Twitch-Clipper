"""ffprobe wrapper and the normalization decisions that follow from it."""

from __future__ import annotations

import json
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import ClipForgeError
from clipforge.core.ffmpeg import run_ffprobe
from clipforge.core.models import AudioStreamInfo, MediaProbe, VideoStreamInfo


def _rate(value: str | None) -> float:
    if not value or value in {"0/0", "N/A"}:
        return 0.0
    if "/" in value:
        num, den = value.split("/", 1)
        denom = float(den)
        if denom == 0:
            return 0.0
        return float(num) / denom
    return float(value)


def probe_media(path: Path, config: AppConfig, *, allow_audio_only: bool = False) -> MediaProbe:
    """Read format and stream metadata."""
    if not path.is_file():
        raise ClipForgeError(f"File not found: {path}")
    proc = run_ffprobe(
        config,
        ["-print_format", "json", "-show_format", "-show_streams", str(path)],
    )
    payload = json.loads(proc.stdout or "{}")
    fmt = payload.get("format") or {}
    duration = float(fmt.get("duration") or 0)
    bit_rate = int(float(fmt.get("bit_rate") or 0))
    video: VideoStreamInfo | None = None
    audio: list[AudioStreamInfo] = []
    warnings: list[str] = []
    for stream in payload.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "video" and video is None:
            fps = _rate(stream.get("r_frame_rate"))
            avg = _rate(stream.get("avg_frame_rate")) or fps
            vfr = False
            if fps and avg:
                vfr = abs(fps - avg) / max(fps, 1e-6) > config.probe.vfr_ratio_tolerance
            rotation = _rotation(stream)
            transfer = str(stream.get("color_transfer") or "")
            primaries = str(stream.get("color_primaries") or "")
            hdr = transfer in {"smpte2084", "arib-std-b67"} or primaries == "bt2020"
            field = str(stream.get("field_order") or "progressive")
            interlaced = field not in {"progressive", "unknown", ""}
            video = VideoStreamInfo(
                width=int(stream.get("width") or 0),
                height=int(stream.get("height") or 0),
                fps=fps or avg or float(config.encode.fps),
                avg_fps=avg or fps,
                vfr=vfr,
                rotation=rotation,
                hdr=hdr,
                interlaced=interlaced,
                pix_fmt=str(stream.get("pix_fmt") or ""),
                duration_s=float(stream.get("duration") or duration),
            )
            if vfr:
                warnings.append("Variable frame rate will be converted to a constant rate.")
            if hdr:
                warnings.append("HDR source will be tone-mapped to SDR.")
            if interlaced:
                warnings.append("Interlaced source will be deinterlaced.")
            if rotation:
                warnings.append(f"Rotation of {rotation} degrees will be applied.")
        elif kind == "audio":
            audio.append(
                AudioStreamInfo(
                    index=int(stream.get("index") or len(audio)),
                    codec=str(stream.get("codec_name") or ""),
                    channels=int(stream.get("channels") or 0),
                    sample_rate=int(stream.get("sample_rate") or 0),
                    language=(stream.get("tags") or {}).get("language"),
                )
            )
    if video is None and not allow_audio_only:
        raise ClipForgeError(f"{path.name} has no picture. ClipForge needs a file with picture and sound.")
    if not audio:
        raise ClipForgeError(f"{path.name} has no sound. ClipForge needs a file with picture and sound.")
    return MediaProbe(
        path=str(path),
        duration_s=duration or (video.duration_s if video else 0),
        bit_rate=bit_rate,
        format_name=str(fmt.get("format_name") or ""),
        video=video,
        audio_streams=audio,
        warnings=warnings,
    )


def _rotation(stream: dict) -> int:
    tags = stream.get("tags") or {}
    raw = tags.get("rotate")
    if raw is not None:
        try:
            return int(raw) % 360
        except ValueError:
            return 0
    for side in stream.get("side_data_list") or []:
        if side.get("rotation") is not None:
            try:
                return int(side["rotation"]) % 360
            except (TypeError, ValueError):
                return 0
    return 0


def normalization_filters(probe: MediaProbe, fps: int) -> list[str]:
    """ffmpeg video filters that correct VFR, rotation, HDR, and interlacing."""
    filters: list[str] = []
    video = probe.video
    if video is None:
        return [f"fps={fps}"]
    if video.interlaced:
        filters.append("yadif")
    if video.rotation == 90:
        filters.append("transpose=1")
    elif video.rotation == 270:
        filters.append("transpose=2")
    elif video.rotation == 180:
        filters.append("hflip,vflip")
    if video.hdr:
        filters.append(
            "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
        )
    filters.append(f"fps={fps}")
    return filters


def select_audio_index(probe: MediaProbe, track_number: int) -> int:
    """Map a 1-based track choice to an ffmpeg audio stream index."""
    if not probe.audio_streams:
        raise ClipForgeError("This file has no audio track to analyze.")
    index = track_number - 1
    if index < 0 or index >= len(probe.audio_streams):
        raise ClipForgeError(
            f"Audio track {track_number} is not in this file. It has {len(probe.audio_streams)} track(s)."
        )
    return index
