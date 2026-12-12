"""Cut, reframe, caption, loudness-normalize, and append the outro."""

from __future__ import annotations

from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import ClipForgeError
from clipforge.core.ffmpeg import escape_filter_path, run_ffmpeg
from clipforge.core.models import EDL, LayoutPlan, MediaProbe
from clipforge.edit.captions import font_dir
from clipforge.edit.reframe import reframe_filter
from clipforge.ingest.probe import normalization_filters
from clipforge.render.hw import video_codec_args
from clipforge.render.loudness import loudnorm_filter, measure

# MusicMix is imported only when a caller passes a mix. The disabled path does not load it.


def render_body(
    source: Path,
    dest: Path,
    edl: EDL,
    probe: MediaProbe,
    plan: LayoutPlan,
    ass_path: Path,
    config: AppConfig,
    encoder: str,
    *,
    audio_index: int,
    bleeps: list[tuple[float, float]],
    music=None,
) -> Path:
    """Encode the clip body without the outro."""
    measured = None
    if config.encode.measure_loudness:
        wav = dest.with_suffix(".analysis.wav")
        _render_audio(source, wav, edl, config, audio_index, bleeps, measured=None, apply_loudnorm=False, music=music)
        measured = measure(wav, config)
    graph = _video_graph(edl, probe, plan, ass_path, config, audio_index, bleeps, measured, music=music)
    enc = config.encode
    inputs = ["-i", str(source)]
    if music is not None:
        from clipforge.audio.mix import input_args

        inputs.extend(input_args(music))
    run_ffmpeg(
        config,
        [
            *inputs,
            "-filter_complex",
            graph,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            *video_codec_args(encoder, config),
            "-r",
            str(enc.fps),
            "-c:a",
            "aac",
            "-b:a",
            enc.audio_bitrate,
            "-ar",
            str(enc.audio_rate),
            "-ac",
            str(enc.audio_channels),
            "-movflags",
            "+faststart",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            str(dest),
        ],
    )
    return dest


def render_outro_video(card: Path, dest: Path, config: AppConfig, encoder: str) -> Path:
    """Encode the card to exactly duration_s at the delivery frame rate."""
    enc = config.encode
    frames = max(1, int(round(config.outro.duration_s * enc.fps)))
    fade = config.outro.fade_in_s
    run_ffmpeg(
        config,
        [
            "-loop",
            "1",
            "-framerate",
            str(enc.fps),
            "-i",
            str(card),
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r={enc.audio_rate}:cl=stereo",
            "-filter_complex",
            f"[0:v]scale={enc.width}:{enc.height},fps={enc.fps},format={enc.pix_fmt},fade=t=in:st=0:d={fade},setsar=1[v]",
            "-map",
            "[v]",
            "-map",
            "1:a:0",
            "-frames:v",
            str(frames),
            *video_codec_args(encoder, config),
            "-c:a",
            "aac",
            "-b:a",
            enc.audio_bitrate,
            "-ar",
            str(enc.audio_rate),
            "-ac",
            str(enc.audio_channels),
            "-t",
            f"{config.outro.duration_s:.3f}",
            "-shortest",
            str(dest),
        ],
    )
    return dest


def concat_body_outro(body: Path, outro: Path, dest: Path, config: AppConfig, encoder: str) -> Path:
    """Join the body and the outro. A matching pair is copied; otherwise it is re-encoded."""
    if config.encode.concat_copy and _concat_copy(body, outro, dest, config):
        return dest
    enc = config.encode
    fade = config.outro.audio_fade_s
    run_ffmpeg(
        config,
        [
            "-i",
            str(body),
            "-i",
            str(outro),
            "-filter_complex",
            "[0:v]setsar=1[v0];[1:v]setsar=1[v1];"
            f"[0:a]areverse,afade=t=in:d={fade},areverse[a0];"
            "[v0][a0][v1][1:a]concat=n=2:v=1:a=1[v][a]",
            "-map",
            "[v]",
            "-map",
            "[a]",
            *video_codec_args(encoder, config),
            "-r",
            str(enc.fps),
            "-c:a",
            "aac",
            "-b:a",
            enc.audio_bitrate,
            "-ar",
            str(enc.audio_rate),
            "-ac",
            str(enc.audio_channels),
            "-movflags",
            "+faststart",
            str(dest),
        ],
    )
    return dest


def _render_audio(
    source: Path,
    dest: Path,
    edl: EDL,
    config: AppConfig,
    audio_index: int,
    bleeps: list[tuple[float, float]],
    measured: dict[str, str] | None,
    *,
    apply_loudnorm: bool,
    music=None,
) -> None:
    graph = _audio_graph(edl, config, audio_index, bleeps, measured, apply_loudnorm=apply_loudnorm, music=music)
    inputs = ["-i", str(source)]
    if music is not None:
        from clipforge.audio.mix import input_args

        inputs.extend(input_args(music))
    run_ffmpeg(
        config,
        [*inputs, "-filter_complex", graph, "-map", "[aout]", str(dest)],
    )


