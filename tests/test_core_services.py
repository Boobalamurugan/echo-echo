"""Hardware-free service contracts and failure recovery."""
from __future__ import annotations
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch
import numpy as np

from voice_assistant.core.audio_engine import AudioEngine, SoundSystemUnavailable
from voice_assistant.core.hardware_manager import HardwareManager
from voice_assistant.core.model_manager import ModelManager, ModelState, Cancelled
from voice_assistant.core.transcription_engine import WhisperBackend
from voice_assistant.config import ConfigManager
from voice_assistant.settings import Settings
from voice_assistant.platform.base import PlatformAdapter, Capabilities
from voice_assistant.platform.linux import LinuxAdapter
from voice_assistant.hotkeys import HotkeyManager


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.backend = Mock()
        self.backend.query_devices.return_value = [dict(name='Output', max_input_channels=0), dict(name='Mic', max_input_channels=1)]
        self.engine = AudioEngine(backend=self.backend, max_seconds=1)

    def test_start_stop_and_buffer_release(self):
        self.assertEqual(self.engine.list_devices(), [(1, 'Mic')])
        self.engine.device = 1
        self.engine.start()
        self.engine._callback(np.ones((400, 1), dtype=np.float32), 400, None, None)
        self.assertEqual(self.engine.level, 1)
        audio = self.engine.stop()
        self.assertEqual(audio.shape, (400,))
        self.assertFalse(self.engine.is_recording)
        self.assertEqual(self.engine._frames, [])
        self.backend.InputStream.return_value.close.assert_called_once()

    def test_sound_system_failure_is_explained_and_retried(self):
        import builtins
        real_import = builtins.__import__
        failure = None

        def fake_import(name, *args, **kwargs):
            if name == 'sounddevice':
                if failure:
                    raise failure
                return self.backend
            return real_import(name, *args, **kwargs)

        engine = AudioEngine()
        with patch('builtins.__import__', fake_import):
            for failure, text in ((RuntimeError('no server'), 'No sound system'), (OSError('no library'), 'libportaudio2')):
                with self.assertRaisesRegex(SoundSystemUnavailable, text):
                    engine.list_devices()
                with self.assertRaisesRegex(SoundSystemUnavailable, text):
                    engine.start()
                self.assertFalse(engine.is_recording)
            failure = None
            self.assertEqual(engine.list_devices(), [(1, 'Mic')])

    def test_cancel_releases_buffers_and_duplicate_start_rejected(self):
        self.engine.start()
        with self.assertRaises(RuntimeError):
            self.engine.start()
        self.engine.cancel()
        self.engine.cancel()
        self.assertFalse(self.engine.is_recording)
        self.assertEqual(self.engine._frames, [])

    def test_missing_microphone_and_start_failure_close(self):
        self.backend.InputStream.return_value.start.side_effect = OSError('gone')
        with self.assertRaisesRegex(RuntimeError, 'Microphone unavailable'):
            self.engine.start()
        self.backend.InputStream.return_value.close.assert_called_once()
        self.assertFalse(self.engine.is_recording)

    def test_disconnect_overflow_and_limit(self):
        self.engine.start()
        self.engine._finished()
        with self.assertRaisesRegex(RuntimeError, 'unexpectedly'):
            self.engine.stop()
        self.engine.start()
        self.engine._callback(np.zeros((16001, 1)), 16001, None, None)
        with self.assertRaisesRegex(RuntimeError, 'limit'):
            self.engine.stop()
        self.assertEqual(self.engine._frames, [])
        self.engine.start()
        self.engine._callback(np.zeros((400, 1)), 400, None, True)
        with self.assertRaisesRegex(RuntimeError, 'overflow'):
            self.engine.stop()

    def test_empty_audio(self):
        self.engine.start()
        with self.assertRaisesRegex(RuntimeError, 'Empty recording'):
            self.engine.stop()


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.backend = Mock()
        self.backend.installed_models.return_value = {'small': Path('small.pt'), 'base': Path('base.pt')}
        self.backend.load.side_effect = lambda *args: object()
        self.backend.transcribe.return_value = 'local text'
        self.torch = Mock()
        self.torch.cuda.is_available.return_value = False
        self.hardware = HardwareManager(self.torch)
        self.manager = ModelManager(self.backend, self.hardware)

    def test_no_duplicate_load_switch_unload(self):
        self.manager.load('small', 'cpu')
        first = self.manager._model
        self.manager.load('small', 'cpu')
        self.backend.load.assert_called_once()
        self.manager.load('base', 'cpu')
        self.assertIsNot(first, self.manager._model)
        self.assertEqual(self.manager.name, 'base')
        self.manager.unload()
        self.assertIsNone(self.manager._model)
        self.assertEqual(self.manager.state, ModelState.UNLOADED)

    def test_model_reference_gone_before_cache_release(self):
        import weakref
        class Model: pass
        self.backend.load.side_effect = lambda *args: Model()
        self.manager.load('small', 'cpu')
        reference = weakref.ref(self.manager._model)
        self.hardware.release_cache = lambda: self.assertIsNone(reference())
        self.manager.unload()

    def test_missing_model_preserves_active_model(self):
        self.manager.load('small', 'cpu')
        with self.assertRaisesRegex(RuntimeError, 'not installed'):
            self.manager.load('unknown', 'cpu')
        self.assertEqual(self.manager.name, 'small')
        self.assertEqual(self.manager.state, ModelState.READY)

    def test_cpu_auto_and_unavailable_gpu(self):
        self.assertEqual(self.hardware.select('auto'), 'cpu')
        with self.assertRaisesRegex(RuntimeError, 'GPU inference unavailable'):
            self.hardware.select('cuda')
        self.manager.load('small', 'cpu', fp16=True)
        self.assertFalse(self.manager.fp16)

    def test_saved_cuda_on_cpu_only_runtime_loads_cpu_with_notice(self):
        self.torch.version.cuda = None
        self.manager.load('small', 'cuda', fp16=True)
        self.assertEqual(self.manager.device, 'cpu')
        self.assertFalse(self.manager.fp16)
        self.assertIn('saved CUDA preference', self.hardware.selection_notice)
        self.backend.load.assert_called_once_with('small', 'cpu')
        self.manager.load('small', 'cpu')
        self.assertEqual(self.hardware.selection_notice, '')

    def test_gpu_failure_and_explicit_cpu_recovery(self):
        self.torch.cuda.is_available.return_value = True
        self.torch.cuda.device_count.return_value = 1
        self.torch.cuda.get_device_name.return_value = 'Test CUDA'
        self.torch.cuda.mem_get_info.return_value = (1024**3, 2 * 1024**3)
        self.assertEqual(self.hardware.select('auto'), 'cuda')
        self.backend.load.side_effect = RuntimeError('out of memory')
        with self.assertRaisesRegex(RuntimeError, 'Select Whistle'):
            self.manager.load('small', 'cuda')
        self.assertTrue(self.hardware.failed_gpu)
        self.assertEqual(self.hardware.select('auto'), 'cpu')
        with self.assertRaises(RuntimeError):
            self.manager.load('small', 'cuda')
        self.backend.load.side_effect = lambda *args: object()
        self.manager.load('small', 'cpu')
        self.assertEqual(self.manager.device, 'cpu')

    def test_inference_failure_recovery(self):
        self.manager.load('small', 'cpu')
        self.backend.transcribe.side_effect = RuntimeError('private payload')
        with self.assertRaisesRegex(RuntimeError, 'Local inference failed'):
            self.manager.transcribe(np.zeros(160))
        self.backend.transcribe.side_effect = None
        self.assertEqual(self.manager.transcribe(np.zeros(160)), 'local text')
        self.manager.unload()

    def test_busy_protects_inference_load_unload_and_cancel(self):
        self.manager.load('small', 'cpu')
        entered, release = Event(), Event()
        errors = []
        def transcribe(*args):
            entered.set()
            release.wait(3)
            return 'discard this'
        def run():
            try:
                self.manager.transcribe('audio')
            except Exception as exc:
                errors.append(exc)
        self.backend.transcribe.side_effect = transcribe
        thread = Thread(target=run)
        thread.start()
        self.assertTrue(entered.wait(2))
        try:
            for action in (self.manager.unload, lambda: self.manager.load('base', 'cpu'), lambda: self.manager.transcribe('audio')):
                with self.assertRaisesRegex(RuntimeError, 'busy'):
                    action()
            self.manager.cancel()
        finally:
            release.set()
            thread.join(3)
        self.assertIsInstance(errors[0], Cancelled)
        self.manager.unload()

    def test_offline_loader_never_downloads_missing_or_corrupt_weights(self):
        import sys
        fake = Mock()
        fake._MODELS = {'tiny': 'https://invalid/' + '0' * 64 + '/tiny.pt'}
        with TemporaryDirectory() as directory, patch.dict(sys.modules, {'whisper': fake}):
            backend = WhisperBackend(Path(directory))
            with self.assertRaisesRegex(RuntimeError, 'not installed'):
                backend.load('tiny', 'cpu')
            (Path(directory) / 'tiny.pt').write_bytes(b'corrupt')
            with self.assertRaisesRegex(RuntimeError, 'checksum'):
                backend.load('tiny', 'cpu')
            fake.load_model.assert_not_called()
            fake._download.assert_not_called()


