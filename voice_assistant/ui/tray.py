"""System tray icon manager.

Provides a persistent tray icon with a themed context menu showing status,
model info, and recording controls.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Signal, Slot, Qt
from PySide6.QtGui import QAction, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from voice_assistant.ui.icons import vector_icon
from voice_assistant.ui.theme import colors

logger = logging.getLogger(__name__)


class SystemTrayManager(QObject):
    """Manages the application's system tray icon and context menu."""

    quit_requested = Signal()
    settings_requested = Signal()
    toggle_requested = Signal()
    cancel_requested = Signal()

    def __init__(
        self,
        icon_path: str = "",
        theme: str = "dark",
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)

        self._theme_mode = theme
        self._state = "IDLE"
        self._icon = self._resolve_icon(icon_path)
        self._tray = QSystemTrayIcon(self._icon, self)
        self._tray.setToolTip("Echo Echo - Idle")

        self._menu = QMenu()

        # Status item (non-interactive)
        self._status_action = QAction("Status: Idle", self._menu)
        self._status_action.setEnabled(False)
        self._menu.addAction(self._status_action)

        # Model info (retained for compatibility)
        self._model_action = QAction("Model: —", self._menu)
        self._model_action.setEnabled(False)

        self._menu.addSeparator()

        self._toggle_action = QAction("Start recording", self._menu)
        self._toggle_action.triggered.connect(self.toggle_requested.emit)
        self._menu.addAction(self._toggle_action)

        self._cancel_action = QAction("Cancel recording", self._menu)
        self._cancel_action.triggered.connect(self.cancel_requested.emit)
        self._cancel_action.setEnabled(False)
        self._menu.addAction(self._cancel_action)

        self._settings_action = QAction("Open Echo Echo", self._menu)
        self._settings_action.triggered.connect(self.settings_requested.emit)
        self._menu.addAction(self._settings_action)

        self._menu.addSeparator()

        self._quit_action = QAction("Quit", self._menu)
        self._quit_action.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(self._quit_action)

        self.set_theme(theme)
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._activated)

    def set_theme(self, mode: str) -> None:
        self._theme_mode = mode
        tone = colors(mode)
        self._menu.setStyleSheet(
            f"""
            QMenu {{
                background-color: {tone['surface']};
                color: {tone['text']};
                border: 1px solid {tone['border']};
                border-radius: 8px;
                padding: 5px;
                font-size: 13px;
                font-family: 'Noto Sans', 'DejaVu Sans', sans-serif;
            }}
            QMenu::item {{
                padding: 7px 24px 7px 12px;
                border-radius: 6px;
            }}
            QMenu::item:selected {{
                background-color: {tone['raised']};
                color: {tone['text']};
            }}
            QMenu::item:disabled {{
                color: {tone['muted']};
            }}
            QMenu::separator {{
                height: 1px;
                background: {tone['border']};
                margin: 4px 8px;
            }}
            """
        )
        self._refresh_icons()

    def _refresh_icons(self) -> None:
        tone = colors(self._theme_mode)
        is_rec = self._state == "RECORDING"
        self._toggle_action.setIcon(
            vector_icon("stop" if is_rec else "mic", tone["accent"] if is_rec else tone["primary"], 16)
        )
        self._cancel_action.setIcon(vector_icon("close", tone["muted"], 16))
        self._settings_action.setIcon(vector_icon("open_in_new", tone["muted"], 16))
        self._quit_action.setIcon(vector_icon("power_settings_new", tone["muted"], 16))

    def _activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.settings_requested.emit()

    def update_actions(self, state, testing=False):
        self._state = state
        self._toggle_action.setEnabled(not testing and state in {"IDLE", "STARTING_RECORDING", "RECORDING"})
        self._toggle_action.setText(
            "Cancel activation" if state == "STARTING_RECORDING"
            else "Stop recording" if state == "RECORDING"
            else "Start recording"
        )
        self._cancel_action.setEnabled(testing or state in {"STARTING_RECORDING", "RECORDING", "TRANSCRIBING"})
        self._refresh_icons()

    def notify_copied(self, inserted=False):
        from voice_assistant.platform import get_platform
        message = "Paste sent to the original application." if inserted else "Transcription copied. Paste with Ctrl+V."
        get_platform().notify(self._tray, "Echo Echo", message)

    def show(self) -> None:
        self._tray.show()
        logger.info("System tray icon visible.")

    def hide(self) -> None:
        self._tray.hide()

    @Slot(str)
    def update_status(self, status: str) -> None:
        self._status_action.setText(f"Status: {status}")
        self._tray.setToolTip(f"Echo Echo - {status}")

    @Slot(str)
    def update_model_info(self, info: str) -> None:
        self._model_action.setText(f"Model: {info}")

    @staticmethod
    def _resolve_icon(user_path: str) -> QIcon:
        if user_path:
            p = Path(user_path)
            if p.exists():
                return QIcon(str(p))
            logger.warning("Custom icon not found: %s — using default.", p)

        icon_path = Path(__file__).parent.parent / "assets" / "icons" / "download.svg"
        if icon_path.exists():
            return QIcon(str(icon_path))

        svg_path = Path(__file__).parent.parent / "assets" / "icons" / "microphone.svg"
        if svg_path.exists():
            renderer = QSvgRenderer(str(svg_path))
            pixmap = QPixmap(64, 64)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()
            return QIcon(pixmap)

        return QIcon.fromTheme("audio-input-microphone")
