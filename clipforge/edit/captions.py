"""ASS word-highlight captions, a sidecar SRT, and the three-word hook overlay."""

from __future__ import annotations

from pathlib import Path

from clipforge.core.config import AppConfig, CaptionStyle, PlatformPreset
from clipforge.core.models import TextPlacement, WordToken
from clipforge.core.paths import assets_dir
from clipforge.core.util import ass_escape, ass_timestamp, srt_timestamp


def align_caption_words(words: list[WordToken], config: AppConfig, duration_s: float | None = None) -> list[WordToken]:
    """Shift word times onto the spoken audio. Whisper often starts a word late."""
    lead = max(0.0, config.captions.lead_s)
    lag = config.captions.lag_s
    aligned: list[WordToken] = []
    for word in words:
        start = max(0.0, word.start - lead + lag)
        end = max(start + 0.04, word.end - lead + lag)
        if duration_s is not None:
            start = min(start, max(0.0, duration_s))
            end = min(max(end, start + 0.04), max(duration_s, start + 0.04))
        aligned.append(word.model_copy(update={"start": start, "end": end}))
    return aligned


def chunk_words(words: list[WordToken], max_words: int, max_lines: int, max_chars: int) -> list[list[WordToken]]:
    """Group words into chunks that fit the line budget. Break after punctuation when possible."""
    chunks: list[list[WordToken]] = []
    current: list[WordToken] = []
    line_chars = 0
    lines = 1
    for word in words:
        token = word.text.strip()
        if not token:
            continue
        extra = len(token) + (1 if current else 0)
        overflow = current and (len(current) >= max_words or line_chars + extra > max_chars)
        if overflow:
            if lines >= max_lines or len(current) >= max(1, max_words // max_lines):
                chunks.append(current)
                current = []
                line_chars = 0
                lines = 1
            else:
                lines += 1
                line_chars = 0
        current.append(word)
        line_chars += len(token) + 1
        if token.endswith((".", "!", "?")) and len(current) >= 2:
            chunks.append(current)
            current = []
            line_chars = 0
            lines = 1
    if current:
        chunks.append(current)
    return chunks


def write_srt(chunks: list[list[WordToken]], dest: Path) -> Path:
    """Write one cue per chunk."""
    lines: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        if not chunk:
            continue
        lines.append(str(index))
        lines.append(f"{srt_timestamp(chunk[0].start)} --> {srt_timestamp(chunk[-1].end)}")
        lines.append(" ".join(word.text.strip() for word in chunk))
        lines.append("")
    dest.write_text("\n".join(lines), encoding="utf-8")
    return dest


def default_caption_placement(config: AppConfig) -> TextPlacement:
    """Placement used when a clip has no editor override."""
    return TextPlacement(
        y_fraction=config.captions.y_fraction,
        scale=config.captions.scale,
        x_fraction=config.captions.x_fraction,
    )


def default_hook_placement(config: AppConfig) -> TextPlacement:
    """Hook placement used when a clip has no editor override."""
    return TextPlacement(
        y_fraction=config.hook.y_fraction,
        scale=config.hook.scale,
        x_fraction=config.hook.x_fraction,
    )


def write_ass(
    chunks: list[list[WordToken]],
    dest: Path,
    style: CaptionStyle,
    preset: PlatformPreset,
    config: AppConfig,
    hook: str,
    caption: TextPlacement | None = None,
    hook_place: TextPlacement | None = None,
) -> Path:
    """Burn-ready ASS with a colour change on the active word and a hook at the top."""
    width = config.encode.width
    height = config.encode.height
    caption_place = caption or default_caption_placement(config)
    hook_place = hook_place or default_hook_placement(config)
    y = int(height * caption_place.y_fraction)
    x = int(width * caption_place.x_fraction)
    cap_scale = max(1, int(round(caption_place.scale * 100)))
    header = _header(style, preset, config, caption_place, hook_place)
    events = [header]
    for index, chunk in enumerate(chunks):
        following = chunks[index + 1][0].start if index + 1 < len(chunks) else chunk[-1].end
        for word_index, active in enumerate(chunk):
            if word_index + 1 < len(chunk):
                end = chunk[word_index + 1].start
            else:
                end = following
            if end - active.end > config.captions.hold_gap_s:
                end = active.end + config.captions.hold_gap_s
            end = max(end, active.end)
            text = _chunk_text(chunk, active, style)
            events.append(
                "Dialogue: 0,{start},{end},{style},,0,0,0,,{{\\an5\\pos({x},{y})\\fscx{scale}\\fscy{scale}}}{text}".format(
                    start=ass_timestamp(active.start),
                    end=ass_timestamp(end),
                    style=style.font,
                    x=x,
                    y=y,
                    scale=cap_scale,
                    text=text,
                )
            )
    hook_y = int(height * hook_place.y_fraction)
    hook_x = int(width * hook_place.x_fraction)
    hook_scale = max(1, int(round(hook_place.scale * 100)))
    events.append(
        "Dialogue: 1,{start},{end},Hook,,0,0,0,,{{\\an8\\pos({x},{y})\\fscx{scale}\\fscy{scale}\\fad(200,200)}}{text}".format(
            start=ass_timestamp(0),
            end=ass_timestamp(preset.hook_duration_s),
            x=hook_x,
            y=hook_y,
            scale=hook_scale,
            text=ass_escape(hook),
        )
    )
    dest.write_text("\n".join(events) + "\n", encoding="utf-8")
    return dest


def font_dir() -> Path:
    """Directory passed to the ass filter as fontsdir."""
    return assets_dir() / "fonts"


def _chunk_text(chunk: list[WordToken], active: WordToken, style: CaptionStyle) -> str:
    parts: list[str] = []
    for word in chunk:
        token = ass_escape(word.text.strip())
        if word.index == active.index and word.start == active.start:
            parts.append(f"{{\\c{style.highlight}\\fscx110\\fscy110}}{token}{{\\c{style.primary}\\fscx100\\fscy100}}")
        else:
            parts.append(f"{{\\c{style.primary}}}{token}")
    return " ".join(parts)


def _header(
    style: CaptionStyle,
    preset: PlatformPreset,
    config: AppConfig,
    caption: TextPlacement,
    hook: TextPlacement,
) -> str:
    bold = -1 if style.bold else 0
    border_style = 3 if style.box else 1
    outline = 0 if style.box else style.outline_px
    back = style.back if style.box else "&H00000000"
    margin_l = preset.safe_left
    margin_r = preset.safe_right
    primary = style.primary
    cap_size = max(1, int(round(style.size * caption.scale)))
    hook_size = max(1, int(round((style.size + 8) * hook.scale)))
    return "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {config.encode.width}",
            f"PlayResY: {config.encode.height}",
            "WrapStyle: 0",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            (
                f"Style: {style.font},{style.font},{cap_size},{primary},{style.highlight},{style.outline},{back},"
                f"{bold},0,0,0,100,100,0,0,{border_style},{outline},{style.shadow},5,{margin_l},{margin_r},0,1"
            ),
            (
                f"Style: Hook,{style.font},{hook_size},{primary},{style.highlight},{style.outline},{back},"
                f"-1,0,0,0,100,100,0,0,1,{max(outline, 4)},0,8,{margin_l},{margin_r},0,1"
            ),
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )
