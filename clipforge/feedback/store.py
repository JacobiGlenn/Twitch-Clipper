"""Read and write ratings under the app data directory."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.paths import user_dir
from clipforge.feedback.models import ClipFeedback, FeedbackIndex, FeedbackIndexEntry, ReviewState


def utc_now() -> str:
    """ISO timestamp in UTC."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_time(value: str) -> datetime:
    """Parse an ISO timestamp. Naive values are treated as UTC."""
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=timezone.utc)
    return stamp


def feedback_dir(config: AppConfig) -> Path:
    """Dedicated feedback folder in the app data directory."""
    return user_dir(config.paths.settings_dirname) / config.paths.feedback_dirname


class FeedbackStore:
    """One JSON record per clip, plus an index and a last-review stamp."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.root = feedback_dir(config)

    def record_path(self, clip_key: str) -> Path:
        """Path for one clip's rating file."""
        name = self.config.paths.feedback_record_template.format(clip_key=clip_key)
        return self.root / name

    def index_path(self) -> Path:
        """Path to the feedback index."""
        return self.root / self.config.paths.feedback_index_filename

    def review_path(self) -> Path:
        """Path to the last-review stamp."""
        return self.root / self.config.paths.feedback_review_filename

    def save(self, record: ClipFeedback) -> Path:
        """Write the clip record and refresh the index."""
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.record_path(record.clip_key)
        path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
        self._rewrite_index()
        return path

    def load(self, clip_key: str) -> ClipFeedback | None:
        """Load one clip's rating, or None when it has not been rated."""
        path = self.record_path(clip_key)
        if not path.is_file():
            return None
        return ClipFeedback.model_validate_json(path.read_text(encoding="utf-8"))

    def load_all(self) -> list[ClipFeedback]:
        """Every stored rating."""
        records: list[ClipFeedback] = []
        if not self.root.is_dir():
            return records
        skip = {self.config.paths.feedback_index_filename, self.config.paths.feedback_review_filename}
        for path in sorted(self.root.glob("*.json")):
            if path.name in skip:
                continue
            try:
                records.append(ClipFeedback.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return records

    def load_index(self) -> FeedbackIndex:
        """Read the index, rebuilding it when the file is missing or stale."""
        path = self.index_path()
        if path.is_file():
            try:
                return FeedbackIndex.model_validate_json(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return self._rewrite_index()

    def last_review(self) -> ReviewState:
        """Load the last-review stamp."""
        path = self.review_path()
        if not path.is_file():
            return ReviewState()
        try:
            return ReviewState.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            return ReviewState()

    def mark_reviewed(self, when: str | None = None) -> Path:
        """Store that the user opened the review."""
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.review_path()
        path.write_text(ReviewState(last_review_at=when or utc_now()).model_dump_json(indent=2) + "\n", encoding="utf-8")
        return path

    def due_for_review(self, now: datetime | None = None) -> bool:
        """True when ratings exist and the review interval has passed."""
        records = self.load_all()
        if not records:
            return False
        moment = now or datetime.now(timezone.utc)
        stamp = self.last_review().last_review_at
        if stamp:
            start = parse_time(stamp)
        else:
            start = min(parse_time(record.rated_at) for record in records)
        return moment - start >= timedelta(days=self.config.feedback.review_days)

    def _rewrite_index(self) -> FeedbackIndex:
        self.root.mkdir(parents=True, exist_ok=True)
        entries: list[FeedbackIndexEntry] = []
        for record in self.load_all():
            snap = record.snapshot
            entries.append(
                FeedbackIndexEntry(
                    clip_key=record.clip_key,
                    rating=record.rating,
                    tags=list(record.tags),
                    notes=record.notes,
                    rated_at=record.rated_at,
                    streamer=snap.streamer,
                    game=snap.game,
                    category=snap.category,
                    score=snap.score,
                    platform=snap.platform,
                    hook_title=snap.hook_title,
                    duration_s=snap.duration_s,
                    padding_s=snap.padding_s,
                    record=self.record_path(record.clip_key).name,
                )
            )
        index = FeedbackIndex(updated_at=utc_now(), clips=entries)
        self.index_path().write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return index
