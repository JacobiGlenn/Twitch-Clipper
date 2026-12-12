"""One quiet palette. The accent is only for the button that starts a run."""


def style_sheet() -> str:
    """Qt stylesheet for the desktop window."""
    return """
    QWidget {
        background: #141311;
        color: #f4f0e6;
        font-family: "Avenir Next", "Helvetica Neue", sans-serif;
        font-size: 15px;
    }
    QLabel { background: transparent; }
    QLabel#hero {
        font-size: 34px;
        font-weight: 600;
    }
    QLabel#hint, QLabel#destinationChip, QLabel#spaceLabel {
        color: #a39e93;
        font-size: 15px;
    }
    QLabel#stageTitle { font-size: 28px; font-weight: 600; background: transparent; }
    QLabel#stageChecklist {
        color: #d9d3c7;
        font-size: 14px;
        line-height: 1.4;
    }
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QListWidget, QTableWidget {
        background: #1e1c19;
        color: #f4f0e6;
        border: 1px solid #3a362f;
        border-radius: 12px;
        padding: 10px 12px;
        selection-background-color: #ff5c2a;
        selection-color: #1a0d08;
    }
    QLineEdit#linkInput {
        font-size: 18px;
        padding: 16px 18px;
        min-height: 28px;
    }
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
        border-color: #ff5c2a;
    }
    QPushButton#primary {
        background: #ff5c2a;
        color: #1a0d08;
        border: none;
        border-radius: 12px;
        padding: 14px 18px;
        font-size: 17px;
        font-weight: 600;
    }
    QPushButton#primary:hover { background: #ff7348; }
    QPushButton#primary:disabled { background: #3a362f; color: #8a847a; }
    QPushButton#secondary {
        background: transparent;
        color: #f4f0e6;
        border: 1px solid #3a362f;
        border-radius: 12px;
        padding: 12px 18px;
        font-size: 16px;
    }
    QPushButton#secondary:hover { border-color: #ff5c2a; }
    QPushButton#secondary:disabled { color: #8a847a; border-color: #2a2723; }
    QPushButton#textButton, QPushButton#chooseDestination {
        background: transparent;
        color: #d9d3c7;
        border: none;
        text-align: left;
        padding: 2px 0;
    }
    QSlider::groove:horizontal {
        height: 6px;
        background: #3a362f;
        border-radius: 3px;
    }
    QSlider::handle:horizontal {
        width: 14px;
        margin: -5px 0;
        background: #ff5c2a;
        border-radius: 7px;
    }
    QPushButton#textButton:hover, QPushButton#chooseDestination:hover { color: #ffffff; }
    QPushButton#textButton:checked { color: #ff5c2a; }
    QScrollArea { border: none; background: transparent; }
    QCheckBox { background: transparent; spacing: 8px; }
    QProgressBar {
        background: #1e1c19;
        border: none;
        border-radius: 6px;
        max-height: 8px;
    }
    QProgressBar::chunk { background: #ff5c2a; border-radius: 6px; }
    QLabel#dropZone {
        background: #1e1c19;
        color: #a39e93;
        border: 1px dashed #3a362f;
        border-radius: 12px;
        padding: 18px;
    }
    QLabel#firstRun {
        background: #1e1c19;
        color: #f4f0e6;
        border: 1px solid #3a362f;
        border-radius: 12px;
        padding: 12px 14px;
    }
    QLabel#errorBanner {
        background: #3a1c16;
        color: #ffd2c4;
        border: 1px solid #ff5c2a;
        border-radius: 12px;
        padding: 12px 14px;
    }
    QPushButton#platformChip {
        background: #1e1c19;
        color: #a39e93;
        border: 1px solid #3a362f;
        border-radius: 16px;
        padding: 6px 12px;
        font-size: 13px;
    }
    QPushButton#platformChip:checked {
        color: #1a0d08;
        background: #f4f0e6;
        border-color: #f4f0e6;
    }
    QFrame#clipCard {
        background: #1e1c19;
        border: 1px solid #3a362f;
        border-radius: 12px;
    }
    QLabel#clipThumb {
        background: #141311;
        border-radius: 8px;
        color: #a39e93;
    }
    QLabel#clipTitle { font-weight: 600; background: transparent; }
    QLabel#clipScore { color: #ff5c2a; font-weight: 600; background: transparent; }
    QLabel#clipBadges { color: #a39e93; font-size: 12px; background: transparent; }
    """
