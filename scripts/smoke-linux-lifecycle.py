"""Real process lifecycle smoke, isolated from user settings, IPC and model cache.

Uses offscreen Qt, enumerates devices but never opens the microphone. Not a
substitute for live desktop testing or clean package install/removal.
"""
import argparse
import os
import json
from pathlib import Path
import subprocess
import tempfile
import time


def run(executable, model_cache=None):
    executable = str(executable.resolve())
    with tempfile.TemporaryDirectory(prefix='echo-smoke-') as directory:
        root = Path(directory)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen',
                   QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu', TMPDIR=directory, HOME=directory)
        for kind in ('CONFIG', 'DATA', 'STATE', 'CACHE'):
            env['XDG_' + kind + '_HOME'] = str(root / kind.lower())
        # Never provision models over the network during a packaging smoke test.
        config = root / 'config/echo'
        config.mkdir(parents=True)
        (config / 'config.json').write_text(json.dumps({'backend': 'whistle', 'model_name': 'whistle',
                                                       'initial_model_setup_pending': False}))
        expected = 'Whisper model ready.'
        if model_cache:
            checkpoint = model_cache.resolve() / 'base.pt'
            if not checkpoint.is_file():
                raise RuntimeError('Migration smoke requires a verified local base.pt')
            cache = root / 'cache/whisper'
            cache.mkdir(parents=True)
            (cache / 'base.pt').symlink_to(checkpoint)
            (config / 'config.json').write_text(json.dumps({'model_name': 'base', 'device': 'cuda', 'dtype': 'fp16'}))
            expected = 'GPU inference unavailable'
        with (root / 'process.log').open('w') as log:
            app = subprocess.Popen([executable], cwd=directory, env=env, stdout=log, stderr=log)
            try:
                for _ in range(300):
                    logfile = root / 'state/echo/logs/voice_assistant.log'
                    if logfile.exists() and expected in logfile.read_text():
                        break
                    if app.poll() is not None:
                        raise RuntimeError('Primary process exited during first launch')
                    time.sleep(.1)
                else:
                    raise RuntimeError('First-launch setup timed out')
                for arguments in ([], ['show'], ['quit']):
                    result = subprocess.run([executable, *arguments], cwd=directory, env=env,
                                            text=True, capture_output=True, timeout=20)
                    if result.returncode:
                        raise RuntimeError(f'{arguments} failed: {result.stderr}')
                    if arguments and result.stdout.strip() != 'ok':
                        raise RuntimeError(f'{arguments} was not acknowledged')
                if app.wait(20) != 0:
                    raise RuntimeError('Primary process did not exit cleanly')
                if not (root / 'config/echo/config.json').exists():
                    raise RuntimeError('Fresh preferences not written')
                print('PASS: ' + ('saved CUDA preference → optional runtime required, ' if model_cache else 'bundled CPU model ready offline, ') + 'second launch, show, quit, orderly exit, preferences')
            except Exception:
                print((root / 'process.log').read_text())
                raise
            finally:
                if app.poll() is None:
                    app.terminate()
                    try:
                        app.wait(10)
                    except subprocess.TimeoutExpired:
                        app.kill()
                        app.wait(5)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('executable', type=Path)
    parser.add_argument("--model-cache", type=Path)
    options = parser.parse_args()
    run(options.executable, options.model_cache)