def _concat_copy(body: Path, outro: Path, dest: Path, config: AppConfig) -> bool:
    listing = dest.with_suffix(".txt")

    def line(path: Path) -> str:
        text = path.resolve().as_posix().replace("'", "'\\''")
        return f"file '{text}'\n"

    listing.write_text(line(body) + line(outro), encoding="utf-8")
    try:
        run_ffmpeg(
            config,
            ["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(dest)],
        )
    except ClipForgeError:
        dest.unlink(missing_ok=True)
        return False
    finally:
        listing.unlink(missing_ok=True)
    return dest.is_file() and dest.stat().st_size > 0


def _audio_graph(
    edl: EDL,
    config: AppConfig,
    audio_index: int,
    bleeps: list[tuple[float, float]],
    measured: dict[str, str] | None,
    *,
    apply_loudnorm: bool = True,
    music=None,
) -> str:
    enc = config.encode
    fade = config.edit.audio_crossfade_s
    parts: list[str] = []
    labels: list[str] = []
    for index, segment in enumerate(edl.segments):
        duration = max(0.05, segment.src_end - segment.src_start)
        fade_out = f",afade=t=out:st={max(0.0, duration - fade):.3f}:d={fade:.3f}" if index < len(edl.segments) - 1 else ""
        fade_in = f",afade=t=in:d={fade:.3f}" if index else ""
        parts.append(
            f"[0:a:{audio_index}]atrim=start={segment.src_start:.3f}:end={segment.src_end:.3f},"
            f"asetpts=PTS-STARTPTS,aresample={enc.audio_rate},aformat=channel_layouts=stereo"
            f"{fade_in}{fade_out}[a{index}]"
        )
        labels.append(f"[a{index}]")
    if len(labels) == 1:
        chain = f"{labels[0]}anull[ajoin]"
        parts.append(chain)
    else:
        parts.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[ajoin]")
    current = "ajoin"
    if bleeps:
        total = max(0.2, sum(segment.src_end - segment.src_start for segment in edl.segments))
        enable = "+".join(f"between(t,{start:.3f},{end:.3f})" for start, end in bleeps)
        hz = config.sensitive.bleep_hz
        gain = config.sensitive.bleep_gain
        parts.append(f"[{current}]volume=0:enable='{enable}'[ducked]")
        parts.append(
            f"aevalsrc=sin(2*PI*{hz}*t)*{gain}:d={total:.3f},"
            f"aformat=channel_layouts=stereo,volume=0:enable='not({enable})'[beep]"
        )
        parts.append("[ducked][beep]amix=inputs=2:normalize=0:duration=first[ableep]")
        current = "ableep"
    if music is not None:
        from clipforge.audio.mix import mix_filters
        from clipforge.audio.settings import load_music_settings

        extra, current = mix_filters(current, music, load_music_settings(), enc.audio_rate)
        parts.extend(extra)
    if apply_loudnorm:
        parts.append(f"[{current}]{loudnorm_filter(config, measured)}[aout]")
    else:
        parts.append(f"[{current}]anull[aout]")
    return ";".join(parts)


def _video_graph(
    edl: EDL,
    probe: MediaProbe,
    plan: LayoutPlan,
    ass_path: Path,
    config: AppConfig,
    audio_index: int,
    bleeps: list[tuple[float, float]],
    measured: dict[str, str] | None,
    music=None,
) -> str:
    norm = ",".join(normalization_filters(probe, config.encode.fps))
    prefix = f"{norm},setpts=PTS-STARTPTS" if norm else "setpts=PTS-STARTPTS"
    # reframe_filter expects [vin]. Feed each trim into a copy of the chain.
    video_parts: list[str] = []
    vlabels: list[str] = []
    for index, segment in enumerate(edl.segments):
        video_parts.append(
            f"[0:v]trim=start={segment.src_start:.3f}:end={segment.src_end:.3f},setpts=PTS-STARTPTS[vin{index}]"
        )
        chain = reframe_filter(plan, probe, config, prefix, tag=str(index))
        chain = chain.replace(f"[vout{index}]", f"[v{index}]")
        video_parts.append(chain)
        vlabels.append(f"[v{index}]")
    audio = _audio_graph(edl, config, audio_index, bleeps, measured, music=music)
    # audio graph ends in [aout] and starts from [0:a]. Combine.
    if len(vlabels) == 1:
        video_tail = f"{vlabels[0]}null[vcat]"
    else:
        video_tail = f"{''.join(vlabels)}concat=n={len(vlabels)}:v=1:a=0[vcat]"
    fonts = escape_filter_path(font_dir())
    ass = escape_filter_path(ass_path)
    burn = f"[vcat]ass=filename='{ass}':fontsdir='{fonts}'[vout]"
    return ";".join(video_parts + [video_tail, burn, audio])
