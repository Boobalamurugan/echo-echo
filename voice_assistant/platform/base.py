"""Capabilities are explicit; unsupported integrations never report success."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Capabilities:
    global_hotkeys: bool = False
    safe_hotkey_changes: bool = False
    text_insertion: bool = False
    target_restore: bool = False
    autostart: bool = False
    permission_checks: bool = False


class PlatformAdapter:
    capabilities = Capabilities()

    def register_hotkey(self, shortcut: str, callback: Callable[[], None]):
        raise NotImplementedError('Global shortcuts are unsupported on this platform.')

    def unregister_hotkey(self, handle) -> None:
        if handle is not None:
            handle.stop()
            handle.join(timeout=1)

    def capture_target(self):
        return None

    def insert_text(self, target) -> bool:
        """Paste existing clipboard only if the intended target is still focused."""
        return False

    def restore_target(self, target):
        raise NotImplementedError('Target restoration is not implemented.')

    def set_autostart(self, enabled: bool):
        raise NotImplementedError('Use the Linux installer; runtime autostart is coming soon.')

    def check_permissions(self) -> dict[str, str]:
        return {'microphone': 'Checked when opening the input',
                'keyboard': 'Platform permission checks are not implemented'}

    def tray_available(self) -> bool:
        from PySide6.QtWidgets import QSystemTrayIcon
        return QSystemTrayIcon.isSystemTrayAvailable()

    def notify(self, tray, title: str, message: str):
        if self.tray_available():
            tray.showMessage(title, message)
