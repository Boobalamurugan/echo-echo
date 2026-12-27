"""Exercise real Qt worker delivery with fake inference and hardware."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from threading import Event, get_ident
from unittest.mock import Mock, patch
import unittest
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from voice_assistant.speech.whisper_engine import WhisperEngine
from voice_assistant.core.model_manager import ModelManager, ModelState
from voice_assistant.core.hardware_manager import HardwareManager

APP = QApplication.instance() or QApplication([])


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.backend = Mock()
        self.backend.installed_models.return_value = {'small': 'small.pt'}
        self.backend.load.return_value = object()
        self.backend.transcribe.return_value = 'local result'
        torch = Mock()
        torch.cuda.is_available.return_value = False
        self.manager = ModelManager(self.backend, HardwareManager(torch))
        self.engine = WhisperEngine(manager=self.manager)
        self.errors, self.results = [], []
        self.engine.transcription_error.connect(self.errors.append)
        self.engine.transcription_complete.connect(self.results.append)

    def wait_for(self, condition):
        for _ in range(500):
            if condition():
                return
            QTest.qWait(10)
        self.fail('Worker did not finish within 5 seconds')

    def tearDown(self):
        self.engine._pool.waitForDone(5000)
        APP.processEvents()
        self.engine.deleteLater()

    def load(self):
        self.engine.load_model('small', 'cpu', False)
        self.wait_for(lambda: not self.engine._busy)
        self.assertTrue(self.engine.is_loaded)

    def test_auto_uses_installed_whisper_gpu(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        from voice_assistant.core.transcription_engine import WhisperBackend
        info = HardwareInfo('CPU', 8, 8.0, ('NVIDIA',), True, 4.0, 3.5, 16.0)
        ready, failed = [], []
        self.engine.model_loaded.connect(lambda: ready.append(True))
        self.engine.model_load_error.connect(failed.append)
        with patch.object(HardwareManager, 'detect', return_value=info), \
             patch.object(WhisperBackend, 'installed_models', return_value={'base': 'base.pt'}), \
             patch.object(WhisperBackend, 'load', return_value=object()) as load:
            self.engine.load_model('auto', 'auto', False, backend='auto')
            self.wait_for(lambda: bool(ready or failed))
        self.assertFalse(failed)
        self.assertEqual(load.call_args.args, ('base', 'cuda'))
        self.assertEqual(self.engine.device, 'cuda')

    def test_startup_loads_saved_small_on_compatible_gpu(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        from voice_assistant.core.transcription_engine import WhisperBackend
        info = HardwareInfo('CPU', 8, 8.0, ('NVIDIA',), True, 4.0, 3.6, 16.0)
        ready, errors = [], []
        self.engine.model_loaded.connect(lambda: ready.append(True))
        self.engine.model_load_error.connect(errors.append)
        with patch.object(HardwareManager, 'detect', return_value=info), \
             patch.object(WhisperBackend, 'installed_models', return_value={'small': 'small.pt'}), \
             patch.object(WhisperBackend, 'load', return_value=object()) as load, \
             patch.object(WhisperEngine, 'installed_models', return_value={
                 'whisper': {'small': 'small.pt'}, 'whistle': {'whistle': 'bundled.cact'}}):
            self.engine.load_model('small', 'auto', False, backend='whisper', startup=True)
            self.wait_for(lambda: bool(ready or errors))
        self.assertFalse(errors)
        load.assert_called_once_with('small', 'cuda')
        self.assertEqual((self.engine.model_name, self.engine.device), ('small', 'cuda'))

    def test_startup_recovers_when_gpu_model_fails_to_load(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        from voice_assistant.core.transcription_engine import WhisperBackend
        from voice_assistant.core.whistle_backend import WhistleBackend
        info = HardwareInfo('CPU', 8, 8.0, ('NVIDIA',), True, 4.0, 3.6, 16.0)
        ready, errors = [], []
        self.engine.model_loaded.connect(lambda: ready.append(True))
        self.engine.model_load_error.connect(errors.append)
        with patch.object(HardwareManager, 'detect', return_value=info), \
             patch.object(WhisperBackend, 'installed_models', return_value={'small': 'small.pt'}), \
             patch.object(WhisperBackend, 'load', side_effect=RuntimeError('GPU unavailable')), \
             patch.object(WhistleBackend, 'installed_models', return_value={'whistle': 'bundled.cact'}), \
             patch.object(WhistleBackend, 'load', return_value=object()) as load, \
             patch.object(WhisperEngine, 'installed_models', return_value={
                 'whisper': {'small': 'small.pt'}, 'whistle': {'whistle': 'bundled.cact'}}):
            self.engine.load_model('small', 'auto', False, backend='whisper', startup=True)
            self.wait_for(lambda: bool(ready or errors))
        self.assertFalse(errors)
        load.assert_called_once_with('whistle', 'cpu')
        self.assertEqual((self.engine.model_name, self.engine.device), ('whistle', 'cpu'))

    def test_startup_recovers_to_bundled_cpu_model_without_download(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        from voice_assistant.core.whistle_backend import WhistleBackend
        info = HardwareInfo('CPU', 4, 4.0, (), False)
        ready, errors = [], []
        self.engine.model_loaded.connect(lambda: ready.append(True))
        self.engine.model_load_error.connect(errors.append)
        with patch.object(HardwareManager, 'detect', return_value=info), \
             patch.object(WhistleBackend, 'installed_models', return_value={'whistle': 'bundled.cact'}), \
             patch.object(WhistleBackend, 'load', return_value=object()) as load, \
             patch.object(WhisperEngine, 'installed_models', return_value={
                 'whisper': {}, 'whistle': {'whistle': 'bundled.cact'}}):
            self.engine.load_model('small', 'cuda', False, backend='whisper', startup=True)
            self.wait_for(lambda: bool(ready or errors))
        self.assertFalse(errors)
        load.assert_called_once_with('whistle', 'cpu')
        self.assertEqual((self.engine.model_name, self.engine.device), ('whistle', 'cpu'))

    def test_force_reload_retries_gpu_after_previous_failure(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        from voice_assistant.core.transcription_engine import WhisperBackend
        info = HardwareInfo('CPU', 8, 8.0, ('NVIDIA',), True, 4.0, 3.5, 16.0)
        self.manager.hardware.failed_gpu = True
        ready, errors = [], []
        self.engine.model_loaded.connect(lambda: ready.append(True))
        self.engine.model_load_error.connect(errors.append)
        with patch.object(HardwareManager, 'detect', return_value=info), \
             patch.object(WhisperBackend, 'installed_models', return_value={'base': 'base.pt'}), \
             patch.object(WhisperBackend, 'load', return_value=object()) as load:
            self.engine.load_model('auto', 'auto', False, backend='auto', force=True)
            self.wait_for(lambda: bool(ready or errors))
        self.assertFalse(errors)
        load.assert_called_once_with('base', 'cuda')
        self.assertFalse(self.engine.manager.hardware.failed_gpu)

    def test_auto_prefers_whistle_on_cpu(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        from voice_assistant.core.transcription_engine import WhisperBackend
        from voice_assistant.core.whistle_backend import WhistleBackend
        info = HardwareInfo('CPU', 2, 2.0, (), False)
        ready, failed = [], []
        self.engine.model_loaded.connect(lambda: ready.append(True))
        self.engine.model_load_error.connect(failed.append)
        with patch.object(HardwareManager, 'detect', return_value=info), \
             patch.object(WhisperBackend, 'installed_models', return_value={}), \
             patch.object(WhistleBackend, 'installed_models', return_value={'whistle': 'whistle.cact'}), \
             patch.object(WhistleBackend, 'load', return_value=object()) as load:
            self.engine.load_model('auto', 'auto', False, backend='auto')
            self.wait_for(lambda: bool(ready or failed))
        self.assertFalse(failed)
        self.assertEqual(load.call_args.args, ('whistle', 'cpu'))
        self.assertEqual(self.engine.model_name, 'whistle')

    def test_inference_off_ui_thread_completion_on_ui_thread(self):
        caller = get_ident()
        workers, delivery = [], []
        def transcribe(*args):
            workers.append(get_ident())
            return 'local result'
        self.backend.transcribe.side_effect = transcribe
        self.engine.transcription_complete.connect(lambda text: delivery.append(get_ident()))
        self.load()
        self.engine.transcribe('audio')
        self.wait_for(lambda: bool(self.results))
        self.assertNotEqual(workers[0], caller)
        self.assertEqual(delivery, [caller])

    def test_cancel_discards_result_without_unloading_running_model(self):
        entered, release = Event(), Event()
        def transcribe(*args):
            entered.set()
            release.wait(4)
            return 'must not be inserted'
        self.backend.transcribe.side_effect = transcribe
        self.load()
        self.engine.transcribe('audio')
        self.wait_for(entered.is_set)
        self.engine.cancel()
        self.assertIsNotNone(self.manager._model)
        release.set()
        self.wait_for(lambda: bool(self.errors))
        self.assertEqual(self.results, [])
        self.assertIn('cancelled', self.errors[0])

    def test_shutdown_waits_then_releases_without_delivering_transcript(self):
        entered, release = Event(), Event()
        def transcribe(*args):
            entered.set()
            release.wait(4)
            return 'must not be inserted'
        self.backend.transcribe.side_effect = transcribe
        self.load()
        done = []
        self.engine.shutdown_complete.connect(lambda: done.append(True))
        self.engine.transcribe('audio')
        self.wait_for(entered.is_set)
        self.engine.shutdown()
        QTest.qWait(30)
        self.assertEqual(done, [])
        self.assertIsNotNone(self.manager._model)
        release.set()
        self.wait_for(lambda: bool(done))
        self.assertIsNone(self.manager._model)
        self.assertEqual(self.manager.state, ModelState.UNLOADED)
        self.assertEqual(self.results, [])

    def test_load_failure_and_retry_report_actual_state(self):
        failed, ready, states = [], [], []
        self.engine.model_load_error.connect(failed.append)
        self.engine.model_loaded.connect(lambda: ready.append(True))
        self.engine.state_changed.connect(states.append)
        self.backend.load.side_effect = RuntimeError('invalid checkpoint')
        self.engine.load_model('small', 'cpu', False)
        self.wait_for(lambda: bool(failed))
        self.assertEqual(self.manager.state, ModelState.ERROR)
        self.backend.load.side_effect = None
        self.load()
        self.assertEqual(ready, [True])
        self.assertIn('loading', states)
        self.assertIn('ready', states)
        unloaded = []
        self.engine.model_unloaded.connect(lambda: unloaded.append(True))
        self.engine.unload_model()
        self.wait_for(lambda: bool(unloaded))
        self.assertIn('unloading', states)
        self.assertFalse(self.engine.is_loaded)
