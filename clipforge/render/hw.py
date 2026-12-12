"""Pick a hardware encoder only after a one-second test encode succeeds."""

from __future__ import annotations

from clipforge.core.config import AppConfig
from clipforge.core.ffmpeg import encoder_names, run_ffmpeg
from clipforge.core.logging import log_event, logger

_CANDIDATES = ("h264_nvenc", "h264_videotoolbox", "h264_qsv", "h264_amf")


def video_codec_args(encoder: str, config: AppConfig) -> list[str]:
    """Argument list for the chosen H.264 encoder."""
    enc = config.encode
    gop = max(1, int(round(enc.fps * enc.gop_s)))
    if encoder == "libx264":
        return [
            "-c:v",
            "libx264",
            "-preset",
            enc.preset,
            "-crf",
            str(enc.crf),
            "-profile:v",
            enc.profile,
            "-maxrate",
            enc.maxrate,
            "-bufsize",
            enc.bufsize,
            "-g",
            str(gop),
            "-pix_fmt",
            enc.pix_fmt,
        ]
    return [
        "-c:v",
        encoder,
        "-b:v",
        enc.maxrate,
        "-maxrate",
        enc.maxrate,
        "-bufsize",
        enc.bufsize,
        "-g",
        str(gop),
        "-pix_fmt",
        enc.pix_fmt,
    ]


def prove_encoder(encoder: str, config: AppConfig) -> bool:
    """Encode one second of color bars. Failure means the encoder is not usable."""
    try:
        run_ffmpeg(
            config,
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c=black:s=320x180:r={config.encode.fps}:d={config.encode.hw_test_s}",
                *video_codec_args(encoder, config),
                "-an",
                "-f",
                "null",
                "-",
            ],
            timeout=60,
        )
    except Exception:
        log_event(logger(), "encoder_rejected", encoder=encoder)
        return False
    log_event(logger(), "encoder_ok", encoder=encoder)
    return True


_CHOSEN: dict[tuple[str, int, float], str] = {}


def choose_encoder(config: AppConfig) -> str:
    """Return a proven encoder. auto tries hardware, then libx264."""
    key = (config.encode.video_encoder, config.encode.fps, config.encode.hw_test_s)
    cached = _CHOSEN.get(key)
    if cached:
        return cached
    chosen = _choose_encoder(config)
    _CHOSEN[key] = chosen
    return chosen


def _choose_encoder(config: AppConfig) -> str:
    """Prove one encoder. Callers should use choose_encoder."""
    requested = config.encode.video_encoder
    if requested and requested != "auto":
        if prove_encoder(requested, config):
            return requested
        return "libx264" if prove_encoder("libx264", config) else requested
    available = encoder_names(config)
    for name in _CANDIDATES:
        if name in available and prove_encoder(name, config):
            return name
    return "libx264"
