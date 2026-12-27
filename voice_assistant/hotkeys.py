"""Qt bridge for platform shortcut registration."""
import logging
from PySide6.QtCore import QObject, Signal
from voice_assistant.platform import get_platform
from voice_assistant.platform.linux import is_wayland_session as _is_wayland_session

logger = logging.getLogger(__name__)


class HotkeyManager(QObject):
    hotkey_activated = Signal()

    def __init__(self, hotkey='<ctrl>+<alt>+v', parent=None, platform=None):
        super().__init__(parent)
        self._hotkey_str = hotkey
        self.platform = platform or get_platform()
        self._listener = None
        self.error = ''

    @property
    def registered_shortcut(self):
        return self._hotkey_str if self._listener is not None else ''

    def start(self) -> bool:
        if self._listener is not None:
            return True
        try:
            self._listener = self.platform.register_hotkey(self._hotkey_str, self.hotkey_activated.emit)
            self.error = ''
            return True
        except Exception as exc:
            self.error = str(exc)
            logger.warning('event=hotkey_unavailable reason=%s', self.error)
            return False

    def replace(self, shortcut: str) -> None:
        if shortcut == self._hotkey_str:
            return
        if not self.platform.capabilities.safe_hotkey_changes:
            raise RuntimeError('Shortcut editing is disabled: this adapter cannot validate system conflicts. Use desktop Keyboard settings.')
        replacement = self.platform.register_hotkey(shortcut, self.hotkey_activated.emit)
        previous = self._listener
        self._listener = replacement
        self._hotkey_str = shortcut
        self.platform.unregister_hotkey(previous)

    def stop(self):
        self.platform.unregister_hotkey(self._listener)
        self._listener = None
