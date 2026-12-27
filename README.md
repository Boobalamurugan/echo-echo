<p align="center">
  <a href="https://boobalamurugan.github.io/echo-echo/">
    <img src="docs/images/banner.png" alt="Echo Echo: voice typing for Linux that stays on your laptop" width="100%">
  </a>
</p>

<p align="center">
  <a href="https://github.com/Boobalamurugan/echo-echo/actions/workflows/tests.yml"><img src="https://github.com/Boobalamurugan/echo-echo/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-336b3e" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/platform-Linux-121914" alt="Linux">
  <img src="https://img.shields.io/badge/python-3.11%2B-121914" alt="Python 3.11 or newer">
</p>

<p align="center">
  <a href="https://boobalamurugan.github.io/echo-echo/">Website</a> ·
  <a href="docs/install.md">Install guide</a> ·
  <a href="https://boobalamurugan.github.io/echo-echo/#demo">Demo video</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

Echo Echo is a free dictation app for the Linux desktop. Press **Ctrl+Alt+V** in any app, speak, and press it again. Your speech is turned into text on your own computer and copied to the clipboard.

There is no account, no telemetry and no server. The internet is only needed to download a speech model.

<p align="center">
  <img src="docs/images/demo.gif" alt="Pressing Ctrl+Alt+V opens the recorder, and the spoken words are pasted into a text editor" width="720">
</p>

## Features

- **Dictate from any app.** A small floating recorder opens over whatever you are doing.
- **Runs on an ordinary CPU.** The default model, Whistle, is about 17 MB.
- **Uses your GPU if you want.** Download OpenAI Whisper models for a supported NVIDIA card from inside the app.
- **Searchable history.** Find, replay, copy or export past dictations. Recordings are deleted after 24 hours unless you change it.
- **Transcribes files.** Turn WAV recordings (mono, 16 kHz) into text offline.
- **Light and dark themes**, a tray menu, and a choice of recorder position.

| History | Models | Light theme |
|---|---|---|
| ![History page with search and past dictations](docs/images/history-dark.png) | ![Models page with Whistle active and Whisper models to download](docs/images/models-dark.png) | ![Home page in the light theme](docs/images/home-light.png) |

## Install

**[Download the .deb package](https://github.com/Boobalamurugan/echo-echo/releases/latest/download/EchoEcho-linux-amd64.deb)** for Ubuntu 22.04 or later on a 64-bit Intel or AMD PC. The speech model is included. Then install it:

```sh
cd ~/Downloads
sudo apt install ./EchoEcho-linux-amd64.deb
```

Open **Echo Echo** from your app menu. When the sidebar says **Ready**, start dictating.

**On Wayland**, which recent Ubuntu versions use by default, apps cannot listen for global shortcuts. Bind a key to `/usr/bin/echo-echo toggle` in your keyboard settings.

### Install from source

```sh
sudo apt install build-essential git libportaudio2 libxcb-cursor0
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Open a new terminal, then:

```sh
git clone https://github.com/Boobalamurugan/echo-echo.git
cd echo-echo
./scripts/install-linux-user.sh
echo-echo
```

The first launch downloads the Whistle model. When the sidebar says **Ready**, start dictating.

On GNOME with Wayland, the installer offers to add the shortcut for you. On other Wayland desktops, bind a key to `~/.local/bin/echo-echo toggle` in your keyboard settings.

The [install guide](docs/install.md) covers GPU setup, troubleshooting, updates and removal.

## Current status

Echo Echo is in beta.

| | Status |
|---|---|
| Ubuntu 26.04 | Works, used on a real desktop |
| Ubuntu 22.04 and 24.04 | Package tested on clean systems with a virtual screen and microphone, not yet on real desktops |
| Debian package (`.deb`) | Beta, [download it](https://github.com/Boobalamurugan/echo-echo/releases/latest) or [build it yourself](docs/build-deb.md) |
| Other Linux desktops | Should work, not tested |
| Windows and macOS | Not supported yet |

Whistle supports English, German, French, Spanish, Italian, Dutch and Polish. For other languages, use a Whisper model on a GPU.

## Commands

| Command | What it does |
|---|---|
| `echo-echo` | Start the app, or open the window if it is already running |
| `echo-echo toggle` | Start or stop recording |
| `echo-echo show` | Open the Control Center |
| `echo-echo quit` | Quit the app |

## Privacy

Everything stays in your home folder:

| Data | Location |
|---|---|
| Settings | `~/.config/echo/config.json` |
| Recordings and transcripts | `~/.local/share/echo/recordings/` |
| Logs (spoken text is left out) | `~/.local/state/echo/logs/` |
| Whistle model | `~/.cache/cactus-needle/` |
| Whisper models | `~/.cache/whisper/` |

Downloads are checked against pinned SHA-256 hashes before they are used.

## How it works

```mermaid
flowchart LR
    K[Shortcut or tray] --> R[Recorder]
    R -->|16 kHz audio, in memory| W[Separate inference process]
    W --> M1[Whistle on CPU]
    W --> M2[Whisper on NVIDIA GPU]
    M1 --> C[Clipboard and history]
    M2 --> C
```

The speech model runs in its own process, so a model crash does not take down the app. Read [the architecture notes](docs/architecture.md) for more.

## Development

```sh
uv sync
uv run python -m voice_assistant
QT_QPA_PLATFORM=offscreen uv run python -m unittest discover -s tests
```

```text
voice_assistant/   the app: audio, inference, desktop integration, interface
tests/             unit and interface tests, no microphone needed
packaging/         PyInstaller and Debian package files
scripts/           install, build and maintenance scripts
docs/              guides
website/           the project website
```

Bug reports and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md).

## Make it yours

The logo comes from my own inspiration: Ben 10, the cartoon I grew up with. Yours can be different. Think of the cartoon you loved as a kid, draw something of your own inspired by it, and put it in your copy of the app.

The logo is drawn in these files:

| Where it appears | File |
|---|---|
| App and tray icon | `voice_assistant/assets/icons/download.svg` |
| Sidebar | `voice_assistant/ui/icons.py` |
| Record button on Home | `WatchHeroButton` in `voice_assistant/ui/components.py` |
| Floating recorder | `voice_assistant/ui/recorder_logo.py` |
| Terminal banner | `LOGO_LINES` in `voice_assistant/cli_banner.py` |
| Website | `website/assets/img/icon.svg` |

You can also change the sound that plays before recording, without touching the code: open **Settings → General → Recording sound** and choose your own audio file.

If you share your version publicly, use artwork and sounds you made or have permission to use.

## Credits

- [Whistle and Needle](https://huggingface.co/Cactus-Compute/whistle) by Cactus Compute (Apache-2.0)
- [Whisper](https://github.com/openai/whisper) by OpenAI (MIT)
- [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL-3.0)

The name is a fan tribute to Echo Echo from Ben 10, a show I grew up with.

## License and legal

The source code is released under the [MIT license](LICENSE), © 2026 Boobalamurugan S.

- **The license does not cover the logo or the Ben 10 names.** If you publish a fork, use your own name and logo.
- **This is an independent fan project.** It is not affiliated with, sponsored by or endorsed by Cartoon Network, Warner Bros. Discovery or the makers of Ben 10. Their trademarks belong to them.
- **Models and dependencies keep their own licenses.**

[NOTICE.md](NOTICE.md) has the full details, the third-party license list, and how rights holders can get in touch.