class SettingsTests(unittest.TestCase):
    def test_invalid_types_and_migration(self):
        settings = Settings.from_dict({'sample_rate': 44100, 'device': 'gpu', 'theme': 42,
                                       'notifications': 'false', 'audio_output_dir': '../outside',
                                       'audio_retention_hours': -1, 'microphone_device': -2,
                                       'hotkey': '<alt>+v', 'future': True})
        self.assertEqual(settings.sample_rate, 16000)
        self.assertEqual(settings.device, 'cuda')
        self.assertEqual(settings.hotkey, '<alt>+v')
        self.assertEqual(settings.theme, 'dark')
        self.assertTrue(settings.notifications)
        self.assertEqual(settings.audio_output_dir, 'recordings')
        self.assertIsNone(settings.microphone_device)

    def test_atomic_failure_preserves_file(self):
        with TemporaryDirectory() as directory:
            config = ConfigManager(Path(directory) / 'config.json')
            config.save_settings(Settings(theme='dark'))
            with patch('voice_assistant.config.os.replace', side_effect=OSError('full')):
                with self.assertRaises(OSError):
                    config.save_settings(Settings(theme='light'))
            self.assertEqual(config.reload().theme, 'dark')
            self.assertEqual(len(list(Path(directory).iterdir())), 1)
            config.config_path.write_text('[]')
            self.assertEqual(config.reload(), Settings())
            config.config_path.write_text('{broken')
            self.assertEqual(config.reload(), Settings())


