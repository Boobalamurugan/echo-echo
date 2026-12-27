"""Select a platform adapter without importing keyboard libraries eagerly."""
import sys
from voice_assistant.platform.base import PlatformAdapter


def get_platform() -> PlatformAdapter:
    if sys.platform.startswith('linux'):
        from voice_assistant.platform.linux import LinuxAdapter
        return LinuxAdapter()
    if sys.platform == 'win32':
        from voice_assistant.platform.windows import WindowsAdapter
        return WindowsAdapter()
    if sys.platform == 'darwin':
        from voice_assistant.platform.macos import MacOSAdapter
        return MacOSAdapter()
    return PlatformAdapter()
