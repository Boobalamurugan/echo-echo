"""Linux integration. Never synthesize X11 input in a Wayland session."""
import os
import sys
from pathlib import Path
import tempfile
from contextlib import closing
from voice_assistant.platform.base import PlatformAdapter, Capabilities


def is_wayland_session() -> bool:
    return os.environ.get('XDG_SESSION_TYPE', '').lower() == 'wayland' or bool(os.environ.get('WAYLAND_DISPLAY'))


class LinuxAdapter(PlatformAdapter):
    def __init__(self):
        x11 = bool(os.environ.get('DISPLAY')) and not is_wayland_session()
        self.capabilities = Capabilities(global_hotkeys=x11, text_insertion=x11, autostart=True)

    def set_autostart(self, enabled):
        directory = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'autostart'
        destination = directory / 'io.github.navee.echo.desktop'
        if not enabled:
            destination.unlink(missing_ok=True)
            return
        def quote(value):
            return '"' + ''.join('\\' + char if char in '\\"`$' else char for char in str(value).replace('%', '%%')) + '"'
        command = quote(sys.executable)
        extra = ''
        if not getattr(sys, 'frozen', False):
            command += ' -m voice_assistant'
            extra = 'Path=' + str(Path(__file__).resolve().parents[2]) + '\n'
        directory.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write('[Desktop Entry]\nType=Application\nName=Echo Echo\n'
                    + 'Exec=' + command + '\n' + extra + 'Icon=echo-echo\nTerminal=false\n')
            os.replace(temporary, destination)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)

    def register_hotkey(self, shortcut, callback):
        if not self.capabilities.global_hotkeys:
            raise RuntimeError('Use a desktop shortcut running “echo-echo toggle” on Wayland.')
        from pynput.keyboard import GlobalHotKeys, HotKey
        keys = HotKey.parse(shortcut)
        if len(keys) < 2 or len(keys) != len(set(keys)):
            raise ValueError('Use a modifier and a key without duplicates.')
        listener = GlobalHotKeys({shortcut: callback})
        listener.daemon = True
        try:
            listener.start()
            # pynput.wait() has no timeout; a failed X connection can hang it.
            with listener._condition:
                ready = listener._condition.wait_for(lambda: listener._ready, timeout=1.0)
            if not ready or not listener.is_alive():
                raise RuntimeError('Keyboard listener did not start.')
        except Exception:
            listener.stop()
            raise
        return listener

    def capture_target(self):
        if not self.capabilities.text_insertion:
            return None
        try:
            from Xlib.display import Display
            with closing(Display()) as display:
                focus = display.get_input_focus().focus
                return focus.id if hasattr(focus, 'id') else None
        except Exception:
            return None

    def insert_text(self, target):
        if target is None or not self.capabilities.text_insertion:
            return False
        try:
            from Xlib.display import Display
            from Xlib import X, XK
            from Xlib.ext import xtest
            with closing(Display()) as display:
                # A server grab closes the check/send race. Never steal focus.
                display.grab_server()
                try:
                    focus = display.get_input_focus().focus
                    if getattr(focus, 'id', None) != target:
                        return False
                    # Do not paste while a physical modifier is held.
                    if display.screen().root.query_pointer().mask & (X.ShiftMask | X.ControlMask | X.Mod1Mask | X.Mod4Mask):
                        return False
                    ctrl = display.keysym_to_keycode(XK.string_to_keysym('Control_L'))
                    v = display.keysym_to_keycode(XK.string_to_keysym('v'))
                    xtest.fake_input(display, X.KeyPress, ctrl)
                    xtest.fake_input(display, X.KeyPress, v)
                    xtest.fake_input(display, X.KeyRelease, v)
                    xtest.fake_input(display, X.KeyRelease, ctrl)
                finally:
                    display.ungrab_server()
                    display.sync()
            return True
        except Exception:
            return False
