"""Config, jobs, cache, logging, and the import boundary."""

from __future__ import annotations

import ast
import logging
from pathlib import Path

import yaml
from typer.testing import CliRunner

from clipforge.cli import app
from clipforge.core.cache import Cache
from clipforge.core.config import load_config
from clipforge.core.events import ProgressEvent
from clipforge.core.jobs import JobStore
from clipforge.core.logging import RedactFilter, configure_logging
from clipforge.core.paths import repo_root


def test_config_matches_yaml() -> None:
    config = load_config()
    raw = yaml.safe_load((repo_root() / "config" / "default.yaml").read_text(encoding="utf-8"))
    assert config.selection.min_score == raw["selection"]["min_score"]
    assert config.outro.duration_s == raw["outro"]["duration_s"]
    assert config.progress.stage_weights.ingest == raw["progress"]["stage_weights"]["ingest"]
    assert config.edit.silence_trim_threshold_s == raw["edit"]["silence_trim_threshold_s"]
    assert set(config.platforms) == {"tiktok", "instagram_reels", "facebook_reels"}
    assert config.platforms["tiktok"].suffix == "TT"
    assert config.platforms["tiktok"].safe_bottom == 480
    assert "badword1" in config.sensitive_terms.tiers["slur"].terms


def test_progress_event_bounds() -> None:
    event = ProgressEvent(job_id="abc", stage="ingest", message="ready", fraction=0.5)
    assert event.level == "info"


def test_job_store_roundtrip(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "jobs.sqlite")
    job = store.create({"destination": str(tmp_path)})
    store.mark_stage(job.id, "ingest", "done")
    store.update(job.id, status="running", stage="signals")
    again = JobStore(tmp_path / "jobs.sqlite")
    loaded = again.get(job.id)
    assert loaded is not None
    assert loaded.stages["ingest"] == "done"
    assert loaded.id in {row.id for row in again.incomplete()}


def test_cache_key_stable(tmp_path: Path) -> None:
    cache = Cache(tmp_path, Cache.make_key("vod", "1"))
    cache.write_json("note.json", {"ok": True})
    cache.mark("note.json")
    assert cache.exists("note.json")
    assert Cache.make_key("vod", "1") == Cache.make_key("vod", "1")


def test_cli_help() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "ClipForge" in result.stdout
    assert "run" in result.stdout


def test_redact_filter_hides_placeholder() -> None:
    configure_logging(terms=["badword1"])
    filt = RedactFilter(["badword1"])
    record = logging.LogRecord("clipforge", logging.INFO, __file__, 1, "saw badword1 here", (), None)
    assert filt.filter(record)
    assert "badword1" not in record.getMessage()
    assert "[redacted]" in record.getMessage()


def test_core_does_not_import_gui() -> None:
    root = repo_root() / "clipforge"
    for path in root.rglob("*.py"):
        if "gui" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert not name.startswith("PySide6"), path
                if path.name not in {"cli.py", "desktop.py"}:
                    assert not name.startswith("clipforge.gui"), path
