"""Pydantic records for one rated clip and the feedback index."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ClipSnapshot(BaseModel):
    """How a clip was made, captured when the rating is saved."""

    clip_id: int
    platform: str
    vod_id: str | None = None
    streamer: str = ""
    game: str = ""
    score: float = 0
    signal_breakdown: dict[str, float] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)
    hook_title: str = ""
    category: str = ""
    start_s: float = 0
    end_s: float = 0
    pad_lead_s: float = 0
    pad_tail_s: float = 0
    padding_s: float = 0
    duration_s: float = 0
    config_hash: str = ""
    config_version: int = 0
    clipforge_version: str = ""
    git_version: str = ""
    source_url: str | None = None
    clip_path: str = ""


class ClipFeedback(BaseModel):
    """One rating for one rendered clip."""

    clip_key: str
    rating: int = Field(ge=1, le=5)
    tags: list[str] = Field(default_factory=list)
    notes: str = ""
    rated_at: str
    snapshot: ClipSnapshot


class FeedbackIndexEntry(BaseModel):
    """A compact row so the report can scan ratings without opening every file."""

    clip_key: str
    rating: int
    tags: list[str] = Field(default_factory=list)
    notes: str = ""
    rated_at: str
    streamer: str = ""
    game: str = ""
    category: str = ""
    score: float = 0
    platform: str = ""
    hook_title: str = ""
    duration_s: float = 0
    padding_s: float = 0
    record: str = ""


class FeedbackIndex(BaseModel):
    """index.json in the feedback folder."""

    updated_at: str = ""
    clips: list[FeedbackIndexEntry] = Field(default_factory=list)


class ReviewState(BaseModel):
    """Last time the user opened the two-week review."""

    last_review_at: str | None = None
