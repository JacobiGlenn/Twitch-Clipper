"""Per-video clip overview: read clips from a run folder, keep or delete them, share one caption spot.

No Qt here. The GUI calls these and re-renders through the pipeline.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from clipforge.core import clip_trash
from clipforge.core.config import AppConfig
from clipforge.core.models import ClipEdit, ClipMetadata, TextPlacement
from clipforge.edit.captions import default_caption_placement

ClipStatus = Literal["pending", "kept", "deleted"]

_STATE_FILE = "overview.json"

@dataclass
class OverviewClip:
    """One moment with every platform file that belongs to it."""

    clip_id: int
    hook_title: str
    score: float
    duration_s: float
    platforms: list[str] = field(default_factory=list)
    thumb: str | None = None
    json_paths: dict[str, str] = field(default_factory=dict)
    mp4_paths: dict[str, str] = field(default_factory=dict)
    needs_review: bool = False
    status: ClipStatus = "pending"

    def review_path(self) -> str | None:
        """JSON the review editor opens for this clip."""
        for path in self.json_paths.values():
            return path
        return None

    def files(self) -> list[Path]:
        """Every file on disk that belongs to this clip: videos, JSON, captions, thumbnails."""
        found: list[Path] = []
        for text in list(self.mp4_paths.values()) + list(self.json_paths.values()):
            base = Path(text)
            candidates = [base.with_suffix(suffix) for suffix in config_suffixes()]
            candidates.append(base.with_name(f"{base.stem}_post.txt"))
            for candidate in candidates:
                if candidate.is_file() and candidate not in found:
                    found.append(candidate)
        return found


def config_suffixes() -> tuple[str, ...]:
    """Sidecar files the pipeline writes next to each clip video."""
    return (".mp4", ".json", ".srt", ".ass", ".jpg")


def is_run_folder(folder: Path) -> bool:
    """A run folder holds run_summary.json or clip JSON in platform subfolders."""
    if not folder.is_dir():
        return False
    if (folder / "run_summary.json").is_file():
        return True
    for child in folder.iterdir():
        if not child.is_dir():
            continue
        if (child / "run_summary.json").is_file():
            return False
        if child.name.startswith("_"):
            continue
        for path in child.glob("*.json"):
            if _is_clip_json(path):
                return True
    return any(_is_clip_json(path) for path in folder.glob("*.json"))


def _is_clip_json(path: Path) -> bool:
    """A clip JSON carries a clip id and an mp4 path."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and "clip_id" in payload and bool(payload.get("files", {}).get("mp4"))


def latest_run_folder(destination: Path) -> Path | None:
    """The most recently written run folder under a destination, or the folder itself when it is a run."""
    if is_run_folder(destination):
        return destination
    if not destination.is_dir():
        return None
    runs = [path for path in destination.iterdir() if is_run_folder(path) and not path.name.startswith("_")]
    if runs:
        return max(runs, key=lambda path: path.stat().st_mtime)
    from clipforge.core.config import load_config
    from clipforge.core.paths import cache_dir

    jobs = cache_dir(load_config().paths.settings_dirname) / "jobs"
    if not jobs.is_dir():
        return None
    cached = [path for path in jobs.iterdir() if is_run_folder(path)]
    if not cached:
        return None
    return max(cached, key=lambda path: path.stat().st_mtime)


def _read_state(run_dir: Path) -> dict[str, str]:
    path = run_dir / _STATE_FILE
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    clips = payload.get("clips") if isinstance(payload, dict) else None
    return {str(key): str(value) for key, value in clips.items()} if isinstance(clips, dict) else {}


def _write_state(run_dir: Path, state: dict[str, str]) -> None:
    (run_dir / _STATE_FILE).write_text(json.dumps({"clips": state}, indent=2) + "\n", encoding="utf-8")


def set_status(run_dir: Path, clip_id: int, status: ClipStatus) -> None:
    """Remember whether a clip is pending, kept, or deleted."""
    state = _read_state(run_dir)
    state[str(clip_id)] = status
    _write_state(run_dir, state)


def _clip_json_paths(run_dir: Path) -> list[Path]:
    """Clip JSON beside mp4s, in platform folders or flat in the run folder (clean naming)."""
    found: list[Path] = []
    folders = [run_dir] + [child for child in sorted(run_dir.iterdir()) if child.is_dir() and not child.name.startswith("_")]
    for folder in folders:
        for path in sorted(folder.glob("*.json")):
            if path.name in {"run_summary.json", _STATE_FILE}:
                continue
            found.append(path)
    return found


def load_clips(run_dir: Path, include_deleted: bool = False) -> list[OverviewClip]:
    """Every rendered clip in the run folder, one entry per clip id, sorted by id."""
    if not run_dir.is_dir():
        return []
    state = _read_state(run_dir)
    clips: dict[int, OverviewClip] = {}
    for path in _clip_json_paths(run_dir):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict) or not payload.get("files", {}).get("mp4") or "clip_id" not in payload:
            continue
        try:
            metadata = ClipMetadata.model_validate(payload)
        except Exception:
            continue
        clip = clips.get(metadata.clip_id)
        if clip is None:
            clip = OverviewClip(
                clip_id=metadata.clip_id,
                hook_title=metadata.hook_title,
                score=metadata.virality_score,
                duration_s=metadata.clip_length_s + metadata.outro_length_s,
                needs_review=metadata.needs_review,
            )
            clips[metadata.clip_id] = clip
        if metadata.platform not in clip.platforms:
            clip.platforms.append(metadata.platform)
        clip.json_paths[metadata.platform] = str(path)
        mp4 = Path(metadata.files["mp4"])
        if not mp4.is_file():
            mp4 = path.with_suffix(".mp4")
        clip.mp4_paths[metadata.platform] = str(mp4)
        if clip.thumb is None:
            cache_thumb = run_dir / "thumbs" / f"{mp4.stem}.jpg"
            for thumb in (cache_thumb, mp4.with_suffix(".jpg"), path.with_suffix(".jpg")):
                if thumb.is_file():
                    clip.thumb = str(thumb)
                    break
        clip.needs_review = clip.needs_review or metadata.needs_review
    ordered: list[OverviewClip] = []
    for clip_id in sorted(clips):
        clip = clips[clip_id]
        status = state.get(str(clip_id), "pending")
        clip.status = status if status in {"pending", "kept", "deleted"} else "pending"  # type: ignore[assignment]
        if clip.status == "deleted" and not include_deleted:
            continue
        if not any(Path(mp4).is_file() for mp4 in clip.mp4_paths.values()):
            continue
        ordered.append(clip)
    return ordered


