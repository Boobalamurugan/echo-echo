"""Read the existing GNOME shortcut for display; never modify compositor bindings."""
import ast
import os
import re
import shlex
import subprocess


def desktop_recording_shortcut():
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland"):
        return None

    def read(schema, key):
        result = subprocess.run(["gsettings", "get", schema, key], capture_output=True,
                                text=True, timeout=1, check=True)
        value = result.stdout.strip()
        if value.startswith("@as "):
            value = value[4:]
        return ast.literal_eval(value)

    try:
        paths = read("org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings")
        for path in paths:
            schema = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:" + path
            command = shlex.split(read(schema, "command"))
            if len(command) != 2 or os.path.basename(command[0]) != "echo-echo" or command[1] != "toggle":
                continue
            binding = read(schema, "binding")
            parts = re.findall(r"<([^>]+)>", binding)
            key = re.sub(r"<[^>]+>", "", binding)
            if not key:
                continue
            names = {"Primary": "Ctrl", "Control": "Ctrl", "Alt": "Alt", "Shift": "Shift", "Super": "Super"}
            return " + ".join([names.get(p, p) for p in parts] + [key.upper()])
    except (OSError, subprocess.SubprocessError, ValueError, SyntaxError, TypeError):
        pass
    return None
