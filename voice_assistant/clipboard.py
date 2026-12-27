"""Clipboard integration for the Voice Assistant."""

import logging

import pyperclip
from PySide6.QtWidgets import QApplication

logger = logging.getLogger(__name__)


class ClipboardManager:
    """Manages clipboard operations safely across Linux Wayland/X11."""

    def copy_to_clipboard(self, text: str) -> bool:
        """Copy text to the system clipboard."""
        app = QApplication.instance()
        if app is not None:
            clipboard = app.clipboard()
            if clipboard is not None:
                clipboard.setText(text)
                logger.info("event=clipboard_copied")
                return True

        try:
            pyperclip.copy(text)
            logger.info("event=clipboard_copied")
            return True
        except Exception as exc:
            logger.error("Failed to copy to clipboard: %s", exc)
            return False
