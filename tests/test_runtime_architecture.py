"""Lean desktop, verified opt-in runtime and persistent IPC without real downloads."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch

from voice_assistant.core.gpu_runtime import GpuRuntime, NvidiaDevice
from voice_assistant.core.worker_client import InferenceProcess


class LeanEntryPointTests(unittest.TestCase):
    def test_command_does_not_import_gui_controller_or_inference(self):
        code = '''
import sys
from unittest.mock import patch
from voice_assistant.main import main
sys.argv = ['echo-echo', 'show']
with patch('voice_assistant.main.send_command', return_value=(True, 'ok')):
    assert main() == 0
for name in ('voice_assistant.controller', 'PySide6.QtWidgets', 'torch',
             'whisper', 'faster_whisper', 'numpy', 'needle'):
    assert name not in sys.modules, name
'''
        subprocess.run([sys.executable, '-c', code], check=True, capture_output=True, timeout=10)

    def test_backend_inventory_has_no_heavy_imports(self):
        code = '''
import sys
from voice_assistant.core.backend_registry import BACKENDS, installed_models
assert set(BACKENDS) == {'whistle', 'whisper'}
installed_models()
for name in ('torch', 'whisper', 'faster_whisper', 'ctranslate2'):
    assert name not in sys.modules, name
'''
        subprocess.run([sys.executable, '-c', code], check=True, capture_output=True, timeout=10)


class GpuRuntimeTests(unittest.TestCase):
    def test_manifest_requires_current_lock_and_safe_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = GpuRuntime(directory)
            python = Path(directory) / 'gpu-test/bin/python'
            python.parent.mkdir(parents=True)
            python.touch()
            manifest = Path(directory) / 'gpu.json'
            manifest.write_text(json.dumps({'directory': 'gpu-test', 'fingerprint': runtime._fingerprint()}))
            self.assertEqual(runtime.python(), python)
            for value in ({'directory': '../gpu-test', 'fingerprint': runtime._fingerprint()},
                          {'directory': 'gpu-test', 'fingerprint': 'outdated'}, []):
                manifest.write_text(json.dumps(value))
                self.assertIsNone(runtime.python())

    def test_unsupported_gpu_cannot_download(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('voice_assistant.core.gpu_runtime.detect_nvidia', return_value=NvidiaDevice('old GPU', 4, 3, 550, 6.1)), \
             patch('voice_assistant.core.gpu_runtime.urlopen') as download:
            with self.assertRaisesRegex(RuntimeError, 'driver 580'):
                GpuRuntime(directory).install(Mock(), Event())
            download.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_driver_detection_does_not_initialize_torch(self):
        from voice_assistant.core.gpu_runtime import detect_nvidia
        with patch('voice_assistant.core.gpu_runtime.platform.system', return_value='Linux'), \
             patch('voice_assistant.core.gpu_runtime.platform.machine', return_value='x86_64'), \
             patch('voice_assistant.core.gpu_runtime.subprocess.run', return_value=Mock(stdout='NVIDIA Test, 4096, 3072, 580.178.04, 8.6\n')):
            gpu = detect_nvidia()
            self.assertEqual((gpu.total_gb, gpu.free_gb), (4, 3))
            self.assertTrue(gpu.supported)

    @staticmethod
    def archive():
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode='w:gz') as tar:
            member = tarfile.TarInfo('uv-x86_64-unknown-linux-gnu/uv')
            member.size = 4
            tar.addfile(member, io.BytesIO(b'fake'))
        return stream.getvalue()

    def run_install(self, root, *, fail_probe=False, cancel_at_probe=False, bad_hash=False):
        data = self.archive()
        response = io.BytesIO(data)
        response.headers = {'Content-Length': str(len(data))}
        runtime, cancel, commands = GpuRuntime(root), Event(), []
        def execute(command, env, event, probe=False):
            commands.append((command, env))
            if command[1] == 'venv':
                python = command[-1] / 'bin/python'
                python.parent.mkdir()
                python.touch()
            if probe:
                if fail_probe:
                    raise RuntimeError('incompatible GPU')
                if cancel_at_probe:
                    cancel.set()
        with patch('voice_assistant.core.gpu_runtime.detect_nvidia', return_value=NvidiaDevice('GPU', 8, 6, 580, 8.6)), \
             patch('voice_assistant.core.gpu_runtime.urlopen', return_value=response), \
             patch('voice_assistant.core.gpu_runtime.UV_SHA256', 'bad' if bad_hash else hashlib.sha256(data).hexdigest()), \
             patch.object(runtime, '_run', side_effect=execute):
            runtime.install(Mock(), cancel)
        return runtime, commands

    def test_success_publishes_after_probe_and_sanitizes_environment(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'UV_INDEX_URL': 'https://invalid.test', 'VIRTUAL_ENV': '/bad'}):
            runtime, commands = self.run_install(directory)
            self.assertIsNotNone(runtime.python())
            self.assertEqual(len(commands), 4)
            self.assertIn('--require-hashes', commands[2][0])
            self.assertNotIn('UV_INDEX_URL', commands[0][1])
            self.assertNotIn('VIRTUAL_ENV', commands[0][1])
            self.assertFalse(any(Path(directory).glob('.bootstrap-*')))

    def test_failure_cancel_and_bad_hash_preserve_previous_manifest(self):
        for options in ({'fail_probe': True}, {'cancel_at_probe': True}, {'bad_hash': True}):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as directory:
                manifest = Path(directory) / 'gpu.json'
                manifest.write_text('previous version')
                with self.assertRaises(RuntimeError):
                    self.run_install(directory, **options)
                self.assertEqual(manifest.read_text(), 'previous version')
                self.assertCountEqual(Path(directory).iterdir(), [manifest, Path(directory) / '.install.lock'])

    def test_cancel_terminates_installer_subprocess(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime, cancel = GpuRuntime(directory), Event()
            timer = Thread(target=lambda: (time.sleep(.1), cancel.set()))
            timer.start()
            start = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                runtime._run([sys.executable, '-c', 'import time; time.sleep(30)'], os.environ.copy(), cancel)
            timer.join()
            self.assertLess(time.monotonic() - start, 5)


class InferenceProcessTests(unittest.TestCase):
    def test_real_protocol_failure_is_bounded_and_worker_is_reaped(self):
        model = InferenceProcess()
        with self.assertRaisesRegex(RuntimeError, 'worker stopped or failed'):
            model.request('unknown', timeout=5)
        model.close()
        self.assertIsNotNone(model._process.poll())
        self.assertFalse(model._reader.is_alive())

    def test_persistent_process_carries_float32_audio_and_cancel_kills_it(self):
        # A real child speaks the protocol without importing any speech library.
        script = '''
import json, sys
source = sys.stdin.buffer
while True:
    line = source.readline()
    if not line: break
    request = json.loads(line)
    size = request.get('bytes', 0)
    if size:
        assert len(source.read(size)) == size
    print(json.dumps({'ok': True, 'result': str(size)}), flush=True)
'''
        popen = subprocess.Popen
        def fake_command(command, **options):
            return popen([sys.executable, '-u', '-c', script], **options)
        with patch('voice_assistant.core.worker_client.subprocess.Popen', side_effect=fake_command):
            model = InferenceProcess()
        try:
            import numpy as np
            self.assertEqual(model.request('load'), '0')
            pid = model._process.pid
            for _ in range(2):
                self.assertEqual(model.transcribe(np.zeros(1600), False, 'en'), '6400')
                self.assertEqual(model._process.pid, pid)
            with self.assertRaisesRegex(ValueError, 'mono PCM'):
                model.transcribe(np.zeros((5, 2)), False, 'en')
            model.cancel()
        finally:
            model.close()
        self.assertIsNotNone(model._process.poll())

    def test_hung_worker_times_out(self):
        popen = subprocess.Popen
        with patch('voice_assistant.core.worker_client.subprocess.Popen',
                   side_effect=lambda command, **options: popen([sys.executable, '-c', 'import time; time.sleep(30)'], **options)):
            model = InferenceProcess()
        try:
            with self.assertRaisesRegex(RuntimeError, 'timed out'):
                model.request('load', timeout=.1)
        finally:
            model.close()


if __name__ == '__main__':
    unittest.main()
