# Contributing to Echo Echo

Bug reports, fixes, documentation and testing on other Linux desktops all help.

## Report a problem

[Open an issue](https://github.com/Boobalamurugan/echo-echo/issues/new/choose) with your distribution, desktop, whether you use X11 or Wayland, and the steps to reproduce it. Logs are in `~/.local/state/echo/logs/`. Do not attach private recordings or transcripts.

For security problems, follow [SECURITY.md](SECURITY.md) instead.

## Set up the project

Install the system libraries and `uv` from the [install guide](docs/install.md), then:

```sh
git clone https://github.com/Boobalamurugan/echo-echo.git
cd echo-echo
uv sync
uv run python -m voice_assistant
```

## Run the tests

They need no microphone, display or model download:

```sh
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu \
  uv run python -m unittest discover -s tests -v
```

## Send a change

1. For a large change, open an issue first so we can agree on the approach.
2. Create a branch from `main` and keep the change to one topic.
3. Add or update a test when behavior changes.
4. Run the tests and open a pull request that says what changed and how you checked it.

## Project conventions

- Interface code belongs in `voice_assistant/ui/`. State and coordination belong in `controller.py`.
- Long work runs in a background worker and reports through Qt signals.
- A new setting goes in both `settings.py` and `config/config.json`.
- Audio and transcripts never leave the computer. Changes that upload them will not be accepted.
- Do not commit recordings, logs, model files, or artwork and sounds you do not have the right to share.

By contributing, you agree that your work is released under the [MIT license](LICENSE).
