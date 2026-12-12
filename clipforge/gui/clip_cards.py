"""Turn Pipeline events and clip JSON into result cards. No Qt widgets here."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.events import ProgressEvent
from clipforge.core.models import ClipMetadata


@dataclass
class ClipCard:
    """One moment on the results grid. Platforms fill in as files finish."""

    clip_id: int
    hook_title: str
    score: float
    duration_s: float
    platforms: list[str] = field(default_factory=list)
    thumb: str | None = None
    files: dict[str, str] = field(default_factory=dict)
    json_paths: dict[str, str] = field(default_factory=dict)

    def merge(self, other: ClipCard) -> None:
        """Fold another platform of the same clip into this card."""
        if other.hook_title:
            self.hook_title = other.hook_title
        if other.score:
            self.score = other.score
        if other.duration_s:
            self.duration_s = other.duration_s
        if other.thumb and not self.thumb:
            self.thumb = other.thumb
        for platform in other.platforms:
            if platform not in self.platforms:
                self.platforms.append(platform)
        self.files.update(other.files)
        self.json_paths.update(other.json_paths)

    def review_path(self) -> str | None:
        """JSON the review editor can open."""
        for path in self.json_paths.values():
            if path:
                return path
        for mp4 in self.files.values():
            sidecar = Path(mp4).with_suffix(".json")
            if sidecar.is_file():
                return str(sidecar)
        return None

    def export_files(self) -> list[Path]:
        """Rendered videos that exist on disk."""
        found: list[Path] = []
        for path in self.files.values():
            candidate = Path(path)
            if candidate.is_file():
                found.append(candidate)
        return found


def card_from_event(event: ProgressEvent, config: AppConfig) -> ClipCard | None:
    """Build a card from a typed Pipeline event. Unknown payloads are ignored."""
    payload = event.payload or {}
    card = _from_payload(payload, config)
    if card is not None:
        return card
    file_path = payload.get("file") or payload.get("path")
    if isinstance(file_path, str) and file_path:
        loaded = card_from_clip_file(Path(file_path), config, thumb=_as_path(payload.get("thumb")))
        if loaded is not None:
            return loaded
    nested = payload.get("clip")
    if isinstance(nested, dict):
        return _from_payload(nested, config)
    clips = payload.get("clips")
    if isinstance(clips, list) and clips and isinstance(clips[0], dict):
        return _from_payload(clips[0], config)
    return None


def cards_from_event(event: ProgressEvent, config: AppConfig) -> list[ClipCard]:
    """One event may name a single clip or a list of them."""
    payload = event.payload or {}
    clips = payload.get("clips")
    if isinstance(clips, list) and clips:
        found: list[ClipCard] = []
        for item in clips:
            if isinstance(item, dict):
                card = _from_payload(item, config)
                if card is not None:
                    found.append(card)
            elif isinstance(item, str):
                card = card_from_clip_file(Path(item), config)
                if card is not None:
                    found.append(card)
        if found:
            return found
    card = card_from_event(event, config)
    return [card] if card is not None else []


def card_from_clip_file(path: Path, config: AppConfig, thumb: str | None = None) -> ClipCard | None:
    """Read sidecar JSON next to a rendered mp4, or the JSON itself."""
    json_path = path if path.suffix == ".json" else path.with_suffix(".json")
    mp4 = path if path.suffix == ".mp4" else path.with_suffix(".mp4")
    if json_path.is_file():
        try:
            meta = ClipMetadata.model_validate_json(json_path.read_text(encoding="utf-8"))
        except Exception:
            meta = None
        if meta is not None:
            files = dict(meta.files)
            video = files.get("mp4") or (str(mp4) if mp4.is_file() else None)
            if video:
                files["mp4"] = video
            shot = thumb or _thumb_beside(mp4 if mp4.is_file() else Path(video) if video else json_path)
            return ClipCard(
                clip_id=meta.clip_id,
                hook_title=meta.hook_title,
                score=meta.virality_score,
                duration_s=meta.clip_length_s,
                platforms=[meta.platform],
                thumb=shot,
                files={meta.platform: video} if video else {},
                json_paths={meta.platform: str(json_path)},
            )
    if mp4.is_file() or path.is_file():
        stem = path.stem
        clip_id = _clip_id_from_name(stem)
        return ClipCard(
            clip_id=clip_id,
            hook_title=_title_from_name(stem, config),
            score=0.0,
            duration_s=0.0,
            platforms=[path.parent.name] if path.parent.name else [],
            thumb=thumb or _thumb_beside(mp4 if mp4.suffix == ".mp4" else path),
            files={path.parent.name: str(mp4 if mp4.is_file() else path)},
            json_paths={},
        )
    return None


def cards_from_folder(folder: Path, config: AppConfig) -> list[ClipCard]:
    """Rebuild the grid from a finished destination folder."""
    by_id: dict[int, ClipCard] = {}
    if not folder.is_dir():
        return []
    for path in sorted(folder.rglob("*.json")):
        if path.parent.name.startswith("_") or path.name in {"run_summary.json"}:
            continue
        card = card_from_clip_file(path, config)
        if card is None:
            continue
        existing = by_id.get(card.clip_id)
        if existing is None:
            by_id[card.clip_id] = card
        else:
            existing.merge(card)
    return [by_id[key] for key in sorted(by_id)]


def _from_payload(payload: dict, config: AppConfig) -> ClipCard | None:
    file_path = payload.get("file") or payload.get("path") or payload.get("mp4")
    json_path = payload.get("json") or payload.get("metadata")
    if isinstance(json_path, str) and json_path:
        loaded = card_from_clip_file(Path(json_path), config, thumb=_as_path(payload.get("thumb")))
        if loaded is not None:
            _apply_payload(loaded, payload)
            return loaded
    if isinstance(file_path, str) and file_path:
        loaded = card_from_clip_file(Path(file_path), config, thumb=_as_path(payload.get("thumb")))
        if loaded is not None:
            _apply_payload(loaded, payload)
            return loaded
    clip_id = payload.get("clip_id")
    title = payload.get("hook_title") or payload.get("title")
    if clip_id is None and not title:
        return None
    platforms = _platforms(payload)
    score = float(payload.get("score") or payload.get("virality_score") or 0)
    duration = float(payload.get("duration_s") or payload.get("clip_length_s") or payload.get("duration") or 0)
    video = str(file_path) if isinstance(file_path, str) else None
    files = {platforms[0]: video} if video and platforms else ({"clip": video} if video else {})
    jsons = {}
    if isinstance(json_path, str) and json_path and platforms:
        jsons[platforms[0]] = json_path
    return ClipCard(
        clip_id=int(clip_id) if clip_id is not None else _clip_id_from_name(str(title)),
        hook_title=str(title or config.hook.fallback),
        score=score,
        duration_s=duration,
        platforms=platforms,
        thumb=_as_path(payload.get("thumb")),
        files=files,
        json_paths=jsons,
    )


def _apply_payload(card: ClipCard, payload: dict) -> None:
    title = payload.get("hook_title") or payload.get("title")
    if isinstance(title, str) and title:
        card.hook_title = title
    if payload.get("score") is not None or payload.get("virality_score") is not None:
        card.score = float(payload.get("score") or payload.get("virality_score") or card.score)
    if payload.get("duration_s") is not None or payload.get("clip_length_s") is not None:
        card.duration_s = float(payload.get("duration_s") or payload.get("clip_length_s") or card.duration_s)
    extra = _platforms(payload)
    for platform in extra:
        if platform not in card.platforms:
            card.platforms.append(platform)


def _platforms(payload: dict) -> list[str]:
    raw = payload.get("platforms")
    if isinstance(raw, list):
        return [str(item) for item in raw if item]
    platform = payload.get("platform")
    if isinstance(platform, str) and platform:
        return [platform]
    return []


def _as_path(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _thumb_beside(path: Path) -> str | None:
    jpg = path.with_suffix(".jpg")
    if jpg.is_file():
        return str(jpg)
    png = path.with_suffix(".png")
    if png.is_file():
        return str(png)
    return None


def _clip_id_from_name(stem: str) -> int:
    head = stem.split("_", 1)[0]
    if head.isdigit():
        return int(head)
    return abs(hash(stem)) % 100000


def _title_from_name(stem: str, config: AppConfig) -> str:
    parts = stem.split("_")
    if len(parts) >= 4:
        hook = parts[3].replace("-", " ").strip()
        if hook:
            return hook.title() if hook.islower() else hook
    return config.hook.fallback
