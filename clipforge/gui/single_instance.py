"""Keep one ClipForge window. A second launch focuses the first and exits."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QWidget

from clipforge.core.logging import log_event, logger
from clipforge.core.paths import user_dir

FOCUS_MESSAGE = b"focus\n"


def prepare_runtime() -> None:
    """Stop a frozen multiprocessing child from opening another window."""
    import multiprocessing

    multiprocessing.freeze_support()


def instance_lock_path(dirname: str) -> Path:
    """Lock file that marks the running ClipForge window."""
    folder = user_dir(dirname)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "clipforge.lock"


def instance_server_name(dirname: str) -> str:
    """Local socket name shared by every launch of this install."""
    token = "".join(ch if ch.isalnum() else "-" for ch in dirname).strip("-") or "clipforge"
    return f"clipforge-instance-{token}"


class InstanceGuard:
    """QLockFile plus a local socket. The primary owns the window."""

    def __init__(self, dirname: str) -> None:
        self.dirname = dirname
        self.lock_path = instance_lock_path(dirname)
        self.server_name = instance_server_name(dirname)
        self._lock = QLockFile(str(self.lock_path))
        self._lock.setStaleLockTime(30_000)
        self._server: QLocalServer | None = None
        self._window: QWidget | None = None

    def acquire(self) -> bool:
        """True when this process is the running instance."""
        if not self._lock.tryLock(200):
            self._lock.removeStaleLockFile()
            if not self._lock.tryLock(200):
                return False
        QLocalServer.removeServer(self.server_name)
        server = QLocalServer()
        if not server.listen(self.server_name):
            log_event(logger(), "instance_listen_failed", name=self.server_name)
        server.newConnection.connect(self._on_connection)
        self._server = server
        return True

    def notify_existing(self) -> None:
        """Ask the running window to come forward."""
        socket = QLocalSocket()
        socket.connectToServer(self.server_name)
        if not socket.waitForConnected(1500):
            return
        socket.write(FOCUS_MESSAGE)
        socket.flush()
        socket.waitForBytesWritten(1500)
        socket.disconnectFromServer()

    def bind_window(self, window: QWidget) -> None:
        """Raise this window when a later launch asks."""
        self._window = window

    def release(self) -> None:
        """Drop the lock when the window is closing. Tests call this too."""
        if self._server is not None:
            self._server.close()
            self._server = None
        if self._lock.isLocked():
            self._lock.unlock()

    def _on_connection(self) -> None:
        if self._server is None:
            return
        socket = self._server.nextPendingConnection()
        if socket is None:
            return
        socket.readyRead.connect(lambda: self._read_focus(socket))
        if socket.bytesAvailable():
            self._read_focus(socket)

    def _read_focus(self, socket: QLocalSocket) -> None:
        payload = bytes(socket.readAll())
        if FOCUS_MESSAGE.strip() in payload or payload:
            self.raise_window()
        socket.disconnectFromServer()

    def raise_window(self) -> None:
        """Bring the existing window to the front."""
        window = self._window
        if window is None:
            return
        window.show()
        window.setWindowState((window.windowState() | Qt.WindowState.WindowActive) & ~Qt.WindowState.WindowMinimized)
        window.raise_()
        window.activateWindow()
        log_event(logger(), "instance_focused")
