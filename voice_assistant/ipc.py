"""Local command channel for controlling a running Echo Echo instance."""

from __future__ import annotations

import logging
import hashlib
import tempfile
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal, QLockFile
from PySide6.QtNetwork import QAbstractSocket, QLocalServer, QLocalSocket

logger = logging.getLogger(__name__)

SERVER_NAME = "echo-echo-control"
COMMAND_TOGGLE = "toggle"
COMMAND_QUIT = "quit"
COMMAND_SHOW = "show"


def _endpoint(name):
    # UserAccessOption alone does not arbitrate single-instance ownership on
    # Unix: Qt can rename its permission-controlled socket over an existing one.
    user = hashlib.sha256(str(Path.home()).encode()).hexdigest()[:12]
    identifier = f"{name}-{user}"
    return str(Path(tempfile.gettempdir()) / identifier) if sys.platform != 'win32' else identifier


class CommandServer(QObject):
    """Receive simple local commands from ``echo-echo <command>``."""

    toggle_requested = Signal()
    quit_requested = Signal()
    show_requested = Signal()

    def __init__(self, server_name: str = SERVER_NAME, parent: QObject | None = None):
        super().__init__(parent)
        self._server_name = _endpoint(server_name)
        self._lock = QLockFile(str(Path(tempfile.gettempdir()) / (Path(self._server_name).name + ".lock")))
        self._lock.setStaleLockTime(0)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._clients: list[QLocalSocket] = []
        self._listening = False
        self._server.newConnection.connect(self._on_new_connection)

    def start(self) -> bool:
        """Start listening for local control commands."""
        if not self._lock.tryLock(0):
            return False
        if self._server.listen(self._server_name):
            self._listening = True
            logger.info("Command server listening: %s", self._server_name)
            return True

        if (
            self._server.serverError()
            == QAbstractSocket.SocketError.AddressInUseError
        ):
            logger.info("Command server address in use; checking for stale socket.")
            probe = QLocalSocket()
            probe.connectToServer(self._server_name)
            if probe.waitForConnected(250):
                probe.disconnectFromServer()
                logger.warning("Another Echo Echo instance is already running.")
                return False

            QLocalServer.removeServer(self._server_name)
            if self._server.listen(self._server_name):
                self._listening = True
                logger.info("Command server listening after stale socket cleanup.")
                return True

        logger.error("Failed to start command server: %s", self._server.errorString())
        return False

    def stop(self) -> None:
        """Stop listening and close any pending client sockets."""
        for client in self._clients:
            client.disconnectFromServer()
            client.deleteLater()
        self._clients.clear()
        if self._server.isListening():
            self._server.close()
        if self._listening:
            QLocalServer.removeServer(self._server_name)
            self._listening = False
        self._lock.unlock()

    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            self._clients.append(client)
            client.readyRead.connect(lambda client=client: self._read_client(client))
            client.disconnected.connect(lambda client=client: self._drop_client(client))

    def _read_client(self, client: QLocalSocket) -> None:
        command = bytes(client.readAll()).decode("utf-8", errors="replace").strip()
        logger.info("Command received: %s", command)

        if command == COMMAND_TOGGLE:
            self.toggle_requested.emit()
            _reply(client, "ok\n")
        elif command == COMMAND_SHOW:
            self.show_requested.emit()
            _reply(client, "ok\n")
        elif command == COMMAND_QUIT:
            _reply(client, "ok\n")
            self.quit_requested.emit()
        else:
            _reply(client, f"error: unknown command '{command}'\n")

        client.disconnectFromServer()

    def _drop_client(self, client: QLocalSocket) -> None:
        if client in self._clients:
            self._clients.remove(client)
        client.deleteLater()


def send_command(
    command: str,
    server_name: str = SERVER_NAME,
    timeout_ms: int = 1000,
) -> tuple[bool, str]:
    """Send a command to the running app.

    Returns:
        ``(True, message)`` when the app acknowledges the command, otherwise
        ``(False, reason)``.
    """
    socket = QLocalSocket()
    socket.connectToServer(_endpoint(server_name))
    if not socket.waitForConnected(timeout_ms):
        return False, "Echo Echo is not running"

    socket.write(command.encode("utf-8"))
    socket.flush()
    socket.waitForBytesWritten(timeout_ms)

    if socket.waitForReadyRead(timeout_ms):
        response = bytes(socket.readAll()).decode("utf-8", errors="replace").strip()
    else:
        response = "error: Echo Echo did not acknowledge the command"

    socket.disconnectFromServer()
    return response == "ok", response


def _reply(client: QLocalSocket, message: str) -> None:
    client.write(message.encode("utf-8"))
    client.flush()
    if client.state() == QLocalSocket.LocalSocketState.ConnectedState:
        client.waitForBytesWritten(250)