def set_hook_title(config: AppConfig, run_dir: Path, clip_id: int, title: str) -> list[Path]:
    """Write a new three-word hook into every platform JSON for the clip. Returns the JSON paths."""
    words = title.split()
    if len(words) != config.hook.words:
        raise ValueError(f"The hook title needs exactly {config.hook.words} words.")
    clean = " ".join(words)
    written: list[Path] = []
    for clip in load_clips(run_dir, include_deleted=True):
        if clip.clip_id != clip_id:
            continue
        for text in clip.json_paths.values():
            path = Path(text)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["hook_title"] = clean
            edit = payload.get("edit") or {}
            edit["hook_title"] = clean
            payload["edit"] = edit
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            written.append(path)
    return written


def caption_placement(config: AppConfig, clip: OverviewClip) -> TextPlacement:
    """The caption spot stored on the clip, or the default."""
    path = clip.review_path()
    if path:
        try:
            metadata = ClipMetadata.model_validate_json(Path(path).read_text(encoding="utf-8"))
            if metadata.edit and metadata.edit.caption:
                return metadata.edit.caption
        except Exception:
            pass
    return default_caption_placement(config)


def apply_music_to_all(
    run_dir: Path,
    enabled: bool,
    music_level: float,
    source_audio_level: float,
) -> list[Path]:
    """Store one background-music mix on every clip JSON in the run."""
    written: list[Path] = []
    for clip in load_clips(run_dir):
        for text in clip.json_paths.values():
            path = Path(text)
            payload = json.loads(path.read_text(encoding="utf-8"))
            edit = ClipEdit.model_validate(payload.get("edit") or {})
            edit = edit.model_copy(
                update={
                    "background_music": enabled,
                    "music_level": music_level,
                    "source_audio_level": source_audio_level,
                }
            )
            payload["edit"] = edit.model_dump()
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            written.append(path)
    return written


def apply_caption_to_all(run_dir: Path, placement: TextPlacement) -> list[Path]:
    """Store one caption placement on every clip JSON in the run. Returns the JSON paths written."""
    written: list[Path] = []
    for clip in load_clips(run_dir):
        for text in clip.json_paths.values():
            path = Path(text)
            payload = json.loads(path.read_text(encoding="utf-8"))
            edit = ClipEdit.model_validate(payload.get("edit") or {})
            edit = edit.model_copy(update={"caption": placement})
            payload["edit"] = edit.model_dump()
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            written.append(path)
    return written


def render_targets(run_dir: Path) -> list[Path]:
    """One JSON per clip, enough for rerender_clip to reach every platform file."""
    targets: list[Path] = []
    for clip in load_clips(run_dir):
        path = clip.review_path()
        if path:
            targets.append(Path(path))
    return targets


def delete_clip(config: AppConfig, run_dir: Path, clip: OverviewClip, now: float | None = None) -> clip_trash.TrashEntry:
    """Move a clip's files to the recoverable trash and mark it deleted."""
    entry = clip_trash.move_to_trash(config, clip.clip_id, clip.hook_title, clip.files(), now=now)
    set_status(run_dir, clip.clip_id, "deleted")
    return entry


def restore_clip(config: AppConfig, run_dir: Path, entry_id: str) -> list[Path]:
    """Bring a deleted clip back from the trash as pending."""
    restored = clip_trash.restore(config, entry_id)
    for path in restored:
        if path.suffix == ".json":
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if "clip_id" in payload:
                set_status(run_dir, int(payload["clip_id"]), "pending")
                break
    return restored


def keep_clip(run_dir: Path, clip_id: int) -> None:
    """Mark a clip as kept."""
    set_status(run_dir, clip_id, "kept")


def keep_all(run_dir: Path) -> list[int]:
    """Mark every pending clip kept. Returns the ids that changed."""
    changed: list[int] = []
    for clip in load_clips(run_dir):
        if clip.status == "pending":
            set_status(run_dir, clip.clip_id, "kept")
            changed.append(clip.clip_id)
    return changed


def rejected_clips(run_dir: Path) -> list[OverviewClip]:
    """Clips still waiting for a decision. Kept clips are the ones the user wants."""
    return [clip for clip in load_clips(run_dir) if clip.status == "pending"]


def delete_rejected(config: AppConfig, run_dir: Path, now: float | None = None) -> list[clip_trash.TrashEntry]:
    """Trash every clip that was not kept. The caller confirms first."""
    entries: list[clip_trash.TrashEntry] = []
    for clip in rejected_clips(run_dir):
        entries.append(delete_clip(config, run_dir, clip, now=now))
    return entries


def kept_files(run_dir: Path) -> list[Path]:
    """Videos of every kept clip, for download."""
    found: list[Path] = []
    for clip in load_clips(run_dir):
        if clip.status != "kept":
            continue
        for text in clip.mp4_paths.values():
            path = Path(text)
            if path.is_file():
                found.append(path)
    return found
