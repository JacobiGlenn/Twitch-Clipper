"""Shared fixtures. Qt runs offscreen so tests do not need a display."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("CLIPFORGE_HOME", tempfile.mkdtemp(prefix="clipforge-home-"))
Path(os.environ["CLIPFORGE_HOME"]).mkdir(parents=True, exist_ok=True)

import pytest

from clipforge.core.config import load_config


@pytest.fixture(scope="session")
def app_config():
    """Default config with a fast, deterministic encoder for tests."""
    return load_config(
        overrides={
            "encode": {"preset": "ultrafast", "video_encoder": "libx264", "crf": 28},
            "jobs": {"parallel_renders": 1},
        }
    )
