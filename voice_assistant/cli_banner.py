"""Rich-powered terminal startup banner for Echo Echo."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from rich.cells import cell_len
from rich.console import Console
from rich.style import Style
from rich.text import Text


NEON_GREEN = "#94FF00"
LOGO_LINES = [
    "      ███████████████",
    "       ███████████████████████",
    "     █████░░░░░░░░░░░░░░░█████",
    "   ████░░░░░░░░░░░░░░░░░░░░████",
    "  ███░░░░░░░░░░░░░░░░░░░░░░░░███",
    " ████  ░░░░░░░░░░░░░░░░░░  ████",
    " █████    ░░░░░░░░░░░░    █████",
    "███████     ░░░░░░░     ███████",
    "█████████     ░░     █████████",
    "███████████        ███████████",
    "███████████        ███████████",
    "█████████    ░░░░    █████████",
    "███████    ░░░░░░░░    ███████",
    " █████   ░░░░░░░░░░░░   █████",
    " ████  ░░░░░░░░░░░░░░░░  ████",
    "  ███░░░░░░░░░░░░░░░░░░░░███",
    "   ████░░░░░░░░░░░░░░░░████",
    "     █████░░░░░░░░░░█████",
    "       ███████████████",
]
_BANNER_RENDERED = False


@dataclass(frozen=True)
class BannerState:
    status: str
    cpu: str
    gpu: str
    hotkey: str


def _no_color() -> bool:
    return "NO_COLOR" in os.environ


def _make_console(width: int | None = None, height: int | None = None) -> Console:
    no_color = _no_color()
    return Console(
        color_system=None if no_color else "auto",
        force_terminal=None,
        no_color=no_color,
        soft_wrap=True,
        width=width,
        height=height,
    )


def detect_cpu_name() -> str:
    if platform.system() == "Linux":
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("model name"):
                        return line.split(":", 1)[1].strip()
        except OSError:
            pass

    if platform.system() == "Darwin" and shutil.which("sysctl"):
        try:
            return subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=0.5,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            pass

    return platform.processor() or platform.machine() or "Unknown CPU"


def detect_gpu_name() -> str:
    if shutil.which("nvidia-smi"):
        try:
            output = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader,nounits"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=0.7,
            )
            first_line = output.splitlines()[0].strip()
            if first_line:
                return first_line
        except (IndexError, OSError, subprocess.SubprocessError):
            pass

    if platform.system() == "Windows" and shutil.which("wmic"):
        try:
            output = subprocess.check_output(
                ["wmic", "path", "win32_VideoController", "get", "name"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=0.7,
            )
            for line in output.splitlines():
                line = line.strip()
                if line and line.lower() != "name":
                    return line
        except (OSError, subprocess.SubprocessError):
            pass

    return "CPU mode ready"


def detect_hotkey() -> str:
    env_hotkey = os.environ.get("ECHO_ECHO_BANNER_HOTKEY", "").strip()
    if env_hotkey:
        return _format_hotkey(env_hotkey)

    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    config_path = config_home / "echo" / "config.json"
    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            hotkey = json.load(handle).get("hotkey", "")
    except (OSError, json.JSONDecodeError, TypeError, AttributeError):
        hotkey = ""
    return _format_hotkey(hotkey or "<alt>+v")


def _format_hotkey(hotkey: str) -> str:
    replacements = {
        "<primary>": "Ctrl",
        "<ctrl>": "Ctrl",
        "<control>": "Ctrl",
        "<alt>": "Alt",
        "<shift>": "Shift",
        "<cmd>": "Cmd",
        "<super>": "Super",
    }
    formatted = re.sub(r">(?!\+|$)", ">+", hotkey.strip())
    parts = []
    for part in formatted.split("+"):
        part = part.strip()
        if part:
            display = replacements.get(part.lower(), part)
            parts.append(display.upper() if len(display) == 1 else display)
    return " + ".join(parts)


def _fit(text: str, width: int) -> str:
    if width <= 0:
        return ""

    out = ""
    used = 0
    for char in text:
        char_width = cell_len(char)
        if used + char_width > width:
            break
        out += char
        used += char_width
    return out


def _pad_text(text: Text, width: int) -> Text:
    current = cell_len(text.plain)
    if current < width:
        text.append(" " * (width - current))
    return text


def _logo_to_text(line: str) -> Text:
    text = Text()
    for char in line:
        if char == "░":
            text.append(char, style=Style(color=NEON_GREEN, bold=True))
        elif char == "█":
            text.append(char, style=Style(color="bright_black"))
        else:
            text.append(char)
    return text


def _scale_logo(max_width: int, max_height: int) -> list[str]:
    if max_width <= 0 or max_height <= 0:
        return []

    source_width = max(cell_len(line) for line in LOGO_LINES)
    source_height = len(LOGO_LINES)
    scale = max(source_width / max_width, source_height / max_height, 1)
    out_width = max(1, min(max_width, int(source_width / scale)))
    out_height = max(1, min(max_height, int(source_height / scale)))

    scaled: list[str] = []
    for y in range(out_height):
        source_y = min(source_height - 1, int(y * scale))
        source_line = LOGO_LINES[source_y].ljust(source_width)
        rendered = []
        for x in range(out_width):
            source_x = min(source_width - 1, int(x * scale))
            rendered.append(source_line[source_x])
        scaled.append("".join(rendered).rstrip())
    return scaled


def _status_copy(state: BannerState) -> tuple[str, Style, str, str]:
    status = state.status.upper()
    if status == "ACTIVATED":
        return (
            "● ACTIVATED",
            Style(color=NEON_GREEN, bold=True),
            "Your voice assistant is ready.",
            "Omnitrix online. Ready for your command.",
        )
    if status == "ERROR":
        return (
            "● ERROR",
            Style(color="red", bold=True),
            "Echo Echo could not start.",
            "Startup failed. Check the Echo log file.",
        )
    return (
        "● INITIALIZING",
        Style(color=NEON_GREEN, bold=True),
        "Starting your voice assistant.",
        "Omnitrix link is still coming online.",
    )


def _right_column(state: BannerState, width: int, compact: bool) -> list[Text]:
    status_text, status_style, lead, footer = _status_copy(state)

    def line(value: str = "", style: Style | str = "") -> Text:
        return Text(_fit(value, width), style=style)

    if compact:
        return [
            line("IT'S HERO TIME!", Style(color=NEON_GREEN, bold=True)),
            line("ECHO ECHO", Style(color="white", bold=True)),
            line(status_text, status_style),
            line(f"CPU {state.cpu}", "dim"),
            line(f"GPU {state.gpu}", "dim"),
            line(
                f"HOTKEY {state.hotkey}   CMD echo-echo",
                Style(color=NEON_GREEN),
            ),
        ]

    return [
        line("IT'S HERO TIME!", Style(color=NEON_GREEN, bold=True)),
        line(),
        line("ECHO ECHO", Style(color="white", bold=True)),
        line(status_text, status_style),
        line(),
        line(lead, "white"),
        line(),
        line("SYSTEM CONFIG", Style(color="bright_black", bold=True)),
        line(f"CPU  {state.cpu}", "bright_black"),
        line(f"GPU  {state.gpu}", "bright_black"),
        line(),
        line(f"HOTKEY  {state.hotkey}", Style(color=NEON_GREEN)),
        line("CMD     echo-echo", Style(color=NEON_GREEN)),
        line(),
        line(footer, "dim"),
    ]


def _center_text(text: Text, width: int) -> Text:
    pad = max(0, (width - cell_len(text.plain)) // 2)
    return Text(" " * pad) + text


def _two_column_lines(width: int, height: int, state: BannerState) -> list[Text]:
    available_height = max(1, height)
    gap = 4
    logo_width = min(34, max(24, width // 3))
    right_width = max(20, width - logo_width - gap)
    logo = _scale_logo(logo_width, available_height)
    info = _right_column(state, right_width, compact=False)
    content_height = min(available_height, max(len(logo), len(info)))

    lines: list[Text] = []
    for index in range(content_height):
        left = _logo_to_text(logo[index]) if index < len(logo) else Text()
        left = _pad_text(left, logo_width)
        right = info[index] if index < len(info) else Text()
        lines.append(left + Text(" " * gap) + right)
    return lines


def _compact_lines(width: int, height: int, state: BannerState) -> list[Text]:
    info = _right_column(state, width, compact=True)
    logo_height = max(0, height - len(info))
    logo = _scale_logo(min(width, 34), logo_height)
    lines = [_center_text(_logo_to_text(line), width) for line in logo]
    lines.extend(_center_text(line, width) for line in info)
    return lines


def build_banner(console: Console, state: BannerState) -> list[Text]:
    width = max(1, console.size.width)
    height = max(1, console.size.height - 1)
    use_two_column = width >= 86 and height >= 14
    lines = (
        _two_column_lines(width, height, state)
        if use_two_column
        else _compact_lines(width, height, state)
    )
    return lines[:height]


def render_banner(console: Console, state: BannerState) -> None:
    for line in build_banner(console, state):
        console.print(line)


def render_activation_effect(console: Console, status: str) -> None:
    if not console.is_terminal or _no_color():
        return

    messages = ["INITIALIZING OMNITRIX...", "IT'S HERO TIME!"]
    if status.upper() == "ACTIVATED":
        messages.append("ECHO ECHO ACTIVATED")
    for index, message in enumerate(messages):
        console.print(Text(message, style=Style(color=NEON_GREEN, bold=True)))
        if index < len(messages) - 1:
            time.sleep(0.18)


def render_startup_banner(
    status: str = "ACTIVATED",
    *,
    cpu: str | None = None,
    gpu: str | None = None,
    hotkey: str | None = None,
    animate: bool = False,
) -> None:
    global _BANNER_RENDERED
    if _BANNER_RENDERED:
        return

    console = _make_console()
    state = BannerState(
        status=status,
        cpu=cpu or detect_cpu_name(),
        gpu=gpu or detect_gpu_name(),
        hotkey=_format_hotkey(hotkey) if hotkey else detect_hotkey(),
    )
    if animate:
        render_activation_effect(console, status)
    render_banner(console, state)
    _BANNER_RENDERED = True


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render the Echo Echo terminal banner.")
    parser.add_argument("--status", default="INITIALIZING")
    parser.add_argument("--cpu", default=None)
    parser.add_argument("--gpu", default=None)
    parser.add_argument("--hotkey", default=None)
    parser.add_argument("--animate", action="store_true")
    parser.add_argument("--width", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--height", type=int, default=None, help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    console = _make_console(width=args.width, height=args.height)
    state = BannerState(
        status=args.status,
        cpu=args.cpu or detect_cpu_name(),
        gpu=args.gpu or detect_gpu_name(),
        hotkey=_format_hotkey(args.hotkey) if args.hotkey else detect_hotkey(),
    )
    if args.animate:
        render_activation_effect(console, args.status)
    render_banner(console, state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
