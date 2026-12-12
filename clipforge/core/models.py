"""Pydantic models for every JSON artifact the pipeline writes or reads."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Category = Literal[
    "funny",
    "clutch_skill",
    "fail_rage",
    "shock_surprise",
    "story_hot_take",
    "wholesome",
    "educational_critique",
    "chat_interaction",
    "drama_controversial",
]
FlagKind = Literal["slur", "profanity", "sexual", "self_harm", "pii", "promo", "music"]
FlagAction = Literal["mask_caption", "bleep_audio", "cut", "drop_clip", "review"]
LayoutName = Literal["stack", "blur_fill", "smart_pan", "face_focus"]
RunMode = Literal["smart_skim", "full_download", "local_analysis"]
LLMProvider = Literal["off", "anthropic", "openai", "ollama"]


class TimeSeries(BaseModel):
    """One named 10 Hz series."""

    name: str
    sample_rate_hz: float
    t0: float = 0
    values: list[float]


class SignalBundle(BaseModel):
    """All series for one source, plus the chat lag that was applied."""

    duration_s: float
    sample_rate_hz: float
    series: dict[str, TimeSeries]
    chat_lag_s: float | None = None
    notes: list[str] = Field(default_factory=list)


class ChatMessage(BaseModel):
    """One normalized chat line."""

    t: float
    user: str
    text: str
    emotes: list[str] = Field(default_factory=list)
    badges: list[str] = Field(default_factory=list)


class ChatLog(BaseModel):
    """Normalized chat. t is seconds from the start of the VOD after offset."""

    messages: list[ChatMessage] = Field(default_factory=list)
    offset_s: float = 0
    source: str = "none"


class WordToken(BaseModel):
    """One transcript word. Times are source seconds unless remapped."""

    text: str
    start: float
    end: float
    confidence: float = 1.0
    index: int = 0


class Transcript(BaseModel):
    """Word-timestamped transcript."""

    words: list[WordToken] = Field(default_factory=list)
    language: str = "en"
    source: str = "fixture"


class VideoStreamInfo(BaseModel):
    """Video stream facts used to decide normalization filters."""

    width: int
    height: int
    fps: float
    avg_fps: float
    vfr: bool = False
    rotation: int = 0
    hdr: bool = False
    interlaced: bool = False
    pix_fmt: str = ""
    duration_s: float = 0


class AudioStreamInfo(BaseModel):
    """One audio stream."""

    index: int
    codec: str
    channels: int
    sample_rate: int
    language: str | None = None


class MediaProbe(BaseModel):
    """ffprobe summary."""

    path: str
    duration_s: float
    bit_rate: int = 0
    format_name: str = ""
    video: VideoStreamInfo | None = None
    audio_streams: list[AudioStreamInfo] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class VodMetadata(BaseModel):
    """Streamer and VOD facts. Works when Helix keys are absent."""

    vod_id: str | None = None
    clip_slug: str | None = None
    url: str | None = None
    title: str = ""
    game: str = ""
    duration_s: float = 0
    created_at: str | None = None
    login: str = ""
    display_name: str = ""
    avatar_url: str | None = None
    viewable: str = "public"
    source: str = "unknown"
    start_hint_s: float = 0


class DownloadResult(BaseModel):
    """What a downloader wrote."""

    path: str
    bytes_written: int
    backend: str
    source_start_s: float = 0
    source_end_s: float = 0


class FaceRect(BaseModel):
    """Facecam rectangle in source pixels."""

    x: int
    y: int
    w: int
    h: int


class StreamerProfile(BaseModel):
    """Remembered layout choices for one channel."""

    login: str
    facecam: FaceRect | None = None
    logo_path: str | None = None
    avatar_path: str | None = None
    colors: list[str] = Field(default_factory=list)
    caption_style: str | None = None
    layout: LayoutName | None = None


class JobOptions(BaseModel):
    """Per-run overrides. Empty platforms means every configured platform."""

    mode: RunMode = "smart_skim"
    platforms: list[str] = Field(default_factory=list)
    min_length_s: float | None = None
    max_length_s: float | None = None
    max_clips: int | None = None
    sensitivity: float | None = None
    caption_style: str | None = None
    captions_enabled: bool = True
    outro_enabled: bool | None = None
    outro_duration_s: float | None = None
    llm_provider: LLMProvider = "off"
    filler_cut: bool | None = None
    audio_track: int = 1
    layout: LayoutName | None = None
    render_review: bool = False
    mute_music: bool = False
    cookies_file: str | None = None
    chat_path: str | None = None
    chat_offset_s: float = 0
    avatar_path: str | None = None
    logo_path: str | None = None
    transcript_path: str | None = None
    streamer_login: str | None = None
    focus_windows: list[list[float]] = Field(default_factory=list)
    game: str = "general"
    test_one: bool = False
    background_music: bool = False
    music_level: float | None = None
    source_audio_level: float | None = None
    music_folder: str | None = None


class JobRequest(BaseModel):
    """One pipeline request from the CLI or the GUI."""

    destination: str
    url: str | None = None
    files: list[str] = Field(default_factory=list)
    options: JobOptions = Field(default_factory=JobOptions)


class Virality(BaseModel):
    """Score plus the plain-language notes that ship with it."""

    score: float = Field(ge=1, le=10)
    reasons: list[str] = Field(min_length=2, max_length=4)
    biggest_retention_risk: str
    confidence: str = "heuristic"


class PlatformFitScore(BaseModel):
    """Fit for one platform."""

    score: float = Field(ge=0, le=10)
    note: str


class SensitiveFlag(BaseModel):
    """A flagged span. The raw word is never stored."""

    word_index: int | None = None
    start: float
    end: float
    kind: FlagKind
    severity: int
    action: FlagAction
    action_taken: str = ""


class MomentJudgement(BaseModel):
    """LLM or heuristic decision for one window."""

    keep: bool
    start: float
    end: float
    punchline_ts: float
    self_contained: bool = True
    needs_context: bool = False
    primary_category: Category = "shock_surprise"
    secondary_categories: list[Category] = Field(default_factory=list)
    virality: Virality | None = None
    platform_fit: dict[str, PlatformFitScore] = Field(default_factory=dict)
    hook_title: str = "Watch This Moment"
    post_captions: dict[str, str] = Field(default_factory=dict)
    hashtags: dict[str, list[str]] = Field(default_factory=dict)
    flags: list[SensitiveFlag] = Field(default_factory=list)
    reject_reason: str | None = None
    llm_used: bool = False

    @field_validator("hook_title")
    @classmethod
    def _three_words(cls, value: str) -> str:
        words = value.split()
        if len(words) != 3:
            raise ValueError("hook_title must be exactly three words")
        return " ".join(words)


class EDLSegment(BaseModel):
    """One keep-span in source time."""

    src_start: float
    src_end: float
    transition: str = "cut"


class EDL(BaseModel):
    """Ordered source spans for one clip."""

    segments: list[EDLSegment]
    punchline_ts: float
    source_start: float
    source_end: float

    @property
    def duration_s(self) -> float:
        """Sum of segment lengths."""
        return sum(max(0.0, seg.src_end - seg.src_start) for seg in self.segments)


class TextPlacement(BaseModel):
    """Caption or hook position on the 1080×1920 canvas.

    y_fraction and x_fraction are the anchor as a share of canvas height and width.
    scale multiplies the style font size.
    """

    y_fraction: float = Field(ge=0.0, le=1.0)
    scale: float = Field(default=1.0, gt=0.0)
    x_fraction: float = Field(default=0.5, ge=0.0, le=1.0)


class ClipEdit(BaseModel):
    """Per-clip editor overrides. The renderer reads this from clip JSON."""

    caption: TextPlacement | None = None
    hook: TextPlacement | None = None
    hook_title: str | None = None
    zoom: float = 1.0
    pan_fraction: float = Field(default=0.5, ge=0.0, le=1.0)
    layout: LayoutName | None = None
    trim_start_s: float | None = None
    trim_end_s: float | None = None
    cut_word_indices: list[int] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)
    captions_enabled: bool | None = None
    background_music: bool = False
    music_level: float | None = None
    source_audio_level: float | None = None

    @field_validator("hook_title")
    @classmethod
    def _hook_words(cls, value: str | None) -> str | None:
        if value is None:
            return None
        words = value.split()
        if len(words) != 3:
            raise ValueError("hook_title must be exactly three words")
        return " ".join(words)


class LayoutPlan(BaseModel):
    """How one clip is reframed."""

    layout: LayoutName
    facecam: FaceRect | None = None
    pan_x: int = 0
    pan_fraction: float = 0.5
    zoom: float = 1.0
    upscale: float = 1
    low_source_quality: bool = False
    warnings: list[str] = Field(default_factory=list)


class Candidate(BaseModel):
    """A selected moment before or after rendering."""

    clip_id: int
    start: float
    end: float
    punchline_ts: float
    score: float
    judgement: MomentJudgement
    review_only: bool = False
    music_fraction: float = 0
    music_risk: bool = False
    speech_fraction: float = 0
    silence_fraction: float = 0
    static_fraction: float = 0
    reject_reason: str | None = None
    action_score: float = 0
    hud_score: float = 0
    kill_count: int = 0


class ClipMetadata(BaseModel):
    """Per-clip JSON written next to the mp4."""

    clip_id: int
    platform: str
    source_url: str | None = None
    vod_id: str | None = None
    streamer: str
    source_start: str
    source_end: str
    source_start_s: float
    source_end_s: float
    deep_link: str | None = None
    clip_length_s: float
    outro_length_s: float
    virality_score: float
    reasons: list[str]
    biggest_retention_risk: str
    primary_category: str
    categories: list[str]
    platform_fit: dict[str, float]
    hook_title: str
    layout: str
    flags: list[SensitiveFlag] = Field(default_factory=list)
    needs_review: bool = False
    music_risk: bool = False
    low_source_quality: bool = False
    llm_used: bool = False
    confidence: str = "heuristic"
    words: list[WordToken] = Field(default_factory=list)
    captions_enabled: bool = True
    files: dict[str, str] = Field(default_factory=dict)
    edit: ClipEdit | None = None
    music_track: str | None = None
    music_attribution: str | None = None


class StageRecord(BaseModel):
    """One cached stage."""

    stage: str
    status: str
    detail: dict[str, str] = Field(default_factory=dict)


class RunSummary(BaseModel):
    """run_summary.json"""

    job_id: str
    source: str
    mode: str
    streamer: str
    vod_id: str | None = None
    duration_s: float = 0
    signals: list[str] = Field(default_factory=list)
    chat_available: bool = False
    llm_provider: str = "off"
    bytes_downloaded: int = 0
    bytes_saved: int = 0
    stage_seconds: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    clips_rendered: int = 0
    clips_review: int = 0
