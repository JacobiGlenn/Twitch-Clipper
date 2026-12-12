"""Build a rating snapshot from clip JSON and nearby run files."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from clipforge import __version__
from clipforge.core.config import AppConfig, config_hash
from clipforge.core.models import Candidate, ClipMetadata, RunSummary
from clipforge.core.paths import repo_root
from clipforge.core.settings import load_settings
from clipforge.core.util import sha1_text
from clipforge.feedback.models import ClipSnapshot


def clip_key(metadata: ClipMetadata, clip_path: Path) -> str:
    """Stable id for one platform file of one clip."""
    vod = metadata.vod_id or metadata.streamer or "local"
    raw = f"{vod}|{metadata.clip_id}|{metadata.platform}|{clip_path.resolve()}"
    return sha1_text(raw)[:20]


def git_version() -> str:
    """Short git SHA of this checkout, or the package version when git is absent."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root(),
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return __version__
    sha = result.stdout.strip()
    return sha or __version__


def snapshot_from_clip(metadata: ClipMetadata, clip_path: Path, config: AppConfig) -> ClipSnapshot:
    """Capture score, window, padding, and version facts at rating time."""
    lead, tail, game = _padding_and_game(config)
    breakdown = {
        "score": float(metadata.virality_score),
        **{f"platform_fit.{name}": float(score) for name, score in metadata.platform_fit.items()},
    }
    candidate = _find_candidate(clip_path, metadata.clip_id)
    if candidate is not None:
        breakdown.update(
            {
                "candidate_score": float(candidate.score),
                "speech_fraction": float(candidate.speech_fraction),
                "silence_fraction": float(candidate.silence_fraction),
                "music_fraction": float(candidate.music_fraction),
                "static_fraction": float(candidate.static_fraction),
            }
        )
    run = _run_summary(clip_path)
    streamer = metadata.streamer or (run.streamer if run else "")
    vod_id = metadata.vod_id or (run.vod_id if run else None)
    if run and run.signals:
        breakdown["signal_count"] = float(len(run.signals))
    return ClipSnapshot(
        clip_id=metadata.clip_id,
        platform=metadata.platform,
        vod_id=vod_id,
        streamer=streamer,
        game=game,
        score=float(metadata.virality_score),
        signal_breakdown=breakdown,
        reasons=list(metadata.reasons),
        hook_title=metadata.hook_title,
        category=metadata.primary_category,
        start_s=float(metadata.source_start_s),
        end_s=float(metadata.source_end_s),
        pad_lead_s=lead,
        pad_tail_s=tail,
        padding_s=round(lead + tail, 3),
        duration_s=float(metadata.clip_length_s),
        config_hash=config_hash(config),
        config_version=config.version,
        clipforge_version=__version__,
        git_version=git_version(),
        source_url=metadata.source_url,
        clip_path=str(clip_path),
    )


def _padding_and_game(config: AppConfig) -> tuple[float, float, str]:
    """Use the remembered game profile when settings name one, else the general selection numbers."""
    settings = load_settings(config)
    game = str(settings.options.get("game") or "")
    if not game:
        game = "valorant" if config.selection.favor_fights else "general"
    profile = config.games.get(game)
    if profile is None:
        return float(config.selection.lead_s), float(config.selection.payoff_tail_s), game or "general"
    lead = float(profile.lead_s if profile.lead_s is not None else config.selection.lead_s)
    tail = float(profile.payoff_tail_s if profile.payoff_tail_s is not None else config.selection.payoff_tail_s)
    return lead, tail, game


def _run_dir(clip_path: Path) -> Path:
    """Clip JSON lives in <run>/<platform>/file.json."""
    return clip_path.parent.parent


def _run_summary(clip_path: Path) -> RunSummary | None:
    path = _run_dir(clip_path) / "run_summary.json"
    if not path.is_file():
        return None
    try:
        return RunSummary.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _find_candidate(clip_path: Path, clip_id: int) -> Candidate | None:
    folder = _run_dir(clip_path) / "_review"
    if not folder.is_dir():
        return None
    for path in folder.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict) or payload.get("clip_id") != clip_id:
            continue
        try:
            return Candidate.model_validate(payload)
        except Exception:
            continue
    return None
