#!/usr/bin/env python3
"""Diagnose whether global keyboard capture works in this desktop session.

This uses pynput directly, which is the same global keyboard backend Echo Echo
uses for in-app hotkeys. If this script cannot see key presses, Echo Echo cannot
see them either without the `echo-echo toggle` desktop-shortcut route.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time

from pynput import keyboard


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Print global key events and test a pynput hotkey combo."
    )
    parser.add_argument(
        "--combo",
        default="<alt>+v",
        help="pynput combo to test, for example '<alt>+v' or '<ctrl>+<alt>+v'",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=30.0,
        help="seconds to listen before exiting; use 0 to run until Ctrl+C",
    )
    args = parser.parse_args()

    print("Echo Echo global keyboard diagnostic")
    print("-----------------------------------")
    print(f"combo:              {args.combo}")
    print(f"XDG_SESSION_TYPE:   {os.environ.get('XDG_SESSION_TYPE', '<unset>')}")
    print(f"WAYLAND_DISPLAY:    {os.environ.get('WAYLAND_DISPLAY', '<unset>')}")
    print(f"DISPLAY:            {os.environ.get('DISPLAY', '<unset>')}")
    print()

    if _looks_like_wayland():
        print(
            "Note: this looks like Wayland. Most Wayland sessions block "
            "app-level global key capture."
        )
        print("If no key events appear below, use an OS shortcut that runs:")
        print("  echo-echo toggle")
        print()

    stop_event = threading.Event()
    combo_count = 0

    def on_combo() -> None:
        nonlocal combo_count
        combo_count += 1
        print(f"MATCH #{combo_count}: {args.combo}", flush=True)

    try:
        hotkeys = keyboard.GlobalHotKeys({args.combo: on_combo})
        listener = keyboard.Listener(
            on_press=lambda key: print(f"press:   {_format_key(key)}", flush=True),
            on_release=lambda key: print(f"release: {_format_key(key)}", flush=True),
        )
    except Exception as exc:
        print(f"Could not create pynput listeners: {exc}", file=sys.stderr)
        return 1

    def handle_signal(signum: int, frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        hotkeys.start()
        listener.start()
    except Exception as exc:
        print(f"Could not start pynput listeners: {exc}", file=sys.stderr)
        return 1

    print("Listening now. Press keys, then press the combo.")
    print("Use Ctrl+C to stop early.")
    print()

    deadline = None if args.seconds == 0 else time.monotonic() + args.seconds
    while not stop_event.is_set():
        if deadline is not None and time.monotonic() >= deadline:
            break
        if not hotkeys.is_alive() or not listener.is_alive():
            print("A listener stopped unexpectedly.", file=sys.stderr)
            break
        time.sleep(0.1)

    hotkeys.stop()
    listener.stop()
    print()
    print(f"Combo matches seen: {combo_count}")
    return 0


def _looks_like_wayland() -> bool:
    return (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY"))
    )


def _format_key(key: keyboard.Key | keyboard.KeyCode) -> str:
    if isinstance(key, keyboard.KeyCode):
        if key.char is not None:
            return repr(key.char)
        return f"vk={key.vk}"
    return str(key)


if __name__ == "__main__":
    raise SystemExit(main())
