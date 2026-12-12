"""Two-week ratings summary for the desktop window."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QFrame,
)

from clipforge.core.config import AppConfig
from clipforge.core.logging import log_event, logger as app_logger
from clipforge.feedback.report import FeedbackReport, build_report, format_report
from clipforge.feedback.store import FeedbackStore
from clipforge.gui.tokens import load_tokens
from clipforge.gui.widgets import Card, EmptyState, StatusChip, fit_labeled_button, make_button

logger = app_logger()


class FeedbackReviewView(QWidget):
    """Last N days of ratings, tags, and suggested config changes."""

    back = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.store = FeedbackStore(config)
        self._state = "empty"
        tokens = load_tokens()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(tokens.space.lg, tokens.space.lg, tokens.space.lg, tokens.space.lg)
        layout.setSpacing(tokens.space.md)
        header = QHBoxLayout()
        self.back_button = make_button("Back", "textButton")
        self.back_button.setAccessibleName("Back")
        title = QLabel("Feedback review")
        title.setObjectName("stageTitle")
        self.chip = StatusChip("Review")
        header.addWidget(self.back_button)
        header.addStretch(1)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.chip)
        self.reminder = QLabel("")
        self.reminder.setObjectName("firstRun")
        self.reminder.setWordWrap(True)
        self.reminder.hide()
        hint = QLabel(
            f"This summary uses ratings saved in the ClipForge app folder, not the clip destination. "
            f"The window is {config.feedback.report_days} days."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.empty = EmptyState(
            "No ratings in this window yet",
            "Rate a few clips in the editor, then open this review again.",
        )
        self.summary = Card()
        self.summary.setAccessibleName("Rating summary")
        summary_layout = QVBoxLayout(self.summary)
        summary_layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        summary_layout.setSpacing(tokens.space.sm)
        self.summary_title = QLabel("Last window")
        self.summary_title.setObjectName("clipTitle")
        self.summary_body = QLabel("")
        self.summary_body.setObjectName("hint")
        self.summary_body.setWordWrap(True)
        summary_layout.addWidget(self.summary_title)
        summary_layout.addWidget(self.summary_body)
        self.cards_host = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(tokens.space.sm)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.cards_host)
        self.body = QPlainTextEdit()
        self.body.setReadOnly(True)
        self.body.setAccessibleName("Feedback report text")
        self.body.hide()
        self.error = QLabel("")
        self.error.setObjectName("errorBanner")
        self.error.setWordWrap(True)
        self.error.hide()
        self.retry = make_button("Try again", "secondary")
        self.retry.hide()
        self.retry.clicked.connect(self.refresh)
        self.done = make_button("Done", "primary")
        self.done.setAccessibleName("Done")
        layout.addLayout(header)
        layout.addWidget(self.reminder)
        layout.addWidget(hint)
        layout.addWidget(self.empty)
        layout.addWidget(self.summary)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.error)
        layout.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.done, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.body)
        self.back_button.clicked.connect(self.back.emit)
        self.done.clicked.connect(self.back.emit)

    def state(self) -> str:
        """Current empty, filled, or error state of the review."""
        return self._state

    def refresh(self, days: int | None = None) -> str:
        """Rebuild the report, show it, and stamp the review date."""
        due = self.store.due_for_review()
        try:
            report = build_report(self.store, days)
            text = format_report(report)
        except Exception as exc:
            log_event(logger, "feedback_review_failed", error=type(exc).__name__)
            self._show_error("The review could not be built. Try again.")
            return ""
        self.body.setPlainText(text)
        self.store.mark_reviewed()
        self._render(report, due)
        log_event(logger, "feedback_review_opened", clip_count=report.clip_count, days=report.days)
        return text

    def _render(self, report: FeedbackReport, due: bool) -> None:
        self.error.hide()
        self.retry.hide()
        window = report.days
        if due:
            self.reminder.setText(
                f"Time to review your feedback. {window} days have passed since the last review."
            )
            self.reminder.show()
        else:
            self.reminder.hide()
        self._clear_cards()
        if report.clip_count == 0:
            self._state = "empty"
            self.chip.set_tone("idle", "Empty")
            self.empty.show_state(
                "No ratings in this window yet",
                "Rate a few clips in the editor, then open this review again.",
            )
            self.empty.show()
            self.summary.hide()
            self.scroll.hide()
            self.done.setEnabled(True)
            return
        self._state = "filled"
        self.chip.set_tone("done", "Ready")
        self.empty.hide()
        self.summary.show()
        self.scroll.show()
        average = "—" if report.average_rating is None else f"{report.average_rating:.2f} / 5"
        self.summary_title.setText(f"Ratings from the last {window} days")
        self.summary_body.setText(f"Clips rated: {report.clip_count}. Average rating: {average}.")
        self._add_card("By category", _map_lines(report.by_category))
        self._add_card("By streamer", _map_lines(report.by_streamer))
        self._add_card("By game", _map_lines(report.by_game))
        tag_lines = [f"{name}: {count}" for name, count in report.top_tags] or ["none"]
        self._add_card("Most common tags", tag_lines)
        self._add_card("Highest rated", _clip_lines(report.highest))
        self._add_card("Lowest rated", _clip_lines(report.lowest))
        if report.suggestions:
            self._add_card("Suggested config changes", report.suggestions)
        self.done.setEnabled(True)
        fit_labeled_button(self.done)

    def _add_card(self, title: str, lines: list[str]) -> None:
        tokens = load_tokens()
        card = Card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(tokens.space.md, tokens.space.md, tokens.space.md, tokens.space.md)
        layout.setSpacing(tokens.space.xs)
        heading = QLabel(title)
        heading.setObjectName("clipTitle")
        body = QLabel("\n".join(lines))
        body.setObjectName("hint")
        body.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(body)
        self.cards_layout.addWidget(card)

    def _clear_cards(self) -> None:
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _show_error(self, message: str) -> None:
        self._state = "error"
        self.chip.set_tone("failed", "Failed")
        self.empty.hide()
        self.summary.hide()
        self.scroll.hide()
        self.error.setText(message)
        self.error.show()
        self.retry.show()
        fit_labeled_button(self.retry)


def _map_lines(values: dict[str, float]) -> list[str]:
    if not values:
        return ["none"]
    return [f"{name}: {score:.2f}" for name, score in values.items()]


def _clip_lines(rows) -> list[str]:
    if not rows:
        return ["none"]
    lines = []
    for row in rows:
        note = f" — {row.notes}" if row.notes else ""
        lines.append(f"{row.rating}/5  {row.hook_title} ({row.streamer}, {row.category}){note}")
    return lines
