"""Load music defaults from config/music.yaml. Numbers stay in the file."""

from __future__ import annotations

from pathlib import Path
import yaml
from pydantic import BaseModel, ConfigDict, Field

from clipforge.core.errors import ConfigError
from clipforge.core.paths import config_dir


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DuckConfig(_Strict):
    threshold: float
    ratio: float
    attack_ms: float
    release_ms: float
    makeup: float


class CategoryRule(_Strict):
    energy: list[float] = Field(default_factory=list)
    bpm: list[float] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class GameMatch(_Strict):
    moods: list[str] = Field(default_factory=list)
    categories: dict[str, CategoryRule] = Field(default_factory=dict)


class MatchingConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    default: GameMatch
    valorant: GameMatch | None = None

    def for_game(self, game: str) -> GameMatch:
        extra = getattr(self, game, None) if game else None
        if isinstance(extra, GameMatch):
            return extra
        if isinstance(extra, dict):
            return GameMatch.model_validate(extra)
        return self.default


class MusicSettings(_Strict):
    enabled: bool
    music_level: float
    source_audio_level: float
    library_dirname: str
    extensions: list[str]
    duck: DuckConfig
    matching: MatchingConfig


def load_music_settings(path: Path | None = None) -> MusicSettings:
    """Read config/music.yaml."""
    target = path or (config_dir() / "music.yaml")
    if not target.is_file():
        raise ConfigError(f"Missing music config: {target}")
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(f"Music config must be a mapping: {target}")
    try:
        return MusicSettings.model_validate(data)
    except Exception as exc:
        raise ConfigError(f"Invalid music config: {exc}") from exc
