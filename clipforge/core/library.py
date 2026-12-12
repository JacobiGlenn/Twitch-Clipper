"""Finished clips in ClipForge Videos. No Qt. Rename and trash live here."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from clipforge.core import clip_trash
from clipforge.core.config import AppConfig
from clipforge.core.models import ClipMetadata
from clipforge.output.layout import videos_root

SORT_NEWEST = "newest"
SORT_OLDEST = "oldest"
SORT_TITLE = "title"
SORT_LONGEST = "longest"
SORT_KEYS = (SORT_NEWEST, SORT_OLDEST, SORT_TITLE, SORT_LONGEST)


@dataclass
class LibraryItem:
    """One finished clip file the Library can open, rename, or trash."""

    title: str
    video: Path
    json_path: Path | None
    clip_id: int
    duration_s: float
    streamer: str = ""
    vod_id: str = ""
    source_url: str | None = None
    created_at: float = 0.0
    thumb: Path | None = None
    missing: bool = False

    @property
    def group_key(self) -> str:
        """Stable key for the source video this clip came from."""
        streamer = self.streamer.strip() or "other"
        vod = self.vod_id.strip() or "unknown"
        return f"{streamer}|{vod}"

    @property
    def group_label(self) -> str:
        """Human heading for the source video group."""
        streamer = self.streamer.strip()
        vod = self.vod_id.strip()
        if streamer and vod and vod != "unknown":
            return f"{streamer} · VOD {vod}"
        if streamer:
            return streamer
        return "Other clips"


def library_folder(destination: Path) -> Path:
    """Folder that holds finished clips for this destination."""
    return videos_root(destination)


def _read_meta(json_path: Path) -> ClipMetadata | None:
    try:
        return ClipMetadata.model_validate_json(json_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _item_from_paths(video: Path, json_path: Path | None, *, missing: bool) -> LibraryItem:
    title = video.stem
    clip_id = 0
    duration = 0.0
    streamer = ""
    vod_id = ""
    source_url = None
    if json_path is not None and json_path.is_file():
        metadata = _read_meta(json_path)
        if metadata is not None:
            title = metadata.hook_title or title
            clip_id = metadata.clip_id
            duration = metadata.clip_length_s
            streamer = metadata.streamer or ""
            vod_id = metadata.vod_id or ""
            source_url = metadata.source_url
    created = 0.0
    target = video if video.exists() else json_path
    if target is not None and target.exists():
        created = target.stat().st_mtime
    thumb = video.with_suffix(".jpg")
    return LibraryItem(
        title=title,
        video=video,
        json_path=json_path if json_path is not None and json_path.is_file() else None,
        clip_id=clip_id,
        duration_s=duration,
        streamer=streamer,
        vod_id=vod_id,
        source_url=source_url,
        created_at=created,
        thumb=thumb if thumb.is_file() else None,
        missing=missing or not video.is_file(),
    )


def list_library(destination: Path) -> list[LibraryItem]:
    """Every finished clip in ClipForge Videos, including leftover JSON whose mp4 is gone."""
    folder = library_folder(destination)
    if not folder.is_dir():
        return []
    items: list[LibraryItem] = []
    seen: set[str] = set()
    videos = sorted(folder.glob("*.mp4"), key=lambda path: path.stat().st_mtime, reverse=True)
    for video in videos:
        json_path = video.with_suffix(".json")
        items.append(_item_from_paths(video, json_path if json_path.is_file() else None, missing=False))
        seen.add(video.stem)
    for json_path in sorted(folder.glob("*.json")):
        if json_path.stem in seen:
            continue
        video = json_path.with_suffix(".mp4")
        if video.is_file():
            continue
        items.append(_item_from_paths(video, json_path, missing=True))
    items.sort(key=lambda item: item.created_at, reverse=True)
    return items


def matches_query(item: LibraryItem, query: str) -> bool:
    """True when the clip title, streamer, source id, or filename contains the query."""
    needle = " ".join(query.split()).lower()
    if not needle:
        return True
    haystack = " ".join(
        part for part in (item.title, item.streamer, item.vod_id, item.video.name, item.group_label) if part
    ).lower()
    return needle in haystack


def sort_items(items: list[LibraryItem], sort_key: str) -> list[LibraryItem]:
    """Return a new list ordered by the Library sort control."""
    key = sort_key if sort_key in SORT_KEYS else SORT_NEWEST
    if key == SORT_OLDEST:
        return sorted(items, key=lambda item: (item.created_at, item.title.lower()))
    if key == SORT_TITLE:
        return sorted(items, key=lambda item: (item.title.lower(), -item.created_at))
    if key == SORT_LONGEST:
        return sorted(items, key=lambda item: (-item.duration_s, -item.created_at))
    return sorted(items, key=lambda item: (-item.created_at, item.title.lower()))


def grouped_items(items: list[LibraryItem]) -> list[tuple[str, str, list[LibraryItem]]]:
    """Group clips by source video. Group order follows the first clip in `items`."""
    order: list[str] = []
    buckets: dict[str, list[LibraryItem]] = {}
    labels: dict[str, str] = {}
    for item in items:
        key = item.group_key
        if key not in buckets:
            order.append(key)
            buckets[key] = []
            labels[key] = item.group_label
        buckets[key].append(item)
    return [(key, labels[key], buckets[key]) for key in order]


def format_duration(seconds: float) -> str:
    """Length label. Zero means the sidecar did not record a duration."""
    if seconds <= 0:
        return "Length unknown"
    total = int(round(seconds))
    minutes, secs = divmod(total, 60)
    if minutes:
        return f"{minutes}:{secs:02d}"
    return f"{secs} s"


def format_date(timestamp: float) -> str:
    """Local calendar date for a clip file."""
    if timestamp <= 0:
        return "Date unknown"
    stamp = datetime.fromtimestamp(timestamp)
    return f"{stamp.strftime('%b')} {stamp.day}, {stamp.year}"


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


def _copy_fields(item: LibraryItem, **updates: object) -> LibraryItem:
    payload = {
        "title": item.title,
        "video": item.video,
        "json_path": item.json_path,
        "clip_id": item.clip_id,
        "duration_s": item.duration_s,
        "streamer": item.streamer,
        "vod_id": item.vod_id,
        "source_url": item.source_url,
        "created_at": item.created_at,
        "thumb": item.thumb,
        "missing": item.missing,
    }
    payload.update(updates)
    return LibraryItem(**payload)  # type: ignore[arg-type]


def rename_item(item: LibraryItem, title: str) -> LibraryItem:
    """Rename the clip file and its sidecars. The title is also written into the JSON."""
    clean = " ".join(title.split())
    if not clean:
        raise ValueError("Give the clip a name.")
    if item.missing or not item.video.is_file():
        raise ValueError("This clip file is missing, so it cannot be renamed.")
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
    thumb = target.with_suffix(".jpg")
    return _copy_fields(
        item,
        title=clean,
        video=target,
        json_path=json_path if json_path.is_file() else None,
        thumb=thumb if thumb.is_file() else None,
        missing=not target.is_file(),
        created_at=target.stat().st_mtime if target.is_file() else item.created_at,
    )


def trash_item(config: AppConfig, item: LibraryItem) -> clip_trash.TrashEntry:
    """Move one library clip and its sidecars to the recoverable trash."""
    return clip_trash.move_to_trash(config, item.clip_id, item.title, _sidecar_paths(item.video))


def restore_item(config: AppConfig, entry_id: str) -> list[Path]:
    """Bring a trashed library clip back."""
    return clip_trash.restore(config, entry_id)
