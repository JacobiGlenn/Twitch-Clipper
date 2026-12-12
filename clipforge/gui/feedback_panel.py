"""1–5 star rating, tags, notes, and an explicit submit with a thank-you end."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from clipforge.core.config import AppConfig
from clipforge.core.logging import log_event, logger as app_logger
from clipforge.core.models import ClipMetadata
from clipforge.feedback.models import ClipFeedback
from clipforge.feedback.snapshot import clip_key, snapshot_from_clip
from clipforge.feedback.store import FeedbackStore, utc_now
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import Card, EmptyState, StatusChip, fit_labeled_button, make_button

logger = app_logger()

_STATES = ("empty", "filled", "submitting", "submitted", "error")


class StarRating(QWidget):
    """Keyboard-accessible 1–5 star group. Arrow keys, digits, Home, and End work."""

    changed = Signal(int)

    def __init__(self, minimum: int, maximum: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.minimum = minimum
        self.maximum = maximum
        self._value = 0
        tokens = load_tokens()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Rating, 1 to 5 stars")
        self.setAccessibleDescription("Use arrow keys or number keys to choose a star rating.")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(tokens.space.xxs)
        self.stars: list[QPushButton] = []
        for value in range(minimum, maximum + 1):
            button = QPushButton("☆")
            button.setObjectName("starButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setFixedSize(tokens.hit.min_px, tokens.hit.min_px)
            button.setAccessibleName(f"{value} star{'s' if value != 1 else ''}")
            button.setToolTip(f"{value} star{'s' if value != 1 else ''}")
            button.clicked.connect(lambda _checked=False, rating=value: self.set_value(rating))
            self.stars.append(button)
            layout.addWidget(button)
        layout.addStretch(1)
        self._paint()

    def value(self) -> int:
        """Chosen star, or 0 when none is chosen."""
        return self._value

    def set_value(self, rating: int) -> None:
        """Set the star value and announce it."""
        if rating < 0:
            rating = 0
        if rating > self.maximum:
            rating = self.maximum
        if rating and rating < self.minimum:
            rating = self.minimum
        changed = rating != self._value
        self._value = rating
        self._paint()
        if changed:
            self.changed.emit(self._value)

    def _paint(self) -> None:
        for index, button in enumerate(self.stars, start=self.minimum):
            filled = self._value >= index
            button.setText("★" if filled else "☆")
            button.setChecked(filled)
            if self._value:
                self.setAccessibleDescription(f"{self._value} of {self.maximum} stars.")
            else:
                self.setAccessibleDescription("Use arrow keys or number keys to choose a star rating.")

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            nxt = self.minimum if self._value < self.minimum else min(self.maximum, self._value + 1)
            self.set_value(nxt)
            event.accept()
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            if self._value <= self.minimum:
                self.set_value(self.minimum)
            else:
                self.set_value(self._value - 1)
            event.accept()
            return
        if key == Qt.Key.Key_Home:
            self.set_value(self.minimum)
            event.accept()
            return
        if key == Qt.Key.Key_End:
            self.set_value(self.maximum)
            event.accept()
            return
        digit = key - Qt.Key.Key_0
        if self.minimum <= digit <= self.maximum:
            self.set_value(digit)
            event.accept()
            return
        super().keyPressEvent(event)


class FeedbackPanel(QWidget):
    """Stars, tags, notes, and submit for the open clip."""

    saved = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.store = FeedbackStore(config)
        self._clip_path: Path | None = None
        self._metadata: ClipMetadata | None = None
        self._state = "empty"
        tokens = load_tokens()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, tokens.space.xs, 0, 0)
        outer.setSpacing(tokens.space.sm)
        self.card = Card()
        self.card.setAccessibleName("Clip rating")
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.sm)
        head = QHBoxLayout()
        title = QLabel("How was this clip?")
        title.setObjectName("clipTitle")
        self.chip = StatusChip("Not rated")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.chip)
        self.empty = EmptyState("Open a clip", "Open a clip to rate it. Stars, tags, and a note stay with this clip.")
        self.form = QWidget()
        form = QVBoxLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(tokens.space.sm)
        star_label = QLabel("Stars")
        star_label.setObjectName("hint")
        self.rating = StarRating(config.feedback.min_rating, config.feedback.max_rating)
        self.stars = self.rating.stars
        tag_label = QLabel("Tags")
        tag_label.setObjectName("hint")
        self.tag_buttons: dict[str, QPushButton] = {}
        tag_col = QVBoxLayout()
        tag_col.setSpacing(tokens.space.xs)
        row = QHBoxLayout()
        row.setSpacing(tokens.space.xs)
        for index, tag in enumerate(config.feedback.tags):
            button = QPushButton(tag)
            button.setObjectName("tagButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setAccessibleName(tag)
            button.toggled.connect(self._mark_filled)
            self.tag_buttons[tag] = button
            row.addWidget(button)
            if index % 3 == 2:
                tag_col.addLayout(row)
                row = QHBoxLayout()
                row.setSpacing(tokens.space.xs)
        if row.count():
            row.addStretch(1)
            tag_col.addLayout(row)
        notes_label = QLabel("Note")
        notes_label.setObjectName("hint")
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Optional note")
        self.notes.setAccessibleName("Optional note")
        self.notes.textChanged.connect(self._mark_filled)
        self.submit = make_button("Submit rating", "primary")
        self.submit.setAccessibleName("Submit rating")
        self.submit.setEnabled(False)
        self.thanks = EmptyState(
            "Thanks",
            "Your rating is saved. It stays in the ClipForge folder, not the clip destination.",
        )
        self.thanks.show_state(
            "Thanks",
            "Your rating is saved. It stays in the ClipForge folder, not the clip destination.",
            "Change rating",
        )
        self.thanks.action.clicked.connect(self._edit_again)
        self.error = QLabel("")
        self.error.setObjectName("errorBanner")
        self.error.setWordWrap(True)
        self.error.hide()
        self.retry = make_button("Try again", "secondary")
        self.retry.hide()
        self.retry.clicked.connect(self.submit_rating)
        self.status = QLabel("Pick a star, then submit.")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        form.addWidget(star_label)
        form.addWidget(self.rating)
        form.addWidget(tag_label)
        form.addLayout(tag_col)
        form.addWidget(notes_label)
        form.addWidget(self.notes)
        form.addWidget(self.submit, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addLayout(head)
        layout.addWidget(self.empty)
        layout.addWidget(self.form)
        layout.addWidget(self.thanks)
        layout.addWidget(self.error)
        layout.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.status)
        outer.addWidget(self.card)
        self.rating.changed.connect(self._rating_changed)
        self.submit.clicked.connect(self.submit_rating)
        for button in self.stars:
            button.installEventFilter(self)
        self._show_state("empty")

    def state(self) -> str:
        """Current empty, filled, submitting, submitted, or error state."""
        return self._state

    def load_clip(self, metadata: ClipMetadata, clip_path) -> None:
        """Show any saved rating for this clip."""
        self._metadata = metadata
        self._clip_path = Path(clip_path)
        self.error.hide()
        self.retry.hide()
        record = self.store.load(clip_key(metadata, self._clip_path))
        self._apply(record)
        if record is None:
            self._show_state("filled")
        else:
            self._show_state("submitted")

    def current_rating(self) -> int:
        """Star value, or 0 when none is chosen."""
        return self.rating.value()

    def submit_rating(self) -> None:
        """Save the current stars, tags, and note. Ends on thanks or an error."""
        if self._metadata is None or self._clip_path is None:
            self._fail("Open a clip before you submit a rating.")
            return
        if self.rating.value() < self.config.feedback.min_rating:
            self._fail("Pick a star from 1 to 5, then submit.")
            return
        self._show_state("submitting")
        try:
            tags = [tag for tag, button in self.tag_buttons.items() if button.isChecked()]
            record = ClipFeedback(
                clip_key=clip_key(self._metadata, self._clip_path),
                rating=self.rating.value(),
                tags=tags,
                notes=self.notes.text().strip(),
                rated_at=utc_now(),
                snapshot=snapshot_from_clip(self._metadata, self._clip_path, self.config),
            )
            self.store.save(record)
        except Exception as exc:
            log_event(logger, "feedback_save_failed", error=type(exc).__name__)
            self._fail("The rating could not be saved. Check the ClipForge folder and try again.")
            return
        log_event(logger, "feedback_saved", rating=record.rating, tag_count=len(record.tags))
        self._show_state("submitted")
        self.saved.emit()

    def eventFilter(self, watched, event):  # noqa: N802
        """Forward star-button keys to the rating group."""
        if watched in self.stars and event.type() == event.Type.KeyPress:
            self.rating.keyPressEvent(event)
            if event.isAccepted():
                return True
        return super().eventFilter(watched, event)

    def _apply(self, record: ClipFeedback | None) -> None:
        self.notes.blockSignals(True)
        for button in self.tag_buttons.values():
            button.blockSignals(True)
        if record is None:
            self.rating.set_value(0)
            self.notes.clear()
            for button in self.tag_buttons.values():
                button.setChecked(False)
            self.status.setText("Pick a star, then submit.")
        else:
            self.rating.set_value(record.rating)
            self.notes.setText(record.notes)
            chosen = set(record.tags)
            for tag, button in self.tag_buttons.items():
                button.setChecked(tag in chosen)
            self.status.setText("This clip already has a rating.")
        for button in self.tag_buttons.values():
            button.blockSignals(False)
        self.notes.blockSignals(False)

    def _rating_changed(self, _value: int) -> None:
        if self._state in {"submitted", "submitting"}:
            return
        self._mark_filled()

    def _mark_filled(self) -> None:
        if self._metadata is None or self._state in {"submitting", "submitted", "error"}:
            if self._state == "error" and self.rating.value() >= self.config.feedback.min_rating:
                self.submit.setEnabled(True)
            return
        if self._state == "empty" and self._metadata is not None:
            self._show_state("filled")
            return
        ready = self.rating.value() >= self.config.feedback.min_rating
        self.submit.setEnabled(ready)
        if ready:
            self.status.setText("Ready to submit.")
        else:
            self.status.setText("Pick a star, then submit.")

    def _edit_again(self) -> None:
        self._show_state("filled")
        self.status.setText("Change the stars, tags, or note, then submit again.")
        self.rating.setFocus()

    def _fail(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()
        self.retry.show()
        fit_labeled_button(self.retry)
        self._show_state("error")
        self.status.setText(message)

    def _show_state(self, state: str) -> None:
        if state not in _STATES:
            state = "empty"
        self._state = state
        has_clip = self._metadata is not None
        self.empty.setVisible(not has_clip and state == "empty")
        self.form.setVisible(has_clip and state in {"filled", "submitting", "error"})
        self.thanks.setVisible(state == "submitted")
        if state != "error":
            self.error.hide()
            self.retry.hide()
        if state == "empty" and not has_clip:
            self.chip.set_tone("idle", "No clip")
            self.submit.setEnabled(False)
            self.status.setText("Open a clip to rate it.")
            return
        if state == "empty" or state == "filled":
            self.chip.set_tone("idle", "Not rated" if self.rating.value() == 0 else "Ready")
            self.submit.setEnabled(self.rating.value() >= self.config.feedback.min_rating)
            self.submit.setText("Submit rating")
            fit_labeled_button(self.submit)
            return
        if state == "submitting":
            self.chip.set_tone("running", "Saving")
            self.submit.setEnabled(False)
            self.submit.setText("Saving…")
            fit_labeled_button(self.submit)
            self.status.setText("Saving your rating…")
            return
        if state == "submitted":
            self.chip.set_tone("done", "Saved")
            self.submit.setEnabled(False)
            self.status.setText("Rating saved. Thanks.")
            self.thanks.show_state(
                "Thanks",
                "Your rating is saved. It stays in the ClipForge folder, not the clip destination.",
                "Change rating",
            )
            return
        self.chip.set_tone("failed", "Not saved")
        self.submit.setEnabled(self.rating.value() >= self.config.feedback.min_rating)
        self.submit.setText("Submit rating")
        fit_labeled_button(self.submit)
