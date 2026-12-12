"""One window: a second launch focuses the first and the frozen child does not reopen the GUI."""

from __future__ import annotations

import ast
import multiprocessing
from pathlib import Path

from PySide6.QtWidgets import QApplication, QWidget

from clipforge.core.ffmpeg import _is_this_app, child_env, resolve_ffmpeg
from clipforge.core.paths import repo_root
from clipforge.gui.single_instance import InstanceGuard, prepare_runtime


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_prepare_runtime_calls_freeze_support(monkeypatch) -> None:
    called = {"n": 0}

    def fake() -> None:
        called["n"] += 1

    monkeypatch.setattr(multiprocessing, "freeze_support", fake)
    prepare_runtime()
    assert called["n"] == 1


def test_desktop_and_gui_prepare_runtime_before_launch() -> None:
    desktop = ast.parse((repo_root() / "clipforge" / "desktop.py").read_text(encoding="utf-8"))
    names = [node.func.id for node in ast.walk(desktop) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
    source = (repo_root() / "clipforge" / "desktop.py").read_text(encoding="utf-8")
    assert "prepare_runtime" in source
    assert source.find("prepare_runtime") < source.find("launch()")
    main_src = (repo_root() / "clipforge" / "__main__.py").read_text(encoding="utf-8")
    assert "freeze_support" in main_src
    del names


def test_second_guard_cannot_take_the_lock(app_config) -> None:
    _app()
    first = InstanceGuard(app_config.paths.settings_dirname)
    second = InstanceGuard(app_config.paths.settings_dirname)
    try:
        assert first.acquire() is True
        assert second.acquire() is False
    finally:
        first.release()
        second.release()


def test_second_launch_asks_the_first_window_to_focus(app_config) -> None:
    app = _app()
    first = InstanceGuard(app_config.paths.settings_dirname)
    second = InstanceGuard(app_config.paths.settings_dirname)
    window = QWidget()
    window.show()
    raised = {"n": 0}
    original = first.raise_window

    def wrapped() -> None:
        raised["n"] += 1
        original()

    first.raise_window = wrapped  # type: ignore[method-assign]
    try:
        assert first.acquire() is True
        first.bind_window(window)
        second.notify_existing()
        for _ in range(20):
            app.processEvents()
            if raised["n"]:
                break
        assert raised["n"] >= 1
        assert window.isVisible()
    finally:
        first.release()
        second.release()
        window.close()


def test_ffmpeg_resolution_skips_this_executable() -> None:
    import sys

    assert _is_this_app(sys.executable) is True
    binary = resolve_ffmpeg()
    assert Path(binary).resolve() != Path(sys.executable).resolve()
    assert child_env() is None
