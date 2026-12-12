"""Locate the repo, config, and user settings directories."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from clipforge.core.errors import ConfigError


def repo_root() -> Path:
    """Return the directory that contains config/default.yaml and pyproject.toml."""
    env = os.environ.get("CLIPFORGE_ROOT")
    if env:
        root = Path(env).expanduser().resolve()
        if (root / "config" / "default.yaml").is_file():
            return root
        raise ConfigError(f"CLIPFORGE_ROOT does not contain config/default.yaml: {root}")
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        resources = Path(sys.executable).resolve().parents[1] / "Resources"
        for bundled in (meipass, resources, meipass.parent / "Resources"):
            if (bundled / "config" / "default.yaml").is_file():
                return bundled
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "config" / "default.yaml").is_file() and (
            (candidate / "pyproject.toml").is_file() or getattr(sys, "frozen", False)
        ):
            return candidate
    raise ConfigError("Could not find config/default.yaml. Run ClipForge from the repo or set CLIPFORGE_ROOT.")


def default_files_dir() -> Path:
    """Folder clips use until the user picks another one."""
    return Path.home() / "Files"


def config_dir() -> Path:
    """Return the config directory."""
    return repo_root() / "config"


def assets_dir() -> Path:
    """Return the assets directory."""
    return repo_root() / "assets"


def user_dir(dirname: str) -> Path:
    """Settings directory. CLIPFORGE_HOME overrides the location for tests."""
    override = os.environ.get("CLIPFORGE_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / dirname


def cache_dir(dirname: str) -> Path:
    """App cache for VOD reruns, job work, and logs. Not the user's clip folder."""
    path = user_dir(dirname) / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def purge_stale_cache(dirname: str, keep_s: float) -> None:
    """Delete job folders and old logs after the keep window. Finished videos stay in the destination."""
    import shutil
    import time

    root = cache_dir(dirname)
    cutoff = time.time() - max(0.0, keep_s)
    jobs = root / "jobs"
    if jobs.is_dir():
        for path in jobs.iterdir():
            try:
                stale = path.stat().st_mtime < cutoff
            except OSError:
                continue
            if stale and path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif stale and path.is_file():
                path.unlink(missing_ok=True)
    for path in root.glob("clipforge*.log"):
        try:
            stale = path.stat().st_mtime < cutoff
        except OSError:
            continue
        if stale:
            path.unlink(missing_ok=True)


def profiles_dir() -> Path:
    """Return the repo profiles directory, creating it if needed."""
    path = repo_root() / "profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path
