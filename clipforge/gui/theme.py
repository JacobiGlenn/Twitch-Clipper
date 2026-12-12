"""Qt stylesheet built from the design tokens."""

from __future__ import annotations

from clipforge.gui.fonts import BODY_FAMILY, DISPLAY_FAMILY, load_ui_fonts
from clipforge.gui.tokens import DesignTokens, load_tokens


def style_sheet(tokens: DesignTokens | None = None) -> str:
    """Qt stylesheet for the desktop window."""
    load_ui_fonts()
    t = tokens or load_tokens()
    c = t.color
    s = t.space
    r = t.radius
    ty = t.type
    hit = t.hit
    focus = t.focus
    return f"""
    QWidget {{
        background: {c.bg};
        color: {c.text};
        font-family: "{BODY_FAMILY}";
        font-size: {ty.body}px;
    }}
    QLabel {{ background: transparent; }}
    QWidget#logoMark {{
        background: transparent;
        border: none;
    }}
    QLabel#eyebrow {{
        color: {c.text_muted};
        font-size: {ty.eyebrow}px;
        font-weight: {ty.weight_bold};
        letter-spacing: 1px;
    }}
    QLabel#hero, QLabel#stageTitle {{
        font-family: "{DISPLAY_FAMILY}";
        font-size: {ty.display}px;
        font-weight: {ty.weight_regular};
        letter-spacing: {ty.display_tracking_px}px;
        color: {c.text};
        background: transparent;
    }}
    QLabel#stageTitle {{ font-size: {ty.title}px; }}
    QLabel#hint, QLabel#destinationChip, QLabel#spaceLabel, QLabel#stageChecklist {{
        color: {c.text_muted};
        font-size: {ty.body}px;
    }}
    QLabel#stageChecklist {{
        color: {c.text};
        font-size: {ty.caption}px;
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QListWidget, QTableWidget {{
        background: {c.surface};
        color: {c.text};
        border: 1px solid {c.border};
        border-radius: {r.md}px;
        padding: {s.sm}px {s.md}px;
        selection-background-color: {c.accent};
        selection-color: {c.accent_text};
        min-height: {hit.min_px - s.md}px;
    }}
    QLineEdit#linkInput {{
        font-size: {ty.body_large}px;
        padding: {s.md}px {s.md}px;
        min-height: {hit.min_px}px;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
        border: {focus.ring_px}px solid {c.focus};
    }}
    QPushButton {{
        min-height: {hit.min_px}px;
        padding: {hit.button_pad_y}px {hit.button_pad_x}px;
    }}
    QPushButton#primary {{
        background: {c.accent};
        color: {c.accent_text};
        border: {focus.ring_px}px solid {c.accent};
        border-radius: {r.md}px;
        padding: {s.sm}px {s.md}px;
        font-size: {ty.body_large}px;
        font-weight: {ty.weight_bold};
    }}
    QPushButton#primary:hover {{ background: {c.accent_hover}; border-color: {c.accent_hover}; }}
    QPushButton#primary:pressed {{ background: {c.accent_pressed}; }}
    QPushButton#primary:focus {{ border-color: {c.focus}; }}
    QPushButton#primary:disabled {{
        background: {c.disabled_bg};
        color: {c.disabled_text};
        border-color: {c.disabled_border};
    }}
    QPushButton#secondary {{
        background: {c.surface};
        color: {c.text};
        border: 1px solid {c.border_strong};
        border-radius: {r.md}px;
        padding: {s.sm}px {s.md}px;
        font-size: {ty.body}px;
        font-weight: {ty.weight_bold};
    }}
    QPushButton#secondary:hover {{ border-color: {c.accent}; }}
    QPushButton#secondary:focus {{ border: {focus.ring_px}px solid {c.focus}; }}
    QPushButton#secondary:disabled {{
        color: {c.disabled_text};
        border-color: {c.disabled_border};
        background: {c.disabled_bg};
    }}
    QPushButton#danger {{
        background: {c.danger};
        color: {c.danger_text};
        border: {focus.ring_px}px solid {c.danger};
        border-radius: {r.md}px;
        font-weight: {ty.weight_bold};
    }}
    QPushButton#danger:focus {{ border-color: {c.focus}; }}
    QPushButton#danger:disabled {{
        background: {c.disabled_bg};
        color: {c.disabled_text};
        border-color: {c.disabled_border};
    }}
    QPushButton#textButton, QPushButton#chooseDestination {{
        background: transparent;
        color: {c.text};
        border: {focus.ring_px}px solid transparent;
        border-radius: {r.sm}px;
        text-align: left;
        padding: {s.xs}px {s.xs}px;
        min-height: {hit.min_px}px;
    }}
    QPushButton#textButton:hover, QPushButton#chooseDestination:hover {{ color: {c.accent}; }}
    QPushButton#textButton:focus, QPushButton#chooseDestination:focus {{ border-color: {c.focus}; }}
    QPushButton#textButton:checked {{ color: {c.accent}; }}
    QPushButton#tabButton {{
        background: transparent;
        color: {c.text_muted};
        border: none;
        border-bottom: 3px solid transparent;
        border-radius: 0;
        min-height: {hit.tab_height_px}px;
        min-width: {hit.min_px * 2}px;
        padding: {s.xs}px {s.md}px;
        font-family: "{DISPLAY_FAMILY}";
        font-size: {ty.title}px;
        letter-spacing: 1px;
    }}
    QPushButton#tabButton:checked {{
        color: {c.text};
        border-bottom: 3px solid {c.accent};
    }}
    QPushButton#tabButton:focus {{
        border: {focus.ring_px}px solid {c.focus};
        border-bottom: 3px solid {c.accent};
    }}
    QPushButton#starButton {{
        background: transparent;
        color: {c.text};
        border: {focus.ring_px}px solid transparent;
        font-size: {ty.body_large}px;
        min-width: {hit.min_px}px;
        min-height: {hit.min_px}px;
        padding: 0;
    }}
    QPushButton#starButton:checked {{ color: {c.accent}; }}
    QPushButton#starButton:focus {{ border-color: {c.focus}; }}
    QPushButton#tagButton {{
        background: {c.surface};
        color: {c.text};
        border: 1px solid {c.border};
        border-radius: {r.md}px;
        padding: {s.xs}px {s.sm}px;
        font-size: {ty.caption}px;
        min-height: {hit.min_px}px;
    }}
    QPushButton#tagButton:checked {{
        border-color: {c.accent};
        color: {c.accent};
    }}
    QPushButton#tagButton:focus {{ border: {focus.ring_px}px solid {c.focus}; }}
    QDialog#aboutDialog {{
        background: {c.surface};
        color: {c.text};
        border: 1px solid {c.border};
    }}
    QListWidget:focus {{
        border: {focus.ring_px}px solid {c.focus};
    }}
    QSlider::groove:horizontal {{
        height: 6px;
        background: {c.border};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        width: 16px;
        margin: -6px 0;
        background: {c.accent};
        border-radius: 8px;
    }}
    QSlider:focus {{
        border: {focus.ring_px}px solid {c.focus};
    }}
    QScrollArea {{ border: none; background: transparent; }}
    QCheckBox {{
        background: transparent;
        spacing: {s.sm}px;
        color: {c.text};
        min-height: {hit.min_px}px;
    }}
    QCheckBox:focus {{
        border: {focus.ring_px}px solid {c.focus};
        border-radius: {r.sm}px;
    }}
    QCheckBox#captionsToggle {{
        color: {c.text};
        font-weight: {ty.weight_bold};
        padding: 0 {s.xs}px;
    }}
    QProgressBar {{
        background: {c.surface};
        border: none;
        border-radius: {r.sm}px;
        max-height: 10px;
        text-align: center;
        color: {c.text};
    }}
    QProgressBar::chunk {{ background: {c.accent}; border-radius: {r.sm}px; }}
    QFrame#clipTile, QFrame#clipCard, QFrame#card, QFrame#libraryCard, QFrame#libraryPreview {{
        background: {c.surface};
        border: 1px solid {c.border};
        border-radius: {r.lg}px;
    }}
    QFrame#clipTile[selected="true"], QFrame#libraryCard[selected="true"] {{
        border-color: {c.accent};
    }}
    QFrame#libraryCard[missing="true"] {{
        border-color: {c.error_border};
    }}
    QFrame#clipTile:focus, QFrame#libraryCard:focus, QFrame#card:focus, QFrame#libraryPreview:focus {{
        border: {focus.ring_px}px solid {c.focus};
    }}
    QLineEdit#librarySearch {{
        min-width: {t.library.search_min_width}px;
    }}
    QLabel#clipThumb {{
        background: {c.bg};
        border-radius: {r.sm}px;
        color: {c.text_muted};
    }}
    QLabel#clipScore {{ color: {c.accent}; font-weight: {ty.weight_bold}; font-size: {ty.body_large}px; }}
    QLabel#clipTitle {{ font-weight: {ty.weight_bold}; background: transparent; }}
    QLabel#clipBadges, QLabel#clipMeta {{ color: {c.text_muted}; font-size: {ty.caption}px; background: transparent; }}
    QLineEdit#hookEdit {{ font-weight: {ty.weight_bold}; padding: {s.xs}px {s.sm}px; }}
    QLabel#dropZone, QFrame#dropZone {{
        background: {c.surface};
        color: {c.text_muted};
        border: 1px dashed {c.border_strong};
        border-radius: {r.lg}px;
        padding: {s.md}px;
    }}
    QLabel#dropZone:focus, QFrame#dropZone:focus {{ border: {focus.ring_px}px solid {c.focus}; }}
    QLabel#firstRun {{
        background: {c.surface};
        color: {c.text};
        border: 1px solid {c.border};
        border-radius: {r.md}px;
        padding: {s.sm}px {s.md}px;
    }}
    QLabel#errorBanner {{
        background: {c.error_bg};
        color: {c.error_text};
        border: 1px solid {c.error_border};
        border-radius: {r.md}px;
        padding: {s.sm}px {s.md}px;
    }}
    QLabel#statusChip {{
        background: {c.surface_raise};
        color: {c.text};
        border: 1px solid {c.border};
        border-radius: {r.pill}px;
        padding: {s.xxs}px {s.sm}px;
        font-size: {ty.caption}px;
        font-weight: {ty.weight_bold};
    }}
    QLabel#statusChip[tone="running"] {{
        color: {c.warning_text};
        background: {c.warning};
        border-color: {c.warning};
    }}
    QLabel#statusChip[tone="done"] {{
        color: {c.accent_text};
        background: {c.accent};
        border-color: {c.accent};
    }}
    QLabel#statusChip[tone="failed"] {{
        color: {c.danger_text};
        background: {c.danger};
        border-color: {c.danger};
    }}
    QLabel#statusChip[tone="cancelled"] {{
        color: {c.text};
        background: {c.surface_raise};
        border-color: {c.border_strong};
    }}
    QLabel#statusChip[tone="idle"] {{
        color: {c.text_muted};
        background: {c.surface};
        border-color: {c.border};
    }}
    QFrame#emptyState, QFrame#toastBar {{
        background: {c.surface};
        border: 1px solid {c.border};
        border-radius: {r.lg}px;
    }}
    QFrame#toastBar {{
        border-color: {c.accent};
    }}
    QWidget#blastField {{
        background: {c.bg};
    }}
    QWidget#tabBar {{
        background: {c.bg_raise};
        border-bottom: 1px solid {c.border};
    }}
    """
