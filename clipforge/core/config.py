"""Load YAML config into typed models. Numbers live in the files, not in callers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from clipforge.core.errors import ConfigError
from clipforge.core.paths import config_dir


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PathsConfig(_Strict):
    settings_dirname: str
    feedback_dirname: str = "feedback"
    feedback_record_template: str = "{clip_key}.json"
    feedback_index_filename: str = "index.json"
    feedback_review_filename: str = "review.json"
    cache_keep_s: float = 3600


class FeedbackConfig(_Strict):
    """Rating controls and the two-week review window. Numbers live in YAML."""

    review_days: int = 14
    report_days: int = 14
    min_rating: int = 1
    max_rating: int = 5
    notes_save_ms: int = 400
    tags: list[str] = [
        "great moment",
        "bad cut",
        "bad captions",
        "boring",
        "missing context",
    ]


class DiskConfig(_Strict):
    safety_margin_fraction: float
    min_free_bytes: int
    output_size_warn_bytes: int
    output_bits_per_sec: int
    assumed_clip_s: float
    assumed_clips_if_unknown: int


class ToolConfig(_Strict):
    ffmpeg: str | None
    ffprobe: str | None
    twitch_downloader: str | None
    ytdlp_format_full: str
    ytdlp_format_skim_video: str
    ytdlp_format_skim_audio: str
    section_pad_s: float
    section_merge_gap_s: float
    section_render_pad_s: float = 2
    bitrate_fallback_bps: int


class TwitchConfig(_Strict):
    helix_videos_url: str
    helix_users_url: str
    helix_token_url: str
    gql_url: str
    gql_client_id: str
    gql_comments_hash: str
    deep_link_template: str


class ProbeConfig(_Strict):
    vfr_ratio_tolerance: float


class SignalWeights(_Strict):
    audio_loudness: float
    audio_onset: float
    audio_shout: float
    audio_music: float
    chat_rate: float
    chat_burst: float
    chat_emote: float
    chat_caps: float
    transcript_excitement: float
    transcript_rate: float
    visual_motion: float
    visual_cut: float
    audio_burst: float = 0


class SignalsConfig(_Strict):
    mad_scale: float
    mad_epsilon: float
    baseline_window_s: float
    audio_window_s: float
    shout_low_hz: float
    shout_high_hz: float
    analysis_sample_rate: int
    silence_rms_db: float
    speech_energy_db: float
    visual_sample_hz: float
    visual_proxy_width: int
    static_motion_max: float
    scene_cut_threshold: float
    music_flatness_max: float
    music_min_rms_db: float
    music_modulation_max: float
    weights: SignalWeights
    combo_bonus: float
    combo_window_s: float
    family_z_threshold: float
    peak_min_distance_s: float
    peak_min_z: float


class ChatConfig(_Strict):
    lag_min_s: float
    lag_max_s: float
    lag_default_s: float
    lag_step_s: float
    burst_window_s: float
    sustained_window_s: float


class SelectionConfig(_Strict):
    lead_s: float
    lead_min_s: float
    lead_max_s: float
    payoff_tail_s: float
    payoff_min_s: float
    payoff_max_s: float
    hook_window_s: float
    min_score: float
    review_floor: float
    max_clips: int | None
    overlap_iou: float
    diversity_gap_s: float
    diversity_penalty: float
    max_music_fraction: float
    dead_air_max_fraction: float
    static_max_fraction: float
    min_speech_fraction: float
    sentence_gap_s: float
    sensitivity: float
    clip_min_s: float
    clip_max_s: float
    needs_context_s: float
    loading_audio_z_max: float
    loading_speech_max: float
    transcript_pad_s: float = 12
    max_transcript_spans: int = 16
    favor_fights: bool = False
    score_jitter: float = 0.8


class ScoringWeights(_Strict):
    hook: float
    payoff: float
    emotion: float
    standalone: float
    rewatch: float
    technical: float
    action: float = 0.0


class ScoringConfig(_Strict):
    weights: ScoringWeights
    commentary_only_scale: float = 1.0
    kill_rank_weight: float = 0.0
    hud_rank_weight: float = 1.0
    action_burst_floor: float = 0.25


class CategoriesConfig(_Strict):
    fallback: str
    priority: list[str]
    hashtags: dict[str, str]


class EditConfig(_Strict):
    silence_trim_threshold_s: float
    silence_keep_s: float
    comedy_protect_s: float
    filler_cut_enabled: bool
    filler_min_confidence: float
    filler_words: list[str]
    audio_crossfade_s: float


class ReframeConfig(_Strict):
    default_layout: str
    facecam_sample_frames: int
    facecam_min_area_fraction: float
    facecam_max_area_fraction: float
    stack_face_height_fraction: float
    blur_sigma_px: float
    pan_smooth_s: float
    upscale_warn: float
    low_source_height: int


class CaptionsConfig(_Strict):
    max_lines: int
    min_words_per_chunk: int
    max_words_per_chunk: int
    max_chars_per_line: int
    y_fraction: float
    x_fraction: float
    scale: float
    hold_gap_s: float
    lead_s: float = 0.0
    lag_s: float = 0.0


class HookConfig(_Strict):
    words: int
    fallback: str
    pop_in_s: float
    y_fraction: float
    x_fraction: float
    scale: float
    stopwords: list[str]


class EditorConfig(_Strict):
    """Clip editor ranges and preview size. The GUI reads these, not literals."""

    zoom_min: float
    zoom_max: float
    zoom_default: float
    pan_default: float
    caption_scale_min: float
    caption_scale_max: float
    preview_width: int
    preview_height: int
    timeline_height: int
    handle_hit_px: int
    min_trim_s: float
    word_cut_pad_s: float
    window_width: int
    window_height: int
    window_min_width: int
    window_min_height: int
    scale_handle_px: int
    word_min_px: int
    playhead_width_px: int
    nudge_fraction: float
    scale_step: float
    trim_step_s: float
    scrub_burst_ms: int
    load_timeout_ms: int
    blur_downscale: int


class OverviewConfig(_Strict):
    """Video overview screen. Sizes, trash time, and labels live in YAML."""

    trash_dirname: str
    trash_keep_s: float
    day_s: float
    hour_s: float
    card_width: int
    thumb_width: int
    thumb_height: int
    grid_gap: int
    score_decimals: int
    preview_caption_words: int
    stack_below_px: int
    platform_labels: dict[str, str]


class SensitiveConfig(_Strict):
    mask_token: str
    bleep_hz: float
    bleep_gain: float
    cut_pad_s: float
    cut_if_shorter_than_s: float
    slur_action: str
    profanity_action: str
    other_action: str


class OutroConfig(_Strict):
    enabled: bool
    duration_s: float
    min_s: float
    max_s: float
    fade_in_s: float
    crossfade_s: float
    audio_fade_s: float
    headline: str
    subline_template: str
    username_gap_px: int
    credit_template: str
    headline_px: int
    username_px: int
    subline_px: int
    fallback_color_top: str
    fallback_color_bottom: str


class EncodeConfig(_Strict):
    width: int
    height: int
    fps: int
    max_fps: int
    crf: int
    preset: str
    maxrate: str
    bufsize: str
    gop_s: float
    pix_fmt: str
    profile: str
    audio_bitrate: str
    audio_rate: int
    audio_channels: int
    loudness_lufs: float
    true_peak_dbtp: float
    loudness_lra: float
    loudness_tolerance_lu: float
    av_drift_max_s: float
    video_encoder: str
    hw_test_s: float
    black_luma_max: float
    caption_pixel_std_min: float
    caption_bright_luma: float
    caption_bright_min_pixels: int
    caption_sample_fractions: list[float]
    duration_frame_tolerance: float
    measure_loudness: bool = True
    concat_copy: bool = False


class JobsConfig(_Strict):
    parallel_renders: int


class ProgressStageWeights(_Strict):
    ingest: float
    signals: float
    select: float
    edit: float
    render: float
    output: float


class ProgressStagePriors(_Strict):
    """Typical wall time for each stage, used until that stage has its own measurement."""

    ingest: float
    signals: float
    select: float
    edit: float
    render: float
    output: float


class ProgressUiStep(_Strict):
    key: str
    label: str
    stages: list[str]


class ProgressEtaConfig(_Strict):
    ema_alpha: float
    min_elapsed_s: float
    min_progress: float
    min_samples: int
    stall_rise: float
    range_slack: float
    watch_interval_s: float
    finishing_below_s: float = 50
    finish_progress: float = 0.92
    stage_min_fraction: float = 0.08
    stage_blend: float = 0.55


class ProgressIngestParts(_Strict):
    meta: float
    download: float
    probe: float
    chat: float


class ProgressConfig(_Strict):
    """Stage weights and ETA smoothing. Numbers live in YAML."""

    stage_weights: ProgressStageWeights
    stage_prior_s: ProgressStagePriors
    ui_steps: list[ProgressUiStep]
    eta: ProgressEtaConfig
    ingest_parts: ProgressIngestParts


class LLMSettings(_Strict):
    provider: str
    anthropic_model: str
    anthropic_url: str
    openai_model: str
    openai_url: str
    ollama_model: str
    ollama_url: str
    max_retries: int
    context_pad_s: float


class WhisperConfig(_Strict):
    model: str
    device: str
    compute_type_gpu: str
    compute_type_cpu: str
    vad_filter: bool
    language: str
    beam_size: int = 5


class HudRegion(_Strict):
    """A rectangle as fractions of the frame. 0,0 is the top left."""

    x: float
    y: float
    w: float
    h: float


class HudConfig(_Strict):
    """Where the kill feed and minimap sit, and how many marks count as a fight."""

    kill_feed: HudRegion
    minimap: HudRegion
    sample_s: float = 0.5
    kill_rows_min: int = 2
    skull_min: int = 1
    skull_bonus: float = 2
    kill_event_bonus: float = 4
    multi_kill_bonus: float = 6
    ace_bonus: float = 10
    clutch_bonus: float = 4
    red_dots_min: int = 2
    red_area_min: float = 0.0015
    red_area_max: float = 0.05
    name_bonus: float = 6
    watch_name: str = ""


class GameProfile(_Strict):
    """Overrides for one kind of VOD. Missing numbers keep the general config."""

    label: str = ""
    clip_min_s: float | None = None
    clip_max_s: float | None = None
    lead_s: float | None = None
    lead_min_s: float | None = None
    lead_max_s: float | None = None
    payoff_tail_s: float | None = None
    payoff_min_s: float | None = None
    payoff_max_s: float | None = None
    min_speech_fraction: float | None = None
    transcript_pad_s: float | None = None
    max_transcript_spans: int | None = None
    platform_min_s: float | None = None
    platform_max_s: float | None = None
    hook_fallback: str | None = None
    favor_fights: bool = False
    weights: dict[str, float] = Field(default_factory=dict)
    scoring_weights: dict[str, float] = Field(default_factory=dict)
    hud: HudConfig | None = None
    caption_y_fraction: float | None = None


class ScoutConfig(_Strict):
    """How a one-clip run listens before it downloads a picture."""

    probes: int = 20
    window_s: float = 14
    edge_s: float = 40
    parallel: int = 10
    video_tries: int = 2
    clip_s: float = 20
    lead_s: float = 4
    beam_size: int = 1
    whisper_model: str = "base"
    hud_sample_s: float = 1.5
    measure_loudness: bool = False
    concat_copy: bool = True
    windows: int = 4
    pick_spread: float = 0.25
    block_s: float = 60
    block_max_s: float = 180
    spares: int = 4
    picture_s: float = 2
    kill_window_s: float = 180
    hud_weight: float = 3
    kill_weight: float = 8


class GuiConfig(_Strict):
    """Home-screen defaults. The desktop window reads these instead of hardcoded numbers."""

    default_game: str = "valorant"
    default_max_clips: int = 8
    video_suffixes: list[str] = Field(default_factory=lambda: [".mp4", ".mov", ".mkv", ".webm", ".m4v"])
    default_platforms: list[str] = Field(default_factory=lambda: ["tiktok", "instagram_reels", "facebook_reels"])
    window_width: int = 1080
    window_height: int = 820
    window_min_width: int = 760
    window_min_height: int = 620
    input_column_max_width: int = 720
    card_width: int = 176
    thumb_width: int = 160
    thumb_height: int = 220
    score_decimals: int = 1
    local_streamer_fallback: str = "local"
    export_folder_name: str = "export"
    clock_interval_ms: int = 1000
    eta_min_fraction: float = 0.05
    platform_labels: dict[str, str] = Field(
        default_factory=lambda: {
            "tiktok": "TikTok",
            "instagram_reels": "Instagram",
            "facebook_reels": "Facebook",
        }
    )
    game_labels: dict[str, str] = Field(
        default_factory=lambda: {
            "valorant": "Valorant",
            "general": "Anything",
        }
    )


class OutputConfig(_Strict):
    """Final clip names. The destination folder keeps only these videos."""

    filename: str = "{streamer}_stream{vod_id}_{n}.mp4"
    platform_names: dict[str, str] = Field(
        default_factory=lambda: {
            "tiktok": "TikTok",
            "instagram_reels": "Instagram",
            "facebook_reels": "Facebook",
            "shared": "Clip",
        }
    )
    shared: PlatformPreset | None = None


class LexiconConfig(_Strict):
    laughter_emotes: list[str]
    hype_emotes: list[str]
    clip_phrases: list[str]
    laughter_tokens: list[str]
    exclamation_tokens: list[str]
    rage_tokens: list[str]
    clutch_tokens: list[str]
    wholesome_tokens: list[str]
    story_tokens: list[str]
    drama_tokens: list[str]
    educational_tokens: list[str]
    chat_tokens: list[str]
    shock_tokens: list[str]
    fail_tokens: list[str]


class PlatformPreset(_Strict):
    """One social platform. Loaded from config/presets."""

    key: str
    suffix: str
    min_length_s: float
    max_length_s: float
    hard_max_s: float
    fit_threshold: float
    safe_top: int
    safe_bottom: int
    safe_left: int
    safe_right: int
    caption_style: str
    max_words_per_chunk: int
    max_lines: int
    hook_duration_s: float
    hashtag_min: int
    hashtag_max: int
    hashtags: list[str]
    post_caption_style: str
    loudness_lufs: float
    true_peak_dbtp: float


class CaptionStyle(_Strict):
    """One ASS style."""

    font: str
    font_file: str
    size: int
    primary: str
    highlight: str
    outline: str
    back: str
    outline_px: int
    shadow: int
    bold: bool
    box: bool
    box_alpha: str


class TermTier(_Strict):
    """One sensitive-term tier. Terms are data, not code."""

    action: str
    severity: int
    terms: list[str]


class SensitiveTerms(_Strict):
    """User-editable term lists and leetspeak map."""

    tiers: dict[str, TermTier]
    leetspeak: dict[str, str]


class AppConfig(_Strict):
    """Full resolved configuration."""

    version: int
    sample_rate_hz: float
    paths: PathsConfig
    feedback: FeedbackConfig = Field(default_factory=FeedbackConfig)
    disk: DiskConfig
    tools: ToolConfig
    twitch: TwitchConfig
    probe: ProbeConfig
    signals: SignalsConfig
    chat: ChatConfig
    selection: SelectionConfig
    scoring: ScoringConfig
    categories: CategoriesConfig
    edit: EditConfig
    reframe: ReframeConfig
    captions: CaptionsConfig
    hook: HookConfig
    editor: EditorConfig
    overview: OverviewConfig
    sensitive: SensitiveConfig
    outro: OutroConfig
    encode: EncodeConfig
    jobs: JobsConfig
    progress: ProgressConfig
    llm: LLMSettings
    whisper: WhisperConfig
    lexicon: LexiconConfig
    games: dict[str, GameProfile] = Field(default_factory=dict)
    scout: ScoutConfig = Field(default_factory=ScoutConfig)
    gui: GuiConfig = Field(default_factory=GuiConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    platforms: dict[str, PlatformPreset]
    caption_styles: dict[str, CaptionStyle]
    sensitive_terms: SensitiveTerms = Field(default_factory=lambda: SensitiveTerms(tiers={}, leetspeak={}))


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge overlay onto a copy of base."""
    merged = dict(base)
    for key, value in overlay.items():
        current = merged.get(key)
        if isinstance(value, dict) and isinstance(current, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"Missing config file: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(f"Config file must be a mapping: {path}")
    return data


def load_config(path: Path | None = None, overrides: dict[str, Any] | None = None) -> AppConfig:
    """Load default.yaml, presets, caption styles, and sensitive terms."""
    directory = path.parent if path else config_dir()
    default_path = path or (directory / "default.yaml")
    data = _read_yaml(default_path)
    platforms: dict[str, Any] = {}
    preset_dir = directory / "presets"
    if preset_dir.is_dir():
        for preset in sorted(preset_dir.glob("*.yaml")):
            payload = _read_yaml(preset)
            key = str(payload.get("key") or preset.stem)
            platforms[key] = payload
    data["platforms"] = platforms
    styles = _read_yaml(directory / "caption_styles.yaml")
    data["caption_styles"] = styles.get("styles", {})
    terms = _read_yaml(directory / "sensitive_terms.yaml")
    data["sensitive_terms"] = terms
    if overrides:
        data = deep_merge(data, overrides)
    try:
        return AppConfig.model_validate(data)
    except Exception as exc:
        raise ConfigError(f"Invalid configuration: {exc}") from exc


def config_hash(config: AppConfig) -> str:
    """Hash the config so cache keys change when thresholds change."""
    from clipforge.core.util import sha1_text

    return sha1_text(config.model_dump_json())
