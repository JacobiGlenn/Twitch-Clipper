"""Remember the destination folder and option overrides between launches."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from clipforge.core.config import AppConfig
from clipforge.core.paths import user_dir


class Settings(BaseModel):
    """User preferences stored under the settings directory."""

    destination: str | None = None
    wizard_done: bool = False
    glyph_path: str | None = None
    whisper_model: str | None = None
    options: dict = Field(default_factory=dict)


def settings_path(config: AppConfig) -> Path:
    """Path to settings.json."""
    return user_dir(config.paths.settings_dirname) / "settings.json"


def load_settings(config: AppConfig) -> Settings:
    """Load settings, or defaults when the file is missing."""
    path = settings_path(config)
    if not path.is_file():
        return Settings()
    return Settings.model_validate_json(path.read_text(encoding="utf-8"))


def save_settings(config: AppConfig, settings: Settings) -> Path:
    """Write settings.json and return the path."""
    path = settings_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(settings.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def read_json(path: Path) -> dict:
    """Read a JSON object. Used by small callers that should not import a second parser."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(path.name)
    return payload
