"""Content-addressed stage cache under a job's _work directory."""

from __future__ import annotations

import json
from pathlib import Path

from clipforge.core.util import sha1_text


class Cache:
    """Stores stage artifacts and a manifest of finished stages."""

    def __init__(self, work_dir: Path, key: str) -> None:
        self.work_dir = work_dir
        self.key = key
        self.root = work_dir / key[:12]
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"
        self._manifest = self._load()

    @staticmethod
    def make_key(*parts: str) -> str:
        """SHA1 of the identity parts."""
        return sha1_text(*parts)

    def path(self, name: str) -> Path:
        """Path for a named artifact. Does not create the file."""
        return self.root / name

    def exists(self, name: str) -> bool:
        """True when the artifact is on disk and the stage was marked done."""
        return self.path(name).is_file() and self.stage_done(name)

    def stage_done(self, stage: str) -> bool:
        """True when the manifest records the stage as done."""
        entry = self._manifest.get("stages", {}).get(stage, {})
        return entry.get("status") == "done"

    def write_json(self, name: str, payload: object) -> Path:
        """Write JSON and return the path."""
        target = self.path(name)
        if hasattr(payload, "model_dump"):
            text = payload.model_dump_json(indent=2)  # type: ignore[attr-defined]
        else:
            text = json.dumps(payload, indent=2)
        target.write_text(text + "\n", encoding="utf-8")
        return target

    def read_json(self, name: str) -> object:
        """Read a JSON artifact."""
        return json.loads(self.path(name).read_text(encoding="utf-8"))

    def mark(self, stage: str, detail: dict[str, str] | None = None) -> None:
        """Record a finished stage."""
        stages = self._manifest.setdefault("stages", {})
        stages[stage] = {"status": "done", "detail": detail or {}}
        self._save()

    def invalidate_after(self, stage: str, order: list[str]) -> None:
        """Mark this stage and every later stage as not done."""
        if stage not in order:
            return
        start = order.index(stage)
        stages = self._manifest.setdefault("stages", {})
        for name in order[start:]:
            stages.pop(name, None)
        self._save()

    def _load(self) -> dict:
        if self.manifest_path.is_file():
            return json.loads(self.manifest_path.read_text(encoding="utf-8"))
        return {"key": self.key, "stages": {}}

    def _save(self) -> None:
        self.manifest_path.write_text(json.dumps(self._manifest, indent=2) + "\n", encoding="utf-8")
