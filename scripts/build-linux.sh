#!/usr/bin/env bash
# Build on Ubuntu 22.04 amd64 for the oldest supported glibc baseline.
# Never freeze the developer environment. GPU inference is installed separately.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Linux && "$(uname -m)" == x86_64 ]] || { echo 'Requires Linux amd64'; exit 1; }
source /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 22.04 ]] || { echo "Build on Ubuntu 22.04 amd64 for a single 22.04–26.04 candidate; newer builds cannot run on older glibc."; exit 1; }
command -v uv >/dev/null
command -v dpkg-deb >/dev/null
export SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"
uv venv --allow-existing --python 3.11.13 build/linux-venv-2204
BUILD_PYTHON=build/linux-venv-2204/bin/python
uv pip sync --python "$BUILD_PYTHON" --require-hashes packaging/linux/requirements.lock
"$BUILD_PYTHON" -c 'import importlib.util; assert all(importlib.util.find_spec(n) is None for n in ("torch", "faster_whisper", "ctranslate2")), "Heavy inference dependency leaked into CPU build"'
if [[ -d tests ]]; then
  QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu \
    "$BUILD_PYTHON" -m unittest discover -s tests -v
else
  echo 'Local tests/ directory is absent; skipping unit tests (run them before release).' >&2
fi
# Fail the candidate build if either pinned CPU asset is unavailable or has changed.
rm -rf build/cpu-assets
"$BUILD_PYTHON" scripts/stage-cpu-assets.py
# Never self-test or package a stale result if collection fails on this run.
rm -rf dist/echo-echo
"$BUILD_PYTHON" -m PyInstaller --noconfirm --clean packaging/echo-echo.spec
test -f build/echo-echo/COLLECT-00.toc
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu dist/echo-echo/echo-echo --self-test
"$BUILD_PYTHON" scripts/smoke-linux-lifecycle.py dist/echo-echo/echo-echo
"$BUILD_PYTHON" scripts/package-deb.py
