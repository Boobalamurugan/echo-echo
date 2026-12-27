# Build the Debian package

This builds the beta package offered on the [release page](https://github.com/Boobalamurugan/echo-echo/releases/latest). Build on **Ubuntu 22.04
amd64** for the glibc 2.35 baseline. A bundle built on a newer host must not be
relabeled as 22.04-compatible. No GPU is needed to build the CPU package. Never
freeze a developer `.venv`, run the app as root, or publish before the
desktop checks in step 4 pass.

## 1. Build

Docker must be running and your account must have access to the Docker daemon;
dependency and pinned CPU-asset downloads need internet and several GB of free
disk. The checkout is mounted and `build/` and `dist/` are modified. This builds
inside Ubuntu 22.04 even when your desktop runs Ubuntu 24.04 or 26.04; do not
run `scripts/build-linux.sh` directly on a newer host.

```sh
git status --short
docker build -t echo-linux-builder -f packaging/linux/Dockerfile .
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e UV_PYTHON_INSTALL_DIR=/workspace/build/uv-python \
  -e UV_CACHE_DIR=/workspace/build/uv-cache \
  -v "$PWD:/workspace" echo-linux-builder
```

If `docker build` reports `docker-credential-desktop: executable file not
found`, its configured credential helper is broken. For the public Ubuntu base
image, retry with a temporary anonymous Docker config (no permanent changes):

```sh
TMP_DOCKER_CONFIG=$(mktemp -d)
printf '{}\n' > "$TMP_DOCKER_CONFIG/config.json"
DOCKER_CONFIG="$TMP_DOCKER_CONFIG" docker build -t echo-linux-builder -f packaging/linux/Dockerfile .
rm -rf "$TMP_DOCKER_CONFIG"
```

Or reuse an existing builder image **only** after checking it is Ubuntu 22.04
amd64: `docker run --rm --entrypoint bash echo-linux-builder -lc '. /etc/os-release; echo "$ID $VERSION_ID $(uname -m)"'`.
Then run the `docker run` build command above. Keep the old `.deb` until the new
artifact and checksum are verified; builds do not require a GPU.

`scripts/build-linux.sh` creates an isolated hash-locked CPU environment, asserts
that torch/faster_whisper/ctranslate2 are absent, runs unit tests, downloads and
SHA-256-verifies Whistle CPU weights and its matching native engine, removes stale
bundle output, freezes with PyInstaller, checks that the bundled model loads on
first launch without a model download, checks ELF glibc symbols, and packages the
result. The default CPU model **is included**; no CUDA libraries or optional GPU
models are bundled. GPU locks are shipped as small data files for later **opt-in** setup.
See [architecture.md](architecture.md) for architecture and lock regeneration.

The actual output path is printed by the build. The current package revision
is `1.1.1-15`, defined by `DEBIAN_VERSION` in `scripts/package-deb.py`.
Never package an old `dist/echo-echo`.

## 2. Verify the exact artifact

```sh
OUT=$(find dist -maxdepth 1 -type d -name 'EchoEcho-v*-ubuntu22.04-baseline-test' | sort -V | tail -1)
(cd "$OUT" && sha256sum -c SHA256SUMS.txt)
dpkg-deb --field "$OUT/EchoEcho-linux-amd64.deb" Version Architecture Installed-Size Depends
```

Ensure `OUT` is the **newly generated** candidate. Check that the files are
inside the package (no separate model download is needed):

```sh
dpkg-deb --contents "$OUT/EchoEcho-linux-amd64.deb" | grep -E 'whistle.cact|libneedle3.so|LICENSE-cactus.txt'
```

The build runs an offline first-launch smoke test. To check CPU inference yourself
without a cached model, run (no sudo):

```sh
CACHE=$(mktemp -d)
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu \
  dist/echo-echo/echo-echo --self-test \
  --backend whistle --device cpu --model whistle --model-cache "$CACHE"
rmdir "$CACHE"
```

Expect `"inference": "cpu completed"` and `"released": true`. For meaningful
recognition testing, add `--audio /path/to/known-16khz-mono.wav`. The default silent
fixture only tests load/execute/release. These diagnostics never download models.

## 3. Optional GPU validation

On a supported NVIDIA host, use **Models → OpenAI Whisper → Download**, confirm
the several-GB user-runtime download, then select the model. Requires Linux amd64,
driver 580+ and compute capability 7.5+; no drivers are installed by Echo Echo.
After setup, test the frozen executable against a cached model:

```sh
nvidia-smi
QT_QPA_PLATFORM=offscreen dist/echo-echo/echo-echo --self-test \
  --backend whisper --device cuda --model base \
  --model-cache "${XDG_CACHE_HOME:-$HOME/.cache}/whisper"
```

Expect `"optional_gpu_installed": true` and `"inference": "cuda completed"`.
Installing torch in the developer environment does not enable the frozen app.
Never install packages inside `/opt/echo-echo` manually. If setup fails, use
Whistle and check disk/network/driver compatibility before retrying. If testing
inside Docker, NVIDIA Container Toolkit and `--gpus all` are required; build and
CPU smoke tests do not need them.

## 4. Install and desktop-test

Transfer that exact `.deb` and checksum to clean Ubuntu **22.04, 24.04 and 26.04
amd64** machines. Verify hashes, quit the old running instance, then:

```sh
sudo apt install ./EchoEcho-linux-amd64.deb
/usr/bin/echo-echo --foreground
```

`apt` resolves system-library dependencies; `dpkg -i` alone does not. Before
installing an upgrade, exit the old app via **Quit Echo Echo** (or `echo-echo quit`).
The launcher
normally detaches; `--foreground` helps diagnose startup. The default Whistle CPU
model and engine are installed with the package, with no first-run network download.
Settings and OS drivers are not changed by installation. Optional GPU runtime and
models download later only if a compatible NVIDIA GPU is detected and the user opts in. Test microphone, clipboard, tray, hotkeys, offline
launch, GPU failure/Whistle fallback and uninstall separately on each desktop.
Record revision, OS, display server, GPU/driver and results; a headless container
build is not desktop compatibility certification. Revision `1.1.1-15` passed
install, offline CPU inference, Ctrl+Alt+V dictation, `toggle`, quit and removal in clean Ubuntu
22.04, 24.04 and 26.04 containers with a virtual X11 screen and simulated microphone. That is **not** a
real 22.04 or 24.04 desktop, Wayland or NVIDIA GPU test. See [install.md](install.md).
