# Install Echo Echo

You need a 64-bit Linux desktop, a microphone, and an internet connection for the first setup. Echo Echo is developed on Ubuntu.

## Install the package

This is the easiest way. You need Ubuntu 22.04 or later on a 64-bit Intel or AMD PC.

1. [Download the .deb package](https://github.com/Boobalamurugan/echo-echo/releases/latest/download/EchoEcho-linux-amd64.deb).
2. Install it:

   ```sh
   cd ~/Downloads
   sudo apt install ./EchoEcho-linux-amd64.deb
   ```

3. Start **Echo Echo** from the app menu.

The Whistle speech model is included, so it works offline from the start. On Wayland, [add the shortcut](#set-up-the-shortcut-on-wayland) as well.

Use `apt`, not `dpkg -i`. Echo Echo needs the system libraries `libportaudio2` and `libxcb-cursor0`; `apt` installs them, `dpkg -i` does not. If you already ran `dpkg -i` and it reported dependency problems, finish the install with:

```bash
sudo apt update
sudo apt --fix-broken install
```

To check the download, compare the output of `sha256sum EchoEcho-linux-amd64.deb` with `SHA256SUMS.txt` on the [release page](https://github.com/Boobalamurugan/echo-echo/releases/latest).

## Install from source

1. Install the system libraries and [uv](https://docs.astral.sh/uv/), which provides the right Python version:

   ```sh
   sudo apt install build-essential git libportaudio2 libxcb-cursor0
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Open a new terminal, then download Echo Echo and run its installer:

   ```sh
   git clone https://github.com/Boobalamurugan/echo-echo.git
   cd echo-echo
   ./scripts/install-linux-user.sh
   ```

   The installer adds an `echo-echo` command and an app menu entry to your user account. It does not need sudo. Keep the folder, because the app runs from it.

3. Start **Echo Echo** from the app menu, or run `echo-echo`. If the command is not found, log out and back in.

The first launch downloads the Whistle speech model, about 17 MB.

## Make your first dictation

1. On **Home**, choose your microphone and select **Test microphone**.
2. Wait until the sidebar says **Ready**.
3. Press **Ctrl+Alt+V**, or click the badge, and speak.
4. Press the shortcut again to stop. The text is copied to your clipboard.
5. Press **Ctrl+V** where you want the text.

On X11, Echo Echo also tries to paste for you if the same window still has focus. You can turn off automatic copying in **Settings**.

To use your own recording sound, open **Settings → General → Recording sound** and choose an MP3, WAV, OGG or FLAC file. Only the first 2.5 seconds play.

## Set up the shortcut on Wayland

Wayland does not let apps listen for global shortcuts, so your desktop runs the command instead. On GNOME, the source installer offers to set this up. To add it yourself ([steps with screenshots](https://boobalamurugan.github.io/echo-echo/install/#wayland)):

1. Open **Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts**.
2. Add a shortcut with the command `/usr/bin/echo-echo toggle`. If you installed from source, use `/home/YOUR_NAME/.local/bin/echo-echo toggle`.
3. Assign **Ctrl+Alt+V**.

Echo Echo must already be running. On Wayland it never types into other windows; you paste the text yourself. Some desktops may also ignore the recorder's position setting.

## Use an NVIDIA GPU

This is optional. You need driver 580 or newer and a card with compute capability 7.5 or newer.

1. Open **Models** and choose a Whisper model. Start with `tiny` (75 MB) or `base` (142 MB).
2. Select **Download** and confirm the GPU runtime, which takes several GB.

The runtime is kept in `~/.local/share/echo/runtimes/` and does not change your system Python or drivers. If the GPU fails in Auto mode, Echo Echo goes back to Whistle on the CPU.

## Fix common problems

| Problem | What to do |
|---|---|
| No microphone levels | Check the input device in your system sound settings, then choose it again on **Home**. |
| The shortcut does nothing | On Wayland, add the desktop shortcut above. On X11, another app may use the same keys; quit Echo Echo, change `hotkey` in `~/.config/echo/config.json` and start it again. |
| No tray icon | Some GNOME setups need a tray extension. The Control Center works without one. |
| A model will not load | Open **Models**, download it again, then reload it from **Settings → Advanced**. |
| The app does not start | Run `/usr/bin/echo-echo --foreground`, or `uv run echo-echo` in the project folder if you installed from source, and read the message. Logs are in `~/.local/state/echo/logs/`. |

If that does not help, [open an issue](https://github.com/Boobalamurugan/echo-echo/issues). Leave out private recordings and transcripts.

## Update

Quit the app first. If you used the package, download the new one and install it the same way. If you installed from source, run this in the project folder:

```sh
git pull && uv sync
```

## Remove

Quit the app first. If you used the package, run:

```sh
sudo apt remove echo-echo
```

If you installed from source, run the uninstaller, then delete the project folder:

```sh
./scripts/uninstall-linux-user.sh
```

Settings, recordings and models stay on your disk. To delete settings, recordings and history too, run the source uninstaller with `--purge`. It does not ask again, so export anything you want to keep first. Model caches in `~/.cache/whisper/` and `~/.cache/cactus-needle/` may be shared with other apps.
