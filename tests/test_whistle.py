"""Whistle's offline/explicit-download contract and CPU selection."""
import hashlib
import io
import tempfile
from zipfile import ZipFile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from voice_assistant.core.hardware_manager import HardwareInfo, HardwareManager
from voice_assistant.core.whistle_backend import WhistleBackend
from voice_assistant.settings import Settings


class WhistleTests(unittest.TestCase):
    def test_reuses_needle_playground_model_cache(self):
        from needle.agent import fetch
        with tempfile.TemporaryDirectory() as tmp, patch.object(fetch, 'cache_dir', return_value=tmp):
            path = Path(tmp) / 'whistle.cact'
            path.write_bytes(b'cached weights')
            backend = WhistleBackend()
            self.assertEqual(backend.installed_models(), {'whistle': path})

    def test_bundled_model_works_without_user_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundled = Path(tmp) / 'bundled.cact'
            bundled.write_bytes(b'good')
            with patch('voice_assistant.core.whistle_backend.BUNDLED_MODEL', bundled), \
                 patch('voice_assistant.core.whistle_backend.SHA256', hashlib.sha256(b'good').hexdigest()):
                backend = WhistleBackend(Path(tmp) / 'empty-cache')
                self.assertEqual(backend.installed_models(), {'whistle': bundled})
                with patch('voice_assistant.core.worker_client.InferenceProcess') as worker, \
                     patch('needle.agent.fetch.lib_name', return_value='libneedle.so'), \
                     patch('needle.__file__', str(Path(tmp) / 'needle/__init__.py')):
                    engine = Path(tmp) / 'needle/libneedle3.so'
                    engine.parent.mkdir()
                    engine.write_bytes(b'engine')
                    backend.load('whistle', 'cpu')
                    self.assertEqual(worker.return_value.request.call_args.kwargs['path'], str(bundled))
                    self.assertEqual(worker.return_value.request.call_args.kwargs['runtime'], str(engine))

    def test_cpu_only_and_config(self):
        self.assertEqual(Settings.from_dict({'backend': 'whistle'}).backend, 'whistle')
        hardware = HardwareManager(backend='whistle')
        self.assertEqual(hardware.select('auto'), 'cpu')
        with self.assertRaisesRegex(RuntimeError, 'CPU inference only'):
            hardware.select('cuda')

    def test_transcribe_uses_samples_and_supported_language(self):
        backend = WhistleBackend()
        model = Mock()
        model.transcribe.return_value = 'hello'
        audio = object()
        self.assertEqual(backend.transcribe(model, audio, False, 'en'), 'hello')
        model.transcribe.assert_called_with(audio, False, 'en')
        backend.transcribe(model, audio, False, 'auto')
        model.transcribe.assert_called_with(audio, False, 'auto')

    def test_download_verifies_before_replacing_existing_model(self):
        class Response:
            headers = {'Content-Length': '4'}
            def __init__(self):
                self.remaining = [b'good', b'']
            def __enter__(self):
                return self
            def __exit__(self, *_):
                pass
            def read(self, _):
                return self.remaining.pop(0)

        with tempfile.TemporaryDirectory() as tmp:
            backend = WhistleBackend(Path(tmp))
            target = Path(tmp) / 'whistle.cact'
            target.write_bytes(b'old')
            with patch('voice_assistant.core.whistle_backend.urlopen', return_value=Response()), \
                 patch('voice_assistant.core.whistle_backend.SHA256', hashlib.sha256(b'good').hexdigest()), \
                 patch.object(backend, '_download_engine') as engine_download:
                backend.download('whistle', Mock(), Event())
                engine_download.assert_called_once()
            self.assertEqual(target.read_bytes(), b'good')
            with patch('voice_assistant.core.whistle_backend.urlopen', return_value=Response()):
                with self.assertRaisesRegex(RuntimeError, 'checksum mismatch'):
                    backend.download('whistle', Mock(), Event())
            self.assertEqual(target.read_bytes(), b'good')
            self.assertFalse((Path(tmp) / '.whistle.download').exists())

    def test_runtime_download_verifies_wheel_and_library(self):
        wheel = io.BytesIO()
        with ZipFile(wheel, 'w') as archive:
            archive.writestr('needle/libneedle3.so', b'engine')
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *_): self.close()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'libneedle.so'
            with patch('voice_assistant.core.whistle_backend.urlopen', side_effect=lambda *_a, **_kw: Response(wheel.getvalue())), \
                 patch('voice_assistant.core.whistle_backend.WHEEL_SHA256', hashlib.sha256(wheel.getvalue()).hexdigest()), \
                 patch('voice_assistant.core.whistle_backend.ENGINE_SHA256', hashlib.sha256(b'engine').hexdigest()):
                WhistleBackend._download_engine(target, Event())
            self.assertEqual(target.read_bytes(), b'engine')
            with patch('voice_assistant.core.whistle_backend.urlopen', side_effect=lambda *_a, **_kw: Response(b'corrupt')):
                with self.assertRaisesRegex(RuntimeError, 'checksum mismatch'):
                    WhistleBackend._download_engine(target, Event())
            self.assertEqual(target.read_bytes(), b'engine')

    def test_load_rejects_bad_weights_without_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = WhistleBackend(Path(tmp))
            (Path(tmp) / 'whistle.cact').write_bytes(b'bad')
            with self.assertRaisesRegex(RuntimeError, 'checksum mismatch'):
                backend.load('whistle', 'cpu')
            with self.assertRaisesRegex(ValueError, 'CPU inference only'):
                backend.load('whistle', 'cuda')