class PlatformTests(unittest.TestCase):
    def test_wayland_never_uses_x11(self):
        with patch.dict('os.environ', {'XDG_SESSION_TYPE': 'wayland', 'DISPLAY': ':0'}):
            adapter = LinuxAdapter()
            self.assertFalse(adapter.capabilities.global_hotkeys)
            self.assertFalse(adapter.insert_text(123))
            self.assertIsNone(adapter.capture_target())
            with self.assertRaises(RuntimeError):
                adapter.register_hotkey('<ctrl>+<alt>+v', lambda: None)

    def test_x11_insertion_requires_same_target_and_no_modifiers(self):
        with patch.dict('os.environ', {'XDG_SESSION_TYPE': 'x11', 'DISPLAY': ':99'}, clear=True):
            adapter = LinuxAdapter()
            display = Mock()
            display.get_input_focus.return_value.focus.id = 42
            display.screen.return_value.root.query_pointer.return_value.mask = 0
            display.keysym_to_keycode.side_effect = lambda key: 37 if key == 65507 else 55
            with patch('Xlib.display.Display', return_value=display), patch('Xlib.ext.xtest.fake_input') as send:
                self.assertEqual(adapter.capture_target(), 42)
                self.assertFalse(adapter.insert_text(43))
                send.assert_not_called()
                self.assertTrue(adapter.insert_text(42))
                self.assertEqual(send.call_count, 4)
                send.reset_mock()
                display.screen.return_value.root.query_pointer.return_value.mask = 4
                self.assertFalse(adapter.insert_text(42))
                send.assert_not_called()
                display.ungrab_server.assert_called()
                display.close.assert_called()

    def test_unimplemented_platform_fails_explicitly(self):
        adapter = PlatformAdapter()
        with self.assertRaises(NotImplementedError):
            adapter.register_hotkey('b', lambda: None)
        with self.assertRaises(NotImplementedError):
            adapter.set_autostart(True)
        self.assertFalse(adapter.insert_text(None))

    def test_registration_failure_keeps_previous_shortcut(self):
        platform = Mock()
        platform.capabilities = Capabilities(global_hotkeys=True, safe_hotkey_changes=True)
        manager = HotkeyManager(platform=platform)
        self.assertTrue(manager.start())
        previous = manager._listener
        platform.register_hotkey.side_effect = RuntimeError('conflict')
        with self.assertRaisesRegex(RuntimeError, 'conflict'):
            manager.replace('<alt>+v')
        self.assertIs(manager._listener, previous)
        self.assertEqual(manager.registered_shortcut, '<ctrl>+<alt>+v')
        platform.unregister_hotkey.assert_not_called()
        manager.stop()
        self.assertEqual(manager.registered_shortcut, '')

    def test_unsafe_shortcut_changes_disabled(self):
        manager = HotkeyManager(platform=PlatformAdapter())
        self.assertFalse(manager.start())
        with self.assertRaisesRegex(RuntimeError, 'disabled'):
            manager.replace('<alt>+v')
