"""Entry point for the Voice-to-Clipboard Assistant.

Run with:
    python -m voice_assistant.main

Or from the project root:
    uv run python -m voice_assistant.main
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

from voice_assistant.ipc import COMMAND_QUIT, COMMAND_TOGGLE, COMMAND_SHOW, send_command



def configure_qt_platform() -> None:
    """Prefer XWayland when available so the recorder can be positioned.

    Native Wayland ignores top-level move requests. Preserve explicit user Qt
    platform choices and fall back to native Wayland if xcb cannot initialize.
    Global hotkeys still use the existing Wayland desktop-shortcut path.
    """
    wayland = os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or os.environ.get("WAYLAND_DISPLAY")
    if sys.platform.startswith("linux") and wayland and os.environ.get("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb;wayland")


def main() -> int:
    """Launch the voice assistant application."""
    if sys.argv[1:2] == ['--speech-worker']:
        from voice_assistant.core.inference_worker import run
        return run()
    if len(sys.argv) > 1:
        from PySide6.QtCore import QCoreApplication
        command_app = QCoreApplication(sys.argv)
        return _run_command(sys.argv[1:])

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    app = None
    controller = None
    try:
        configure_qt_platform()
        app = QApplication(sys.argv)
        app.setApplicationName("Echo Echo")
        app.setApplicationDisplayName("Echo Echo")
        from voice_assistant import __version__
        app.setApplicationVersion(__version__)
        app.setDesktopFileName("io.github.navee.echo")
        icon_path = Path(__file__).parent / "assets" / "icons" / "download.svg"
        if icon_path.exists():
            app.setWindowIcon(QIcon(str(icon_path)))
        app.setQuitOnLastWindowClosed(False)  # keep running as background daemon

        opened, _ = send_command(COMMAND_SHOW, timeout_ms=250)
        if opened:
            return 0
        from voice_assistant.controller import ApplicationController
        controller = ApplicationController()
        if not controller.start():
            return 0
        _render_terminal_banner("ACTIVATED")
    except Exception:
        _render_terminal_banner("ERROR")
        raise

    # Allow Ctrl+C to terminate cleanly
    signal.signal(signal.SIGINT, lambda *_: _shutdown(controller, app))
    signal.signal(signal.SIGTERM, lambda *_: _shutdown(controller, app))

    # Also install a timer so Python can handle signals
    # (Qt blocks the Python signal handler otherwise)
    from PySide6.QtCore import QTimer

    timer = QTimer()
    timer.start(500)
    timer.timeout.connect(lambda: None)  # lets Python process signals

    return app.exec()


def _run_command(args: list[str]) -> int:
    command = args[0].strip().lower()
    if command not in {COMMAND_TOGGLE, COMMAND_QUIT, COMMAND_SHOW}:
        print(f"Unknown command: {args[0]}", file=sys.stderr)
        print("Usage: echo-echo [toggle|quit|show]", file=sys.stderr)
        return 2

    ok, message = send_command(command)
    if message:
        stream = sys.stdout if ok else sys.stderr
        print(message, file=stream)
    return 0 if ok else 1


def _render_terminal_banner(status: str) -> None:
    if getattr(sys, "frozen", False) or not sys.stdout or not sys.stdout.isatty() or os.environ.get("ECHO_ECHO_SKIP_APP_BANNER") == "1":
        return
    from voice_assistant.cli_banner import render_startup_banner
    render_startup_banner(status=status, animate=status == "ACTIVATED")


def _shutdown(controller: ApplicationController, app: QApplication) -> None:
    """Perform a clean shutdown."""
    controller.shutdown()


if __name__ == "__main__":
    sys.exit(main())
