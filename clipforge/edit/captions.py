"""ASS word-highlight captions, a sidecar SRT, and the three-word hook overlay."""

from __future__ import annotations

from pathlib import Path

from clipforge.core.config import AppConfig, CaptionStyle, PlatformPreset
from clipforge.core.models import WordToken
from clipforge.core.paths import assets_dir
from clipforge.core.util import ass_escape, ass_timestamp, srt_timestamp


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


def write_ass(
    chunks: list[list[WordToken]],
    dest: Path,
    style: CaptionStyle,
    preset: PlatformPreset,
    config: AppConfig,
    hook: str,
) -> Path:
    """Burn-ready ASS with a colour change on the active word and a hook at the top."""
    width = config.encode.width
    height = config.encode.height
    y = int(height * config.captions.y_fraction)
    x = width // 2
    header = _header(style, preset, config)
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
                "Dialogue: 0,{start},{end},{style},,0,0,0,,{{\\an5\\pos({x},{y})}}{text}".format(
                    start=ass_timestamp(active.start),
                    end=ass_timestamp(end),
                    style=style.font,
                    x=x,
                    y=y,
                    text=text,
                )
            )
    hook_y = preset.safe_top + 80
    events.append(
        "Dialogue: 1,{start},{end},Hook,,0,0,0,,{{\\an8\\pos({x},{y})\\fad(200,200)}}{text}".format(
            start=ass_timestamp(0),
            end=ass_timestamp(preset.hook_duration_s),
            x=x,
            y=hook_y,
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


def _header(style: CaptionStyle, preset: PlatformPreset, config: AppConfig) -> str:
    bold = -1 if style.bold else 0
    border_style = 3 if style.box else 1
    outline = 0 if style.box else style.outline_px
    back = style.back if style.box else "&H00000000"
    margin_l = preset.safe_left
    margin_r = preset.safe_right
    primary = style.primary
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
                f"Style: {style.font},{style.font},{style.size},{primary},{style.highlight},{style.outline},{back},"
                f"{bold},0,0,0,100,100,0,0,{border_style},{outline},{style.shadow},5,{margin_l},{margin_r},0,1"
            ),
            (
                f"Style: Hook,{style.font},{style.size + 8},{primary},{style.highlight},{style.outline},{back},"
                f"-1,0,0,0,100,100,0,0,1,{max(outline, 4)},0,8,{margin_l},{margin_r},0,1"
            ),
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )
