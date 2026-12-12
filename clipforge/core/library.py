"""Finished clips in ClipForge Videos. No Qt. Rename and trash live here."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from clipforge.core import clip_trash
from clipforge.core.config import AppConfig
from clipforge.core.models import ClipMetadata
from clipforge.output.layout import videos_root


@dataclass
class LibraryItem:
    """One finished clip file the Library can open, rename, or trash."""

    title: str
    video: Path
    json_path: Path | None
    clip_id: int
    duration_s: float


def library_folder(destination: Path) -> Path:
    """Folder that holds finished clips for this destination."""
    return videos_root(destination)


def list_library(destination: Path) -> list[LibraryItem]:
    """Every mp4 in ClipForge Videos, newest first."""
    folder = library_folder(destination)
    if not folder.is_dir():
        return []
    items: list[LibraryItem] = []
    for video in sorted(folder.glob("*.mp4"), key=lambda path: path.stat().st_mtime, reverse=True):
        json_path = video.with_suffix(".json")
        title = video.stem
        clip_id = 0
        duration = 0.0
        if json_path.is_file():
            try:
                metadata = ClipMetadata.model_validate_json(json_path.read_text(encoding="utf-8"))
            except Exception:
                metadata = None
            if metadata is not None:
                title = metadata.hook_title or title
                clip_id = metadata.clip_id
                duration = metadata.clip_length_s
        items.append(
            LibraryItem(
                title=title,
                video=video,
                json_path=json_path if json_path.is_file() else None,
                clip_id=clip_id,
                duration_s=duration,
            )
        )
    return items


def _sidecar_paths(video: Path) -> list[Path]:
    found = [video]
    for suffix in (".json", ".jpg", ".srt", ".ass"):
        path = video.with_suffix(suffix)
        if path.is_file():
            found.append(path)
    post = video.with_name(f"{video.stem}_post.txt")
    if post.is_file():
        found.append(post)
    return found


def rename_item(item: LibraryItem, title: str) -> LibraryItem:
    """Rename the clip file and its sidecars. The title is also written into the JSON."""
    clean = " ".join(title.split())
    if not clean:
        raise ValueError("Give the clip a name.")
    safe = "".join(ch if ch.isalnum() or ch in {" ", "-", "_"} else "_" for ch in clean).strip() or "clip"
    folder = item.video.parent
    target = folder / f"{safe}.mp4"
    if target.exists() and target != item.video:
        index = 2
        while True:
            candidate = folder / f"{safe}_{index}.mp4"
            if not candidate.exists():
                target = candidate
                break
            index += 1
    for source in _sidecar_paths(item.video):
        suffix = source.suffix if not source.name.endswith("_post.txt") else "_post.txt"
        if suffix == "_post.txt":
            dest = target.with_name(f"{target.stem}_post.txt")
        else:
            dest = target.with_suffix(suffix)
        if source != dest:
            source.rename(dest)
    json_path = target.with_suffix(".json")
    if json_path.is_file():
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict):
            payload["hook_title"] = clean
            files = payload.get("files") if isinstance(payload.get("files"), dict) else {}
            files["mp4"] = str(target)
            files["json"] = str(json_path)
            payload["files"] = files
            json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return LibraryItem(
        title=clean,
        video=target,
        json_path=json_path if json_path.is_file() else None,
        clip_id=item.clip_id,
        duration_s=item.duration_s,
    )


def trash_item(config: AppConfig, item: LibraryItem) -> clip_trash.TrashEntry:
    """Move one library clip and its sidecars to the recoverable trash."""
    return clip_trash.move_to_trash(config, item.clip_id, item.title, _sidecar_paths(item.video))


def restore_item(config: AppConfig, entry_id: str) -> list[Path]:
    """Bring a trashed library clip back."""
    return clip_trash.restore(config, entry_id)
