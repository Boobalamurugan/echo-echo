# Architecture

Echo Echo is a PySide6 desktop app. Speech recognition runs in a separate process.

```text
echo-echo toggle/show/quit ── local socket ── desktop controller
                                                   │
                                     model manager / engine selection
                                                   │
                                   persistent pipe (JSON + float32 audio)
                                       ├─ Whistle process (bundled Python)
                                       └─ Whisper process (optional GPU Python)
```

## Where things are

| Path | Responsibility |
|---|---|
| `main.py` | Entry point. Handles commands before importing the interface. |
| `controller.py` | The recording session: state, audio, transcription, clipboard, cleanup. |
| `core/` | Model downloads, engine selection, hardware detection, inference workers. |
| `audio/` | Microphone capture and recording storage. |
| `platform/` | X11 shortcut listener, focus-checked paste, Wayland shortcut detection. |
| `ui/` | Control Center, floating recorder, tray, onboarding, themes. |

## A dictation, step by step

1. The shortcut, tray or badge asks the controller to start recording.
2. The recorder captures 16 kHz mono audio and shows the level in the floating pill.
3. On stop, the controller saves the recording and sends the samples to the inference process.
4. The process returns text. The controller copies it to the clipboard and adds it to the history.

The states are idle, starting, recording, transcribing and inserting. While one operation runs, conflicting ones are rejected.

## Inference process

The process keeps the model in memory between recordings. Loading and transcription have time limits. Cancelling a transcription ends the process, so the model has to be reloaded afterwards. A crash in native code is reported in the interface and does not close the app. This is isolation for stability, not a security sandbox.

## Choosing an engine

In Auto mode, `core/backend_registry.py` picks an installed Whisper model that fits a compatible NVIDIA GPU, if the GPU runtime is also installed. Otherwise it uses Whistle on the CPU. If the GPU fails, Auto retries with an installed Whistle model. It never downloads anything during a transcription. If you choose CUDA yourself, errors are shown and there is no silent fallback.

## Optional GPU runtime

PyTorch and CUDA are not dependencies of the app. When someone confirms a Whisper download, Echo Echo:

1. checks for Linux on amd64, NVIDIA driver 580+ and compute capability 7.5+
2. downloads a pinned `uv` and verifies its hash
3. creates a separate Python environment in `~/.local/share/echo/runtimes/`
4. installs hash-locked packages and runs a CUDA test
5. makes the runtime available only if the test passes

A failed or cancelled setup leaves any earlier runtime in place.

## Regenerating the dependency locks

Use uv 0.9.5 and Python 3.11.13:

```sh
uv pip compile --python-version 3.11 --generate-hashes \
  packaging/linux/requirements.in -o packaging/linux/requirements.lock
uv pip compile --python-version 3.11 --generate-hashes \
  packaging/linux/gpu-build-requirements.in \
  -o voice_assistant/runtime/gpu-build-requirements.lock
uv pip compile --python-version 3.11 --generate-hashes \
  packaging/linux/gpu-requirements.in \
  -o voice_assistant/runtime/gpu-requirements.lock
uv lock
```
