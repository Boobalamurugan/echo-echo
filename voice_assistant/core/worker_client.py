"""One persistent subprocess per loaded model, with bounded waits and IPC."""
from pathlib import Path
import json
import os
from queue import Queue, Empty
import subprocess
import sys
from threading import Thread


def child_environment():
    env = os.environ.copy()
    for key in ('PYTHONHOME', 'PYTHONPATH', 'LD_PRELOAD'):
        env.pop(key, None)
    if getattr(sys, 'frozen', False):
        original = env.pop('LD_LIBRARY_PATH_ORIG', None)
        if original:
            env['LD_LIBRARY_PATH'] = original
        else:
            env.pop('LD_LIBRARY_PATH', None)
        env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    env['PYTHONNOUSERSITE'] = '1'
    return env


class InferenceProcess:
    def __init__(self, python=None):
        script = str(Path(__file__).with_name('inference_worker.py'))
        if python is not None:
            command = [str(python), '-I', script]
        elif getattr(sys, 'frozen', False):
            command = [sys.executable, '--speech-worker']
        else:
            command = [sys.executable, '-I', script]
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, env=child_environment())
        self._responses = Queue()
        self._reader = Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        try:
            while True:
                line = self._process.stdout.readline(1024 * 1024 + 1)
                if not line or len(line) > 1024 * 1024:
                    break
                self._responses.put(json.loads(line))
        except (OSError, ValueError):
            pass
        finally:
            self._responses.put(None)

    def request(self, operation, *, audio=None, timeout=180, **params):
        payload = b''
        if audio is not None:
            import numpy as np
            from voice_assistant.core.inference_worker import MAX_AUDIO_BYTES
            samples = np.asarray(audio, dtype='<f4')
            if samples.ndim != 1 or not 0 < samples.nbytes <= MAX_AUDIO_BYTES:
                raise ValueError('Audio must be mono PCM and at most one hour long.')
            payload = samples.tobytes()
            params['bytes'] = len(payload)
        header = json.dumps(dict(operation=operation, **params)).encode() + b'\n'
        # Writes can block if a native worker hangs. Keep them under the same timeout.
        def send():
            try:
                self._process.stdin.write(header)
                if payload:
                    self._process.stdin.write(payload)
                self._process.stdin.flush()
            except (OSError, ValueError):
                self._responses.put(None)
        writer = Thread(target=send, daemon=True)
        writer.start()
        try:
            response = self._responses.get(timeout=timeout)
            if response is None or not response.get('ok'):
                raise RuntimeError('Inference worker stopped or failed. Reload the model.')
            return response.get('result')
        except Empty:
            self.cancel()
            raise RuntimeError('Inference worker timed out. Reload the model.') from None
        except RuntimeError:
            self.cancel()
            raise
        except (OSError, ValueError):
            self.cancel()
            raise RuntimeError('Inference worker communication failed. Reload the model.') from None
        finally:
            if writer.is_alive() or self._process.poll() is not None:
                self.cancel()
            writer.join(timeout=1)

    def transcribe(self, audio, fp16, language):
        return self.request('transcribe', audio=audio, fp16=fp16, language=language, timeout=1200)

    def cancel(self):
        if self._process.poll() is None:
            try:
                self._process.kill()
            except ProcessLookupError:
                pass

    def close(self):
        self.cancel()
        self._process.wait(timeout=5)
        self._reader.join(timeout=1)
        self._process.stdin.close()
        self._process.stdout.close()
