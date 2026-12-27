# Project Agent Notes

## Project Shape

- Python 3.11+ local desktop voice-to-clipboard assistant; Python package name: `echo`.
- Main package: `voice_assistant/`.
- Entry points:
  - `uv run python -m voice_assistant`
  - `uv run python -m voice_assistant.main`
  - installed script: `echo-echo = voice_assistant.main:main` (`uv run echo-echo`)
  - `echo-echo [toggle|quit|show]` sends a command to the running instance.
- Main runtime flow:
  - `voice_assistant/main.py` creates the Qt app and handles single-instance commands.
  - `voice_assistant/controller.py` coordinates state, recording, transcription, clipboard, UI, and cleanup.
  - `voice_assistant/audio/` captures and stores microphone recordings.
  - `voice_assistant/core/` handles model downloads, Whistle / OpenAI Whisper inference, and hardware selection.
  - `voice_assistant/platform/` handles desktop-specific integration; Wayland uses a desktop shortcut rather than global `pynput` listening.
  - `voice_assistant/ui/` contains the Control Center, floating recorder, tray, and settings UI.

## Commands

- Install/sync dependencies: `uv sync`
- Run app: `uv run python -m voice_assistant`
- Headless tests: `QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu uv run python -m unittest discover -s tests -v`
- Linux candidate build: `./scripts/build-linux.sh` (see `packaging/linux/` and `docs/build-deb.md`; not a public release).
- Package metadata: `pyproject.toml`; bundled defaults: `voice_assistant/config/config.json`.
- Checkout-only install/uninstall scripts: `./scripts/install-linux-user.sh`, `./scripts/uninstall-linux-user.sh`.

## Runtime Assumptions

- Linux desktop supports X11 global hotkeys via `pynput`; Wayland requires a desktop keyboard shortcut and disables automatic insertion/global keyboard listening.
- Uses PySide6/Qt for GUI, system tray, clipboard, and background event loop.
- Whistle and OpenAI Whisper transcribe locally; downloading model weights requires network access, but offline inference does not.
- Default backend is Auto: an installed Whisper model on a compatible NVIDIA GPU, otherwise Whistle on CPU.
- User config: `~/.config/echo/config.json` (XDG overrides supported).
- Logs: `~/.local/state/echo/logs/`.
- Recordings: `~/.local/share/echo/<audio_output_dir>/`, cleaned based on `audio_retention_hours` (0 retains indefinitely).

## Repository Notes

- Read the root `README.md` for project status and `docs/` for installation, packaging, and validation guidance.
- Check `git status` before edits and preserve unrelated worktree changes.
- The terminal launcher is `echo-echo`; `echo` is a shell builtin.

## Website

- `website/` is a static site with no build step, deployed by `.github/workflows/pages.yml`.
- Change its address with `scripts/set-site-url.py`. Keep the FAQ text, its JSON-LD and `llms.txt` in sync.

## Coding Conventions To Preserve

- Prefer existing Qt signal/slot structure and background workers for long-running work.
- Keep UI changes inside `voice_assistant/ui/` and coordination/state changes inside `controller.py`.
- Keep config changes reflected in `voice_assistant/settings.py` (`Settings`) and `voice_assistant/config/config.json`.
- Avoid broad refactors unless the task requires them.
- Keep recordings, logs, and generated audio out of source control.
