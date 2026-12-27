"""Downloaded model selection and safe removal without fetching new weights."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from voice_assistant.core.hardware_manager import HardwareInfo, HardwareManager
from voice_assistant.core.model_manager import ModelManager, ModelState
from voice_assistant.core.transcription_engine import WhisperBackend
from voice_assistant.speech.whisper_engine import WhisperEngine
from voice_assistant.ui.control_center import ControlCenter
from voice_assistant.settings import Settings

APP = QApplication.instance() or QApplication([])


class ManagementTests(unittest.TestCase):
    def wait(self, engine):
        for _ in range(500):
            if not engine._busy:
                return
            QTest.qWait(10)
        self.fail('Worker did not finish')

    def test_ui_lists_installed_by_engine_and_emits_selection(self):
        window = ControlCenter(Settings())
        try:
            window.update_installed_models({'whisper': {'base': Path('base.pt')},
                                            'whistle': {'whistle': Path('whistle.cact')}})
            self.assertEqual(window.installed_choice.count(), 2)
            window.update_runtime('IDLE', 'base', 'cpu')
            chosen = []
            window.use_model_requested.connect(lambda *args: chosen.append(args))
            window.installed_choice.setCurrentIndex(1)
            window._use_installed()
            self.assertEqual(chosen, [('whistle', 'whistle')])
            self.assertIn('2 local models', window.catalog.text())
            self.assertIn('whistle · whistle', window.installed_choice.currentText())
            self.assertIn('whistle.cact', window.model_path.text())
            window.open_models()
            self.assertEqual(window.pages.currentIndex(), 3)
            window.update_runtime('LOADING_MODEL', '', '')
            self.assertIn('loading', window.model_status.text().lower())
            window.set_download_progress(50, 100)
            self.assertIn('50%', window.download_status.text())
            window.download_complete(True, 'base')
            self.assertIn('Loading', window.download_status.text())
            window.update_runtime('IDLE', 'base', 'cpu')
            self.assertIn('Ready to use', window.model_status.text())
            self.assertIn('Ready to use', window.download_status.text())
        finally:
            window.deleteLater()

    def test_no_downloaded_models_has_clear_empty_state_and_download_path(self):
        window = ControlCenter(Settings(backend='whisper', model_name='small'))
        try:
            self.assertIn('Checking', window.installed_choice.currentText())
            self.assertFalse(window.installed_choice.isEnabled())
            window.update_installed_models({'whisper': {}, 'whistle': {}})
            self.assertEqual(window.installed_choice.count(), 1)
            self.assertIsNone(window.installed_choice.currentData())
            self.assertIn('No models downloaded', window.installed_choice.currentText())
            window.update_inventory(HardwareInfo('CPU', 4, 8, (), False), {})
            self.assertTrue(window.configured_download.isHidden())
            self.assertEqual(window.advanced_download.count(), 1)
            self.assertIn('Download Whistle', window.catalog.text())
            self.assertFalse(window.installed_choice.isEnabled())
            self.assertFalse(window.use_installed.isEnabled())
            self.assertFalse(window.empty_download.isHidden())
            self.assertTrue(window.use_installed.isHidden())
            self.assertFalse(window.delete_installed.isEnabled())
            self.assertFalse(window.open_model_folder.isEnabled())
            self.assertIn('No model available', window.model_path.text())
            window.update_runtime('MODEL_UNLOADED', '', '')
            self.assertTrue(window.empty_download.isEnabled())
            self.assertIn('Download', window.configured_download.text())
            chosen = []
            window.download_requested.connect(chosen.append)
            window._recommended_model()
            self.assertEqual(chosen, [('whistle', 'whistle')])
            window.update_installed_models({'whisper': {}, 'whistle': {'whistle': Path('whistle.cact')}})
            self.assertTrue(window.installed_choice.isEnabled())
            self.assertTrue(window.empty_download.isHidden())
            self.assertEqual(window.installed_choice.currentData(), ('whistle', 'whistle'))
            window.update_installed_models({'whisper': {}, 'whistle': {}})
            self.assertFalse(window.installed_choice.isEnabled())
            self.assertIsNone(window.installed_choice.currentData())
        finally:
            window.deleteLater()

    def test_first_run_provisions_once_and_reuses_existing_cache(self):
        from voice_assistant.controller import ApplicationController
        coordinator = Mock()
        coordinator._closing = False
        coordinator._settings = Settings()
        coordinator._on_settings_changed.side_effect = lambda value: setattr(coordinator, '_settings', value)
        ApplicationController._on_initial_model_suggested(coordinator, True, ('whistle', 'whistle', False))
        self.assertFalse(coordinator._settings.initial_model_setup_pending)
        coordinator._download_model.assert_called_once_with(('whistle', 'whistle'))
        coordinator._download_model.reset_mock()
        ApplicationController._on_initial_model_suggested(coordinator, True, ('whisper', 'base', True))
        coordinator._download_model.assert_not_called()
        coordinator._load_configured_model.assert_called_once()
        coordinator._use_installed_model.assert_not_called()
        self.assertEqual(coordinator._settings.backend, 'auto')
        self.assertEqual(coordinator._settings.model_name, 'auto')

    def test_first_run_download_preserves_auto_policy(self):
        from voice_assistant.controller import ApplicationController
        coordinator = Mock()
        coordinator._initial_model_download = True
        coordinator._download_name = ('whistle', 'whistle')
        coordinator._pending_device = None
        ApplicationController._on_download_finished(coordinator, True, 'whistle')
        coordinator._load_configured_model.assert_called_once()
        coordinator._use_installed_model.assert_not_called()
        self.assertFalse(coordinator._initial_model_download)

    def test_first_run_settings_do_not_retroactively_provision_old_profiles(self):
        from voice_assistant.config import ConfigManager
        with TemporaryDirectory() as root:
            settings = ConfigManager(Path(root) / 'config.json').get_settings()
            self.assertTrue(settings.initial_model_setup_pending)
            self.assertFalse(Settings.from_dict({'backend': 'whisper', 'model_name': 'small'}).initial_model_setup_pending)

    def test_first_run_chooses_cpu_or_compatible_gpu_without_downloading(self):
        engine = WhisperEngine(manager=ModelManager())
        try:
            suggestions = []
            engine.initial_model_suggested.connect(lambda ok, value: suggestions.append((ok, value)))
            with patch.object(WhisperEngine, 'installed_models', return_value={
                    'whisper': {}, 'faster-whisper': {}, 'whistle': {}}), \
                 patch.object(HardwareManager, 'detect', return_value=HardwareInfo('CPU', 4, 4.0, (), False)):
                engine.suggest_initial_model()
                self.wait(engine)
            self.assertEqual(suggestions[-1], (True, ('whistle', 'whistle', False)))
            with patch.object(WhisperEngine, 'installed_models', return_value={
                    'whisper': {}, 'faster-whisper': {}, 'whistle': {}}), \
                 patch.object(HardwareManager, 'detect', return_value=HardwareInfo('CPU', 8, 16.0, ('GPU',), True, 8.0, 6.0)):
                engine.suggest_initial_model()
                self.wait(engine)
            self.assertEqual(suggestions[-1], (True, ('whistle', 'whistle', False)))
            with patch.object(WhisperEngine, 'installed_models', return_value={
                    'whisper': {}, 'whistle': {'whistle': Path('whistle.cact')}}), \
                 patch.object(HardwareManager, 'detect', return_value=HardwareInfo('CPU', 4, 4.0, (), False)):
                engine.suggest_initial_model()
                self.wait(engine)
            self.assertEqual(suggestions[-1], (True, ('whistle', 'whistle', True)))
        finally:
            engine._pool.waitForDone()

    def test_missing_saved_model_has_one_click_download(self):
        window = ControlCenter(Settings(backend='whisper', model_name='small'))
        try:
            window.update_inventory(HardwareInfo('CPU', 4, 8, ('NVIDIA',), False, 4, 3, 8, True), {})
            chosen = []
            window.download_requested.connect(chosen.append)
            self.assertIn('whisper · small', window.configured_download.text())
            window._download_configured()
            self.assertEqual(chosen, [('whisper', 'small')])
            window.update_installed_models({'whisper': {'small': Path('small.pt')}, 'faster-whisper': {}, 'whistle': {}})
            self.assertIn('Repair', window.configured_download.text())
        finally:
            window.deleteLater()

    def test_download_routes_to_explicit_engine(self):
        engine = WhisperEngine(manager=ModelManager())
        with TemporaryDirectory() as root:
            cache = Path(root)
            with patch.object(WhisperBackend, '__init__', lambda self: setattr(self, 'cache_dir', cache)), \
                 patch.object(WhisperBackend, 'download') as gpu_download, \
                 patch.object(engine.manager.hardware, 'detect', return_value=None), \
                 patch('voice_assistant.speech.whisper_engine.WhisperEngine.installed_models', return_value={}):
                engine.download_model('base', backend='whisper')
                self.wait(engine)
                self.assertEqual(gpu_download.call_count, 1)
        engine._pool.waitForDone()

    def test_switch_from_whistle_does_not_leave_cpu_stuck(self):
        from voice_assistant.controller import ApplicationController
        coordinator = Mock()
        coordinator._busy.return_value = False
        coordinator._settings = Settings(backend='whisper', model_name='small', device='auto')
        coordinator._on_settings_changed.side_effect = lambda value: setattr(coordinator, '_settings', value)
        ApplicationController._use_installed_model(coordinator, 'whistle', 'whistle')
        self.assertEqual(coordinator._settings.device, 'auto')
        ApplicationController._use_installed_model(coordinator, 'whisper', 'small')
        self.assertEqual(coordinator._settings.device, 'auto')
        # Migrate a CPU preference saved by the old Whistle-switching behavior.
        coordinator._settings = Settings(backend='whistle', model_name='whistle', device='cpu')
        ApplicationController._use_installed_model(coordinator, 'whisper', 'small')
        self.assertEqual(coordinator._settings.device, 'auto')

    def test_explicit_whistle_uses_cpu_without_changing_device_preference(self):
        engine = WhisperEngine(manager=ModelManager())
        loads = []
        try:
            with patch.object(WhisperEngine, 'installed_models', return_value={
                    'whisper': {}, 'faster-whisper': {}, 'whistle': {}}), \
                 patch.object(engine.manager, 'configure_backend'), \
                 patch.object(engine.manager.backend, 'installed_models', return_value={}), \
                 patch.object(engine.manager.hardware, 'detect', return_value=HardwareInfo('CPU', 4, 4.0, (), False)), \
                 patch.object(engine.manager, 'load', side_effect=lambda *args, **kwargs: loads.append((args, kwargs))):
                engine.load_model('whistle', 'auto', False, backend='whistle')
                self.wait(engine)
            self.assertEqual(loads[0][0][:2], ('whistle', 'cpu'))
        finally:
            engine._pool.waitForDone()

    def test_delete_only_inactive_catalogued_model(self):
        engine = WhisperEngine(manager=ModelManager())
        with TemporaryDirectory() as root:
            cache = Path(root)
            model = cache / 'base.pt'
            model.write_bytes(b'fixture')
            with patch.object(WhisperBackend, '__init__', lambda self: setattr(self, 'cache_dir', cache)), \
                 patch('voice_assistant.speech.whisper_engine.WhisperEngine.installed_models', return_value={}):
                results = []
                engine.delete_finished.connect(lambda ok, message: results.append((ok, message)))
                engine.delete_model('whisper', 'base')
                self.wait(engine)
                self.assertFalse(model.exists())
                self.assertTrue(results[-1][0])
                model.write_bytes(b'fixture')
                engine.manager.backend = WhisperBackend()
                engine.manager.name = 'base'
                engine.manager.state = ModelState.READY
                engine.delete_model('whisper', 'base')
                self.wait(engine)
                self.assertTrue(model.exists())
                self.assertFalse(results[-1][0])
        engine._pool.waitForDone()
