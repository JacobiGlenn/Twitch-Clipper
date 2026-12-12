"""Render the outro card. The Twitch glyph is pasted unchanged when the user supplied it."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from clipforge.core.config import AppConfig, PlatformPreset
from clipforge.core.paths import assets_dir


def username_y(config: AppConfig, preset: PlatformPreset) -> int:
    """Lowest safe line for the username: canvas height minus the platform's bottom inset and gap."""
    return config.encode.height - preset.safe_bottom - config.outro.username_gap_px


def render_card(
    dest: Path,
    config: AppConfig,
    preset: PlatformPreset,
    *,
    login: str,
    game: str,
    last_frame: Path | None,
    avatar: Path | None,
) -> Path:
    """Write a 1080×1920 PNG. Missing glyph falls back to a text wordmark."""
    width = config.encode.width
    height = config.encode.height
    image = _background(config, last_frame, width, height)
    draw = ImageDraw.Draw(image)
    fonts = assets_dir() / "fonts"
    headline_font = _font(fonts / "Lato-Bold.ttf", config.outro.headline_px)
    user_font = _font(fonts / "Lato-Bold.ttf", config.outro.username_px)
    sub_font = _font(fonts / "Lato-Regular.ttf", config.outro.subline_px)
    glyph = assets_dir() / "brand" / "twitch_glyph.png"
    if glyph.is_file():
        logo = Image.open(glyph).convert("RGBA")
        logo.thumbnail((180, 180))
        image.paste(logo, ((width - logo.width) // 2, preset.safe_top + 40), logo)
    else:
        draw.text((width // 2, preset.safe_top + 80), "TWITCH", font=headline_font, fill="white", anchor="mt")
    if avatar and avatar.is_file():
        _paste_circle(image, avatar, (width // 2, preset.safe_top + 360), 140)
    headline_y = int(height * 0.42)
    draw.text((width // 2, headline_y), config.outro.headline, font=headline_font, fill="white", anchor="mm")
    user_line = f"twitch.tv/{login}"
    y = username_y(config, preset)
    draw.text((width // 2, y), user_line, font=user_font, fill="white", anchor="mb")
    if game:
        sub = config.outro.subline_template.format(game=game)
        draw.text((width // 2, y - config.outro.username_px - 24), sub, font=sub_font, fill=(220, 220, 220), anchor="mb")
    dest.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(dest)
    return dest


def _background(config: AppConfig, last_frame: Path | None, width: int, height: int) -> Image.Image:
    if last_frame and last_frame.is_file():
        frame = Image.open(last_frame).convert("RGB")
        frame = frame.resize((width, height))
        frame = frame.filter(ImageFilter.GaussianBlur(radius=18))
        dark = Image.new("RGB", (width, height), (0, 0, 0))
        return Image.blend(frame, dark, 0.45)
    import numpy as np

    top = np.array(_hex(config.outro.fallback_color_top), dtype=np.float32)
    bottom = np.array(_hex(config.outro.fallback_color_bottom), dtype=np.float32)
    mix = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    column = (top * (1 - mix) + bottom * mix).astype(np.uint8)
    canvas = np.repeat(column[:, None, :], width, axis=1)
    return Image.fromarray(canvas, mode="RGB")


def _paste_circle(image: Image.Image, avatar: Path, center: tuple[int, int], diameter: int) -> None:
    pic = Image.open(avatar).convert("RGBA").resize((diameter, diameter))
    mask = Image.new("L", (diameter, diameter), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter - 1, diameter - 1), fill=255)
    pic.putalpha(mask)
    image.paste(pic, (center[0] - diameter // 2, center[1] - diameter // 2), pic)


def _font(path: Path, size: int) -> ImageFont.ImageFont:
    if path.is_file():
        return ImageFont.truetype(str(path), size=size)
    return ImageFont.load_default()


def _hex(value: str) -> tuple[int, int, int]:
    text = value.removeprefix("#")
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
