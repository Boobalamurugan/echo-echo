"""Backend selection and recovery without GPU libraries in the desktop process."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from voice_assistant.core.model_manager import ModelManager, ModelState
from voice_assistant.core.backend_registry import auto_choice, startup_choice
from voice_assistant.core.hardware_manager import HardwareInfo
from voice_assistant.settings import Settings


class AutoRecoveryTests(unittest.TestCase):
    def manager(self):
        backend, hardware = Mock(), Mock()
        backend.installed_models.return_value = {'small': Path('small.pt')}
        hardware.select.return_value = 'cuda'
        hardware.failed_gpu = False
        return ModelManager(backend, hardware)

    def test_gpu_load_failure_retries_cpu_once(self):
        manager = self.manager()
        manager.backend.load.side_effect = [RuntimeError('VRAM'), object()]
        manager.load('small', 'auto', True)
        self.assertEqual(manager.device, 'cpu')
        self.assertFalse(manager.fp16)
        self.assertTrue(manager.hardware.failed_gpu)
        self.assertEqual([c.args for c in manager.backend.load.call_args_list], [('small', 'cuda'), ('small', 'cpu')])

    def test_gpu_inference_failure_retries_same_audio_on_cpu(self):
        manager = self.manager()
        manager.load('small', 'auto')
        manager.backend.transcribe.side_effect = [RuntimeError('kernel'), 'recovered text']
        self.assertEqual(manager.transcribe('recording', 'en'), 'recovered text')
        self.assertEqual(manager.device, 'cpu')
        self.assertEqual(manager.state, ModelState.READY)
        self.assertEqual(manager.backend.transcribe.call_args.args[1:], ('recording', False, 'en'))

    def test_both_devices_fail_release_model(self):
        manager = self.manager()
        manager.load('small', 'auto')
        manager.backend.transcribe.side_effect = RuntimeError('kernel')
        with self.assertRaisesRegex(RuntimeError, 'GPU and CPU'):
            manager.transcribe('audio')
        self.assertIsNone(manager._model)
        self.assertEqual(manager.state, ModelState.ERROR)

    def test_explicit_cpu_never_selects_cuda_backend(self):
        manager = self.manager()
        manager.hardware.select.return_value = 'cpu'
        manager.load('small', 'cpu')
        manager.backend.load.assert_called_once_with('small', 'cpu')

    def test_settings_round_trip_and_legacy_model_support(self):
        settings = Settings.from_dict({'backend': 'faster-whisper', 'model_name': 'medium', 'device': 'cuda'})
        self.assertEqual((settings.backend, settings.model_name, settings.device), ('auto', 'auto', 'auto'))
        self.assertEqual(Settings.from_dict({'backend': 'faster-whisper', 'device': 'cpu'}).device, 'cpu')
        self.assertEqual(Settings.from_dict({'model_name': 'small'}).backend, 'whisper')
        self.assertEqual(Settings.from_dict({'backend': 'custom/cloud'}).backend, 'auto')


class ModelChoiceTests(unittest.TestCase):
    def test_best_installed_gpu_fit_and_cpu_fallback(self):
        from voice_assistant.speech.model_advisor import select_installed_model
        hardware = HardwareInfo('CPU', 8, 8.0, ('NVIDIA',), True, 4.0, 3.6, 16.0)
        installed = {'base': Path('base'), 'small': Path('small'), 'medium': Path('medium')}
        self.assertEqual(select_installed_model(installed, hardware, gpu=True), 'small')
        low_memory = HardwareInfo('CPU', 8, 3.0, (), False)
        self.assertRaisesRegex(RuntimeError, 'fits available memory', select_installed_model,
                               {'medium': Path('medium')}, low_memory)
        self.assertRaisesRegex(RuntimeError, 'No model installed', select_installed_model, {}, hardware)

    def test_startup_prefers_local_gpu_then_offline_cpu_without_changing_preferences(self):
        from dataclasses import replace
        hardware = HardwareInfo('CPU', 8, 8.0, ('NVIDIA',), True, 4.0, 3.6, 16.0)
        installed = {'whisper': {'base': Path('base.pt'), 'small': Path('small.pt')},
                     'whistle': {'whistle': Path('bundled.cact')}}
        self.assertEqual(startup_choice(installed, hardware, 'whisper', 'auto', 'small'),
                         ('whisper', 'small', 'auto'))
        self.assertEqual(startup_choice(installed, hardware, 'whisper', 'auto', 'missing'),
                         ('whisper', 'small', 'auto'))
        self.assertEqual(startup_choice(installed, replace(hardware, vram_free_gb=1.0), 'whisper', 'auto', 'small'),
                         ('whistle', 'whistle', 'cpu'))
        self.assertEqual(startup_choice(installed, replace(hardware, cuda=False), 'auto', 'cuda', 'auto'),
                         ('whistle', 'whistle', 'cpu'))
        self.assertEqual(startup_choice(installed, hardware, 'whisper', 'cpu', 'small'),
                         ('whistle', 'whistle', 'cpu'))
        self.assertEqual(startup_choice(installed, hardware, 'whistle', 'auto', 'whistle'),
                         ('whistle', 'whistle', 'cpu'))

    def test_consistent_auto_never_requires_gpu_download(self):
        from dataclasses import replace
        hardware = HardwareInfo('CPU', 8, 8.0, ('NVIDIA',), True, 4.0, 3.6, 16.0)
        installed = {'whisper': {'base': Path('base.pt')}, 'whistle': {}}
        self.assertEqual(auto_choice(installed, hardware), ('whisper', 'base'))
        self.assertEqual(auto_choice(installed, hardware, 'cpu'), ('whistle', 'whistle'))
        self.assertEqual(auto_choice(installed, replace(hardware, cuda=False)), ('whistle', 'whistle'))
        self.assertEqual(auto_choice({'whisper': {}, 'whistle': {}}, hardware), ('whistle', 'whistle'))
        with self.assertRaisesRegex(RuntimeError, 'GPU runtime or model'):
            auto_choice(installed, replace(hardware, cuda=False), 'cuda')


class FreshInstallationTests(unittest.TestCase):
    def test_fresh_profile_is_conservative_and_saved_choices_survive(self):
        from voice_assistant.config import ConfigManager
        with TemporaryDirectory() as directory:
            config = ConfigManager(Path(directory) / 'echo/config.json')
            settings = config.get_settings()
            self.assertEqual((settings.backend, settings.model_name, settings.device, settings.dtype),
                             ('auto', 'auto', 'auto', 'fp32'))
            self.assertTrue(settings.automatic_clipboard)
            config.save_settings(Settings(model_name='small', backend='whisper', device='cuda', automatic_clipboard=False))
            restored = config.reload()
            self.assertEqual((restored.backend, restored.model_name, restored.device), ('whisper', 'small', 'cuda'))
            self.assertFalse(restored.automatic_clipboard)
