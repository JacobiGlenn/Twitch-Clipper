"""Recoverable trash for deleted clips. Files move to the app directory, then expire."""

from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.paths import user_dir


@dataclass
class TrashEntry:
    """One deleted clip. `files` maps the original path to its place in the trash."""

    entry_id: str
    clip_id: int
    hook_title: str
    deleted_at: float
    files: dict[str, str] = field(default_factory=dict)

    @property
    def path(self) -> Path:
        """Folder that holds this entry's manifest and files."""
        return Path(next(iter(self.files.values()))).parent if self.files else Path()


def trash_root(config: AppConfig) -> Path:
    """App-directory folder that holds deleted clips until they expire."""
    return user_dir(config.paths.settings_dirname) / config.overview.trash_dirname


def _manifest(entry_dir: Path) -> Path:
    return entry_dir / "entry.json"


def move_to_trash(config: AppConfig, clip_id: int, hook_title: str, paths: list[Path], now: float | None = None) -> TrashEntry:
    """Move every existing path into a new trash entry. Missing paths are skipped."""
    stamp = time.time() if now is None else now
    entry_id = f"{int(stamp)}-{clip_id:03d}-{uuid.uuid4().hex[:8]}"
    entry_dir = trash_root(config) / entry_id
    entry_dir.mkdir(parents=True, exist_ok=True)
    moved: dict[str, str] = {}
    for index, source in enumerate(paths):
        if not source.exists():
            continue
        target = entry_dir / f"{index:03d}_{source.name}"
        shutil.move(str(source), str(target))
        moved[str(source)] = str(target)
    entry = TrashEntry(entry_id=entry_id, clip_id=clip_id, hook_title=hook_title, deleted_at=stamp, files=moved)
    _manifest(entry_dir).write_text(
        json.dumps(
            {
                "entry_id": entry.entry_id,
                "clip_id": entry.clip_id,
                "hook_title": entry.hook_title,
                "deleted_at": entry.deleted_at,
                "files": entry.files,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return entry


def list_trash(config: AppConfig) -> list[TrashEntry]:
    """Trash entries, newest first."""
    root = trash_root(config)
    if not root.is_dir():
        return []
    entries: list[TrashEntry] = []
    for folder in root.iterdir():
        manifest = _manifest(folder)
        if not manifest.is_file():
            continue
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        entries.append(
            TrashEntry(
                entry_id=str(payload.get("entry_id") or folder.name),
                clip_id=int(payload.get("clip_id") or 0),
                hook_title=str(payload.get("hook_title") or ""),
                deleted_at=float(payload.get("deleted_at") or 0),
                files={str(k): str(v) for k, v in (payload.get("files") or {}).items()},
            )
        )
    entries.sort(key=lambda item: item.deleted_at, reverse=True)
    return entries


def restore(config: AppConfig, entry_id: str) -> list[Path]:
    """Move a trash entry's files back to where they were and drop the entry."""
    entry_dir = trash_root(config) / entry_id
    manifest = _manifest(entry_dir)
    if not manifest.is_file():
        return []
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    restored: list[Path] = []
    for original, trashed in (payload.get("files") or {}).items():
        source = Path(trashed)
        if not source.exists():
            continue
        target = Path(original)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        restored.append(target)
    shutil.rmtree(entry_dir, ignore_errors=True)
    return restored


def purge_expired(config: AppConfig, now: float | None = None) -> list[str]:
    """Permanently remove entries older than the configured keep time. Returns their ids."""
    stamp = time.time() if now is None else now
    keep_s = config.overview.trash_keep_s
    removed: list[str] = []
    for entry in list_trash(config):
        if stamp - entry.deleted_at >= keep_s:
            shutil.rmtree(trash_root(config) / entry.entry_id, ignore_errors=True)
            removed.append(entry.entry_id)
    return removed


def empty_trash(config: AppConfig) -> int:
    """Permanently remove every trash entry. The caller confirms first. Returns the count."""
    entries = list_trash(config)
    for entry in entries:
        shutil.rmtree(trash_root(config) / entry.entry_id, ignore_errors=True)
    return len(entries)
