"""Opt-in Linux NVIDIA runtime: never imported into the desktop process.

Bootstrap uv is pinned and hash checked. uv manages a separate CPython and syncs
hash-locked dependencies into a staging environment. Publish only after a real
CUDA probe; failed/cancelled installs cannot replace the working environment.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import tarfile
import tempfile
import time
from urllib.request import urlopen

from voice_assistant.core.worker_client import child_environment

UV_VERSION = '0.9.5'
UV_SHA256 = '2cf10babba653310606f8b49876cfb679928669e7ddaa1fb41fb00ce73e64f66'
UV_URL = f'https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/uv-x86_64-unknown-linux-gnu.tar.gz'
PYTHON_VERSION = '3.11.13'
RESOURCES = Path(__file__).parent.parent / 'runtime'


@dataclass(frozen=True)
class NvidiaDevice:
    name: str
    total_gb: float
    free_gb: float
    driver: int
    capability: float

    @property
    def supported(self):
        # The pinned torch 2.13 runtime uses CUDA 13; be conservative about drivers/SMs.
        return self.driver >= 580 and self.capability >= 7.5


def detect_nvidia():
    """Inventory only. No torch import, CUDA initialization, network, or package install."""
    if platform.system() != 'Linux' or platform.machine() != 'x86_64':
        return None
    try:
        result = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,memory.free,driver_version,compute_cap',
                                 '--format=csv,noheader,nounits', '--id=0'], capture_output=True, text=True,
                                timeout=3, check=True, env=child_environment())
        name, total, free, driver, capability = result.stdout.strip().splitlines()[0].split(',')
        return NvidiaDevice(name.strip(), float(total) / 1024, float(free) / 1024,
                            int(driver.strip().split('.')[0]), float(capability))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


class GpuRuntime:
    def __init__(self, root=None):
        self.root = Path(root) if root else Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'echo/runtimes'

    def _fingerprint(self):
        digest = hashlib.sha256(PYTHON_VERSION.encode())
        for name in ('gpu-requirements.lock', 'gpu-build-requirements.lock'):
            digest.update((RESOURCES / name).read_bytes())
        return digest.hexdigest()

    def python(self):
        try:
            manifest = json.loads((self.root / 'gpu.json').read_text())
            directory = manifest['directory']
            if not isinstance(directory, str) or not directory.startswith('gpu-') or Path(directory).name != directory:
                return None
            path = self.root / directory / 'bin/python'
            if manifest['fingerprint'] == self._fingerprint() and path.is_file():
                return path
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    @staticmethod
    def _check_cancel(cancel):
        if cancel.is_set():
            raise RuntimeError('GPU setup cancelled. Existing runtime was preserved.')

    def install(self, progress, cancel):
        gpu = detect_nvidia()
        if gpu is None or not gpu.supported:
            raise RuntimeError('GPU setup requires Linux amd64, NVIDIA compute capability 7.5+ and driver 580+. Use Whistle on CPU.')
        self._check_cancel(cancel)
        if self.python():
            return self.python()
        self.root.mkdir(parents=True, exist_ok=True)
        # Cross-process exclusion; flock is released even on a crash.
        import fcntl
        with (self.root / '.install.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('GPU setup is already running.') from None
            return self._install(progress, cancel)

    def _install(self, progress, cancel):
        stage = Path(tempfile.mkdtemp(prefix='gpu-', dir=self.root))
        published = False
        try:
            # Keep this directory in place: virtual environments contain absolute paths.
            with tempfile.TemporaryDirectory(prefix='.bootstrap-', dir=self.root) as tmp:
                tmp = Path(tmp)
                archive = tmp / 'uv.tar.gz'
                with urlopen(UV_URL, timeout=30) as response, archive.open('wb') as output:
                    total = int(response.headers.get('Content-Length', 0))
                    received, digest = 0, hashlib.sha256()
                    while True:
                        self._check_cancel(cancel)
                        block = response.read(1024 * 256)
                        if not block:
                            break
                        received += len(block)
                        if received > 100 * 1024 * 1024:
                            raise RuntimeError('Invalid GPU bootstrap archive size.')
                        digest.update(block)
                        output.write(block)
                        progress(received, total)
                if digest.hexdigest() != UV_SHA256:
                    raise RuntimeError('GPU bootstrap checksum mismatch.')
                uv = tmp / 'uv'
                with tarfile.open(archive) as tar:
                    member = tar.getmember('uv-x86_64-unknown-linux-gnu/uv')
                    if not member.isfile() or member.size > 150 * 1024 * 1024:
                        raise RuntimeError('Invalid GPU bootstrap executable.')
                    with tar.extractfile(member) as source, uv.open('wb') as target:
                        shutil.copyfileobj(source, target)
                uv.chmod(0o700)
                env = child_environment()
                # Do not inherit developer index overrides, active venvs or uv configuration.
                for key in list(env):
                    if key.startswith(('UV_', 'PIP_')) or key == 'VIRTUAL_ENV':
                        env.pop(key)
                env.update(UV_PYTHON_INSTALL_DIR=str(self.root / 'python'), UV_CACHE_DIR=str(tmp / 'cache'),
                           UV_NO_CONFIG='1', UV_PYTHON_DOWNLOADS='automatic')
                progress(0, 0)
                self._run([uv, 'venv', '--python', PYTHON_VERSION, '--managed-python', stage], env, cancel)
                python = stage / 'bin/python'
                self._run([uv, 'pip', 'install', '--python', python, '--require-hashes', '--only-binary', ':all:',
                           '-r', RESOURCES / 'gpu-build-requirements.lock'], env, cancel)
                self._run([uv, 'pip', 'sync', '--python', python, '--require-hashes', '--no-build-isolation',
                           RESOURCES / 'gpu-requirements.lock'], env, cancel)
                script = Path(__file__).with_name('inference_worker.py')
                self._run([python, '-I', script], env, cancel, probe=True)
            self._check_cancel(cancel)
            manifest = stage / 'ready.json'
            manifest.write_text(json.dumps({'directory': stage.name, 'fingerprint': self._fingerprint()}))
            os.replace(manifest, self.root / 'gpu.json')
            published = True
            return self.python()
        finally:
            if not published:
                shutil.rmtree(stage, ignore_errors=True)

    def _run(self, command, env, cancel, probe=False):
        # A bounded file avoids pipe deadlocks and unbounded log accumulation in RAM.
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen([str(arg) for arg in command], env=env, stdin=subprocess.PIPE if probe else subprocess.DEVNULL,
                                       stdout=log, stderr=log, start_new_session=True)
            try:
                if probe:
                    process.stdin.write(b'{"operation":"probe"}\n')
                    process.stdin.close()
                deadline = time.monotonic() + (180 if probe else 3600)
                while process.poll() is None:
                    self._check_cancel(cancel)
                    if time.monotonic() > deadline:
                        raise RuntimeError('GPU setup timed out. Retry in Models.')
                    cancel.wait(.1)
                if process.returncode:
                    raise RuntimeError('GPU setup failed. Check internet access, disk space and NVIDIA driver, then retry in Models.')
                if probe:
                    log.seek(0)
                    # Worker may emit diagnostics on stderr; require an explicit successful response.
                    if not any(line.startswith(b'{"ok": true,') for line in log):
                        raise RuntimeError('GPU runtime validation failed. Use Whistle or update your NVIDIA driver.')
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
