"""Design tokens loaded from config/design.yaml."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from clipforge.core.paths import config_dir


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpaceTokens(_Strict):
    xxs: int
    xs: int
    sm: int
    md: int
    lg: int
    xl: int
    xxl: int


class TypeTokens(_Strict):
    eyebrow: int
    caption: int
    body: int
    body_large: int
    title: int
    display: int
    weight_regular: int
    weight_bold: int
    display_tracking_px: int


class RadiusTokens(_Strict):
    sm: int
    md: int
    lg: int
    pill: int


class MotionTokens(_Strict):
    fast_ms: int
    base_ms: int
    slow_ms: int
    toast_ms: int


class FocusTokens(_Strict):
    ring_px: int
    ring_offset_px: int


class HitTokens(_Strict):
    min_px: int
    tab_height_px: int
    button_pad_x: int
    button_pad_y: int


class ActionTokens(_Strict):
    min_width_px: int
    icon_px: int


class LogoTokens(_Strict):
    header_px: int
    icon_px: int
    fill_ratio: float = 0.90
    word: str
    font_family: str
    fallback_families: list[str]


class ColorTokens(_Strict):
    bg: str
    bg_raise: str
    surface: str
    surface_raise: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_text: str
    danger: str
    danger_text: str
    warning: str
    warning_text: str
    success: str
    focus: str
    disabled_bg: str
    disabled_text: str
    disabled_border: str
    error_bg: str
    error_text: str
    error_border: str
    blast: str
    blast_alpha: int


class LibraryTokens(_Strict):
    """Library list sizes. Screens read these instead of hardcoded pixels."""

    page_size: int
    thumb_width: int
    thumb_height: int
    preview_width: int
    preview_height: int
    card_min_width: int
    search_min_width: int


class DesignTokens(_Strict):
    """Spacing, type, color, radius, and motion for the desktop window."""

    space: SpaceTokens
    type: TypeTokens
    radius: RadiusTokens
    motion: MotionTokens
    focus: FocusTokens
    hit: HitTokens
    action: ActionTokens
    logo: LogoTokens
    color: ColorTokens
    library: LibraryTokens


@lru_cache(maxsize=1)
def load_tokens(path: Path | None = None) -> DesignTokens:
    """Read the design token file."""
    target = path or (config_dir() / "design.yaml")
    payload = yaml.safe_load(target.read_text(encoding="utf-8"))
    return DesignTokens.model_validate(payload)


def relative_luminance(hex_color: str) -> float:
    """WCAG relative luminance for a #RRGGBB color."""
    raw = hex_color.lstrip("#")
    channels = [int(raw[index : index + 2], 16) / 255 for index in (0, 2, 4)]

    def linear(channel: float) -> float:
        if channel <= 0.04045:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG contrast ratio between two #RRGGBB colors."""
    first = relative_luminance(foreground)
    second = relative_luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)
