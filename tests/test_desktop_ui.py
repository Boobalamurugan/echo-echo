"""Run: QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v

Fake capture and inference at the boundary: test real Qt signals, storage,
clipboard and preferences without opening a microphone or downloading weights.
"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import numpy as np
from PySide6.QtCore import Qt, QRect, QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QFileDialog, QTreeView
from voice_assistant.config import ConfigManager
from voice_assistant.controller import ApplicationController, AppState
from voice_assistant.settings import Settings
from voice_assistant.ui.activation_sound import DEFAULT_SOUND, ActivationSound
from voice_assistant.ui.theme import colors

APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.config = ConfigManager(Path(self.temp.name) / "config.json")
        self.config.save_settings(Settings(model_name='small', reduced_motion=True, notifications=False, activation_sound=False, automatic_clipboard=True))
        self.patches = [
            patch('voice_assistant.controller.ConfigManager', return_value=self.config),
            patch('voice_assistant.controller.get_user_data_dir', return_value=Path(self.temp.name)),
            patch('voice_assistant.controller.get_user_state_dir', return_value=Path(self.temp.name)),
            patch('voice_assistant.controller.setup_logging'),
            patch('voice_assistant.ui.control_center.desktop_recording_shortcut', return_value=None),
            patch('voice_assistant.core.audio_engine.AudioEngine.list_devices', return_value=[(0, 'Test microphone')]),
        ]
        for p in self.patches:
            p.start()
        self.c = ApplicationController()
        self.c._state = AppState.IDLE
        self.c._active_device = 'cpu'
        self.c._on_open_settings()
        APP.processEvents()

    def tearDown(self):
        APP.processEvents()
        self.c._mic_timer.stop()
        self.c._popup.hide()
        self.c._settings_dialog.hide()
        self.c._settings_dialog.deleteLater()
        self.c._popup.deleteLater()
        self.c.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        APP.processEvents()
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def test_missing_sound_system_is_shown_and_clears_after_retry(self):
        from voice_assistant.core.audio_engine import SoundSystemUnavailable
        view = self.c._settings_dialog
        self.c._microphones_listed = False
        with patch.object(self.c._recorder.engine, 'list_devices', side_effect=SoundSystemUnavailable('No sound')):
            self.c._on_open_settings()
            self.assertEqual(view._error, 'No sound')
            self.assertEqual(view.home_intro.text(), 'Sound is not available')
            self.assertEqual(view.status.text(), 'No sound')
            self.assertEqual(view.mic_status.text(), 'No sound')
            with patch.object(self.c, 'toggle_recording') as toggle:
                self.c._retry()
                toggle.assert_not_called()
        self.c._on_open_settings()
        self.assertEqual(view._error, '')
        self.assertEqual(view.mic_status.text(), 'Ready to test')

    def test_device_switch_only_when_compatible_gpu_exists(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        view = self.c._settings_dialog
        self.assertFalse(view.device_switch.isVisible())
        view.show()
        view.update_inventory(HardwareInfo('CPU', 4, 8, ('NVIDIA',), False, 4, 3, 8, True), {})
        self.assertTrue(view.device_switch.isVisible())
        self.c._refresh_ui()
        self.assertIn('CPU', view.device_switch.text())
        view.update_inventory(HardwareInfo('CPU', 4, 8, (), False), {})
        self.assertFalse(view.device_switch.isVisible())

    def test_device_switch_uses_cached_model_without_download(self):
        from voice_assistant.core.hardware_manager import HardwareInfo, HardwareManager
        info = HardwareInfo('CPU', 8, 8, ('NVIDIA',), True, 4, 3.6, 16, True)
        with patch('voice_assistant.core.backend_registry.installed_models', return_value={
                'whistle': {'whistle': Path('whistle')}, 'whisper': {'small': Path('small')}}), \
             patch.object(HardwareManager, 'detect', return_value=info), \
             patch.object(self.c, '_on_settings_changed') as change, \
             patch.object(self.c, '_download_model') as download:
            self.c._switch_device('cuda')
            chosen = change.call_args.args[0]
            self.assertEqual((chosen.backend, chosen.model_name, chosen.device), ('auto', 'auto', 'cuda'))
            download.assert_not_called()
            self.c._switch_device('cpu')
            self.assertEqual(change.call_args.args[0].device, 'cpu')

    def test_wake_retries_gpu_only_when_idle(self):
        self.c._settings = replace(self.c._settings, backend='auto', device='cuda')
        self.c._sleep_clock = 0
        with patch.object(self.c, '_suspend_gap', return_value=3), \
             patch.object(self.c, '_load_configured_model') as reload:
            self.c._state = AppState.RECORDING
            self.c._check_resume()
            reload.assert_not_called()
            self.c._state = AppState.IDLE
            self.c._check_resume()
            reload.assert_called_once_with('Refreshing GPU after system wake', force=True)

    def test_manual_copy_preserves_clipboard_until_user_action(self):
        self.c._settings = replace(self.c._settings, automatic_clipboard=False)
        APP.clipboard().setText('existing user clipboard')
        with patch.object(self.c._platform, 'insert_text') as insert:
            self.c._on_transcription_complete('new dictation')
            self.assertEqual(APP.clipboard().text(), 'existing user clipboard')
            self.assertEqual(self.c._settings_dialog.transcript.toPlainText(), 'new dictation')
            insert.assert_not_called()
            self.c._settings_dialog.copy_result.click()
            self.assertEqual(APP.clipboard().text(), 'new dictation')

    def test_automatic_copy_keeps_control_center_closed(self):
        self.c._settings_dialog.hide()
        with patch.object(self.c, '_on_open_settings') as open_center, patch.object(self.c._platform, 'insert_text', return_value=False):
            self.c._on_transcription_complete('Ready to paste with Ctrl+V')
            self.assertEqual(APP.clipboard().text(), 'Ready to paste with Ctrl+V')
            open_center.assert_not_called()
            self.assertFalse(self.c._settings_dialog.isVisible())
            self.assertIn('Ctrl+V', self.c._runtime_message)

    def test_cpu_only_hides_whisper_and_never_prompts_or_downloads(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        view = self.c._settings_dialog
        view.update_inventory(HardwareInfo('CPU', 4, 8, (), False), {})
        self.assertEqual(view.advanced_download.count(), 1)
        with patch('voice_assistant.core.gpu_runtime.detect_nvidia', return_value=None), \
             patch('PySide6.QtWidgets.QMessageBox.exec') as prompt, \
             patch.object(self.c._whisper, 'download_model') as download:
            self.c._download_model(('whisper', 'tiny'))
            prompt.assert_not_called()
            download.assert_not_called()
            self.assertIn('Use Whistle on CPU', self.c._last_error)

    def test_gpu_prompt_has_visible_themed_text_and_cancel_is_safe(self):
        from PySide6.QtWidgets import QMessageBox
        from voice_assistant.core.gpu_runtime import NvidiaDevice
        prompts = []
        def inspect():
            dialog = self.c._settings_dialog.findChildren(QMessageBox)[-1]
            prompts.append((dialog.text(), dialog.informativeText(), dialog.styleSheet()))
            return QMessageBox.StandardButton.No
        with patch('voice_assistant.core.gpu_runtime.detect_nvidia', return_value=NvidiaDevice('NVIDIA', 8, 7, 580, 8.0)), \
             patch('voice_assistant.core.gpu_runtime.GpuRuntime.python', return_value=None), \
             patch('PySide6.QtWidgets.QMessageBox.exec', side_effect=inspect), \
             patch.object(self.c._whisper, 'download_model') as download:
            self.c._download_model(('whisper', 'tiny'))
            download.assert_not_called()
        self.assertEqual(len(prompts), 1)
        self.assertIn('GPU runtime', prompts[0][0])
        self.assertIn('Whistle works on CPU', prompts[0][1])
        self.assertIn('QMessageBox QLabel { color:', prompts[0][2])

    def test_compatible_gpu_shows_whisper_downloads(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        view = self.c._settings_dialog
        view.update_inventory(HardwareInfo('CPU', 4, 8, ('NVIDIA',), False, 4, 3, 8, True), {})
        self.assertGreater(view.advanced_download.count(), 1)
        view.update_inventory(HardwareInfo('CPU', 4, 8, (), False), {})
        self.assertEqual(view.advanced_download.count(), 1)

    def test_download_busy_guard_does_not_start_network(self):
        self.c._state = AppState.RECORDING
        with patch.object(self.c._whisper, 'download_model') as download:
            self.c._download_model('base')
            download.assert_not_called()

    def test_show_command_opens_control_center(self):
        self.c._settings_dialog.hide()
        self.c._command_server.show_requested.emit()
        self.assertTrue(self.c._settings_dialog.isVisible())

    def test_quit_hides_window_without_reentering_close_event(self):
        with patch.object(self.c, 'shutdown') as shutdown, patch.object(self.c._settings_dialog, 'close') as close:
            self.c._on_quit()
            close.assert_not_called()
            shutdown.assert_called_once()
            self.assertFalse(self.c._settings_dialog.isVisible())

    def test_toggle_transcription_clipboard(self):
        with patch.object(self.c._recorder, 'start_recording') as start, patch.object(self.c._recorder, 'stop_recording') as stop, patch.object(self.c._whisper, 'transcribe') as transcribe:
            self.c._hotkey.hotkey_activated.emit()
            self.assertEqual(self.c._state, AppState.RECORDING)
            start.assert_called_once()
            self.assertTrue(self.c._popup.isVisible())
            self.assertTrue(self.c._popup.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
            self.c._hotkey.hotkey_activated.emit()
            stop.assert_called_once()
            transcribe.side_effect = lambda audio, **kwargs: self.c._whisper.recording_saved.emit(self.c._storage.save_recording(audio))
            self.c._recorder.recording_finished.emit(np.zeros(1600, dtype=np.float32))
            self.assertEqual(self.c._state, AppState.TRANSCRIBING)
            transcribe.assert_called_once()
            self.assertIsInstance(transcribe.call_args.args[0], np.ndarray)
            self.assertTrue(self.c._current_audio_path.exists())
            self.c._whisper.transcription_complete.emit('Hello from Echo Echo')
            self.assertEqual(APP.clipboard().text(), 'Hello from Echo Echo')
            self.assertEqual(self.c._state, AppState.IDLE)
            self.assertFalse(self.c._popup.isVisible())

    def test_real_worker_pipeline_saves_locally_and_updates_clipboard(self):
        from unittest.mock import Mock
        backend = Mock()
        backend.installed_models.return_value = {'small': Path('small.pt')}
        backend.load.return_value = object()
        backend.transcribe.return_value = 'Synthetic integration test'
        manager = self.c._whisper.manager
        manager.backend = backend
        manager.load('small', 'cpu')
        self.c._on_model_loaded()
        self.c._on_recording_finished(np.zeros(1600, dtype=np.float32))
        for _ in range(500):
            if self.c._state == AppState.IDLE:
                break
            QTest.qWait(10)
        self.assertEqual(self.c._state, AppState.IDLE)
        self.assertEqual(APP.clipboard().text(), 'Synthetic integration test')
        self.assertIsInstance(backend.transcribe.call_args.args[1], np.ndarray)
        files = list((Path(self.temp.name) / 'recordings').glob('*.wav'))
        self.assertEqual(len(files), 1)
        import json
        metadata = json.loads(files[0].with_suffix('.json').read_text())
        self.assertEqual(metadata['status'], 'success')
        self.assertEqual(metadata['device'], 'cpu')
        manager.unload()

    def test_inventory_state_and_microphone_preferences(self):
        from voice_assistant.core.hardware_manager import HardwareInfo
        w = self.c._settings_dialog
        info = HardwareInfo('Test CPU', 4, 2.0, ('Intel (unsupported)',), False)
        self.c._on_inventory(info, {'base': Path('base.pt')})
        self.assertIn('Test CPU', w.hardware_details.text())
        self.assertFalse(w.device.model().item(2).isEnabled())
        self.assertIn('Installed', w.catalog.text())
        w.microphone.setCurrentIndex(w.microphone.findData(0))
        w.save.click()
        self.assertEqual(self.config.reload().microphone_device, 0)
        self.assertEqual(self.c._recorder.engine.device, 0)
        self.assertFalse(w.hotkey.isEnabled())

    def test_cancel_transcription_waits_and_recovers_without_error(self):
        self.c._state = AppState.TRANSCRIBING
        with patch.object(self.c._whisper, 'cancel') as cancel:
            self.c._cancel_recording()
            cancel.assert_called_once()
        self.assertEqual(self.c._state, AppState.TRANSCRIBING)
        self.c._on_transcription_error('Transcription cancelled.')
        self.assertEqual(self.c._state, AppState.MODEL_UNLOADED)
        self.assertIn('Reload', self.c._runtime_message)
        self.assertIsNone(self.c._last_error)

    def test_file_cancelled_worker_requires_reload_without_error(self):
        self.c._state = AppState.TRANSCRIBING
        self.c._on_file_error('Transcription cancelled.')
        self.assertEqual(self.c._state, AppState.MODEL_UNLOADED)
        self.assertIn('Reload', self.c._runtime_message)
        self.assertIsNone(self.c._last_error)

    def test_cancel_does_not_save_or_transcribe(self):
        with patch.object(self.c._recorder, 'start_recording'), patch.object(self.c._recorder, 'cancel_recording') as cancel, patch.object(self.c._storage, 'save_recording') as save:
            self.c.toggle_recording()
            self.c._popup.cancel_requested.emit()
            cancel.assert_called_once()
            save.assert_not_called()
            self.assertEqual(self.c._state, AppState.IDLE)

    def test_hotkey_during_loading_shows_feedback_without_recording(self):
        from voice_assistant.core.model_manager import ModelState
        self.c._state = AppState.LOADING_MODEL
        self.c._runtime_message = 'Loading installed model…'
        with patch.object(self.c._recorder, 'start_recording') as start, \
             patch.object(self.c._recorder, 'stop_recording') as stop, \
             patch.object(self.c._whisper, 'transcribe') as transcribe:
            self.c._on_hotkey()
            self.c._on_hotkey()
            self.assertEqual(self.c._state, AppState.LOADING_MODEL)
            self.assertEqual(self.c._popup.state, 'loading')
            self.assertTrue(self.c._popup.isVisible())
            self.assertFalse(self.c._popup.waveform.isVisible())
            self.assertIn('Model loading', self.c._popup.message.text())
            self.assertFalse(self.c._popup.action.isEnabled())
            start.assert_not_called()
            stop.assert_not_called()
            transcribe.assert_not_called()
            self.c._whisper.manager.state = ModelState.READY
            self.c._on_model_loaded()
            self.assertEqual(self.c._popup.state, 'idle')
            self.c._on_hotkey()
            start.assert_called_once()
            self.assertEqual(self.c._state, AppState.RECORDING)

    def test_busy_guards_model_and_preferences(self):
        for state in (AppState.RECORDING, AppState.TRANSCRIBING, AppState.LOADING_MODEL):
            self.c._state = state
            with patch.object(self.c._whisper, 'unload_model') as unload, patch.object(self.c._whisper, 'load_model') as load:
                self.c._on_clear_vram()
                self.c._reload_model()
                self.c._on_settings_changed(replace(self.c._settings, model_name='base'))
                unload.assert_not_called()
                load.assert_not_called()
                self.assertEqual(self.c._settings.model_name, 'small')

    def test_ui_save_preserves_fields_and_does_not_reload_model(self):
        w = self.c._settings_dialog
        w.theme.setCurrentIndex(w.theme.findData('light'))
        with patch.object(self.c._whisper, 'load_model') as load:
            w.save.click()
            load.assert_not_called()
        saved = self.config.reload()
        self.assertEqual(saved.theme, 'light')
        self.assertEqual(saved.hotkey, '<ctrl>+<alt>+v')
        self.assertEqual(saved.model_name, 'small')
        self.assertEqual(saved.sample_rate, 16000)

    def test_invalid_shortcut_is_not_saved(self):
        w = self.c._settings_dialog
        self.c._on_settings_changed(replace(self.c._settings, hotkey='<not-a-key>+b'))
        self.assertIn('Shortcut editing is disabled', w.feedback.text())
        self.assertFalse(w.hotkey.isEnabled())
        self.assertEqual(self.config.reload().hotkey, '<ctrl>+<alt>+v')

    def test_saved_legacy_hotkey_survives_new_preferences(self):
        previous = Settings.from_dict({'hotkey': '<alt>+v', 'model_name': 'large-v3'})
        self.config.save_settings(previous)
        self.c._settings = previous
        self.c._hotkey._hotkey_str = previous.hotkey
        self.c._on_settings_changed(replace(previous, theme='light'))
        self.assertEqual(self.config.reload().hotkey, '<alt>+v')
        self.assertEqual(self.config.reload().model_name, 'large-v3')

    def test_error_persists_and_retry_works(self):
        from voice_assistant.core.model_manager import ModelState
        self.c._whisper.manager.state = ModelState.READY
        self.c._on_transcription_error('Microphone disconnected; reconnect and retry.')
        self.assertTrue(self.c._popup.isVisible())
        self.assertIn('reconnect', self.c._popup.toolTip())
        with patch.object(self.c._recorder, 'start_recording') as start:
            self.c._popup.retry_requested.emit()
            start.assert_called_once()
            self.assertEqual(self.c._state, AppState.RECORDING)

    def test_model_failure_retry_and_success(self):
        self.c._on_model_load_error('Weights unavailable')
        with patch.object(self.c._whisper, 'load_model') as load:
            self.c._popup.retry_requested.emit()
            load.assert_not_called()  # Retry opens Models so missing weights can be repaired.
            self.assertEqual(self.c._settings_dialog.pages.currentIndex(), 3)
            self.c._reload_model()
            load.assert_called_once()
            self.assertEqual(self.c._state, AppState.LOADING_MODEL)
        self.c._whisper.model_loaded.emit()
        self.assertEqual(self.c._state, AppState.IDLE)

    def test_mic_test_does_not_save(self):
        with patch.object(self.c._recorder, 'start_recording'), patch.object(self.c._recorder, 'cancel_recording') as cancel, patch.object(self.c._storage, 'save_recording') as save:
            self.c._test_microphone()
            self.c._recorder.audio_level_changed.emit(.25)
            self.c._finish_microphone_test()
            cancel.assert_called_once()
            save.assert_not_called()
            self.assertIn('signal detected', self.c._settings_dialog.mic_status.text())
            self.assertFalse(self.c._testing_microphone)

    def test_microphone_error_restores_controls(self):
        with patch.object(self.c._recorder, 'start_recording', side_effect=lambda: self.c._recorder.recording_error.emit('No input')):
            self.c._test_microphone()
        self.assertFalse(self.c._testing_microphone)
        self.assertFalse(self.c._mic_timer.isActive())
        self.assertTrue(self.c._settings_dialog.test.isEnabled())

    def test_hidden_waveform_stops_timer_and_fade_cannot_hide_next_recording(self):
        p = self.c._popup
        p.reduced_motion = False
        p.show_recording()
        p.show_transcribing()
        self.assertTrue(p.waveform._timer.isActive())
        p.hide_popup()
        p.show_recording()
        QTest.qWait(200)
        self.assertTrue(p.isVisible())
        p.hide()
        self.assertFalse(p.waveform._timer.isActive())

    def test_placement_uses_available_geometry(self):
        p = self.c._popup
        p.show_recording()
        geo = p.screen().geometry()
        self.assertEqual(p.y() + p.height() // 2, geo.y() + round(geo.height() * .75))
        self.assertEqual(p.width(), 260)
        self.assertEqual(p.height(), 52)

    def test_appearance_apply_works_while_loading(self):
        self.c._state = AppState.LOADING_MODEL
        self.c._refresh_ui()
        w = self.c._settings_dialog
        w.theme.setCurrentIndex(w.theme.findData('light'))
        self.assertTrue(w.save.isEnabled())
        with patch.object(self.c._whisper, 'load_model') as load:
            w.save.click()
            load.assert_not_called()
        self.assertEqual(self.config.reload().theme, 'light')
        self.assertEqual(w.feedback.text(), 'Saved')
        self.assertEqual(self.c._state, AppState.LOADING_MODEL)

    def test_microphone_button_works_during_model_loading_and_auto_stops(self):
        self.c._state = AppState.LOADING_MODEL
        self.c._refresh_ui()
        w = self.c._settings_dialog
        with patch.object(self.c._recorder, 'start_recording') as start, patch.object(self.c._recorder, 'cancel_recording') as cancel, patch.object(self.c._storage, 'save_recording') as save:
            self.assertTrue(w.test.isEnabled())
            w.test.click()
            start.assert_called_once()
            self.c._recorder.audio_level_changed.emit(.4)
            self.assertEqual(w.meter.value(), 40)
            self.assertEqual(w.test.text(), 'Stop microphone test')
            QTest.qWait(3200)
            cancel.assert_called_once()
            save.assert_not_called()
            self.assertFalse(self.c._testing_microphone)
            self.assertEqual(self.c._state, AppState.LOADING_MODEL)
            self.assertIn('signal detected', w.mic_status.text())

    def test_recording_explains_microphone_unavailability(self):
        self.c._state = AppState.RECORDING
        self.c._refresh_ui()
        w = self.c._settings_dialog
        self.assertFalse(w.test.isEnabled())
        self.assertIn('stop recording', w.mic_status.text())
        self.c._state = AppState.IDLE
        self.c._refresh_ui()
        self.assertTrue(w.test.isEnabled())

    def test_desktop_binding_is_shown_in_guidance(self):
        w = self.c._settings_dialog
        w._desktop_shortcut = 'Ctrl + Alt + V'
        self.c._refresh_ui()
        self.assertIn('Ctrl + Alt + V', w.guidance.text())

    def test_only_local_engines_are_available(self):
        w = self.c._settings_dialog
        self.assertEqual([w.backend.itemData(i) for i in range(w.backend.count())],
                         ['auto', 'whistle', 'whisper'])

    def test_native_logo_tracks_voice_and_stops_updates_when_hidden(self):
        p = self.c._popup
        p.show_recording()
        APP.processEvents()
        before = p.indicator.grab().toImage()
        self.c._recorder.audio_level_changed.emit(.8)
        QTest.qWait(120)
        self.assertEqual(p.indicator._level, .8)
        self.assertNotEqual(before, p.indicator.grab().toImage())
        p.show_transcribing()
        self.assertFalse(p.indicator._listening)
        self.assertFalse(p.indicator._timer.isActive())
        p.show_recording()
        p.hide()
        self.assertFalse(p.indicator._timer.isActive())

    def test_logo_voice_glows_inside_without_flashing_green_outer_ring(self):
        p = self.c._popup
        p.show_recording()
        APP.processEvents()
        before = p.indicator.grab().toImage()
        self.c._recorder.audio_level_changed.emit(.8)
        APP.processEvents()
        after = p.indicator.grab().toImage()
        self.assertEqual(before.pixelColor(13, 1), after.pixelColor(13, 1))
        self.assertEqual(before.pixelColor(1, 13), after.pixelColor(1, 13))
        self.assertGreater(after.pixelColor(13, 1).green(), 100)  # Static green SVG bezel.
        center = after.pixelColor(13, 13)
        self.assertLessEqual(max(abs(actual - target) for actual, target in
                                 zip(center.getRgb()[:3], (163, 217, 119))), 6)
        self.assertGreater(after.pixelColor(13, 13).green(), before.pixelColor(13, 13).green() + 100)

    def test_watch_inner_mark_pulses_while_listening_without_blinking_bezel(self):
        p = self.c._popup
        p.reduced_motion = False
        p.show_recording()
        APP.processEvents()
        self.assertTrue(p.indicator._pulse_timer.isActive())
        before = p.indicator.grab().toImage()
        for _ in range(6):
            p.indicator._pulse()
        after = p.indicator.grab().toImage()
        self.assertNotEqual(before.pixelColor(13, 13), after.pixelColor(13, 13))
        self.assertEqual(before.pixelColor(13, 1), after.pixelColor(13, 1))
        self.assertEqual(before.pixelColor(1, 13), after.pixelColor(1, 13))
        p.show_transcribing()
        self.assertFalse(p.indicator._pulse_timer.isActive())
        p.reduced_motion = True
        p.show_recording()
        self.assertFalse(p.indicator._pulse_timer.isActive())

    def test_quiet_speech_updates_waveform_and_logo_with_reduced_motion(self):
        p = self.c._popup
        p.reduced_motion = True
        p.show_recording()
        APP.processEvents()
        before = p.indicator.grab().toImage()
        for _ in range(12):
            p.waveform._last_sample -= .11  # Advance the 10 Hz display sampling.
            self.c._recorder.audio_level_changed.emit(.05)
        APP.processEvents()
        self.assertGreater(p.waveform._levels[-1], .3)
        self.assertNotEqual(before, p.indicator.grab().toImage())
        p.hide_popup()
        self.assertFalse(p.indicator._timer.isActive())

    def test_sound_finishes_before_capture_and_can_be_cancelled(self):
        self.c._settings = replace(self.c._settings, activation_sound=True)
        with patch.object(self.c._activation_sound, 'play') as play, patch.object(self.c._recorder, 'start_recording') as start:
            self.c.toggle_recording()
            play.assert_called_once()
            start.assert_not_called()
            self.assertEqual(self.c._state, AppState.STARTING_RECORDING)
            self.c._activation_sound.finished.emit()
            start.assert_called_once()
            self.assertEqual(self.c._state, AppState.RECORDING)
        self.c._state = AppState.IDLE
        with patch.object(self.c._activation_sound, 'play'), patch.object(self.c._recorder, 'start_recording') as start:
            self.c.toggle_recording()
            self.c.toggle_recording()
            self.c._activation_sound.finished.emit()
            # A cancelled cue must not open the microphone after cancellation.
            self.assertEqual(self.c._state, AppState.IDLE)
            start.assert_not_called()

    def test_activation_sound_preference_persists(self):
        w = self.c._settings_dialog
        w.activation_sound.setChecked(True)
        w.save.click()
        self.assertTrue(self.config.reload().activation_sound)
        w.activation_sound.setChecked(False)
        w.save.click()
        self.assertFalse(self.config.reload().activation_sound)

    def test_custom_sound_is_saved_previewed_and_reset(self):
        w = self.c._settings_dialog
        sound = Path(self.temp.name) / 'mine.wav'
        sound.write_bytes(DEFAULT_SOUND.read_bytes())
        player = self.c._activation_sound
        with patch('voice_assistant.ui.control_center.QFileDialog.getOpenFileName', return_value=(str(sound), '')), \
                patch.object(player, 'play') as play:
            w.sound_choose.click()
            play.assert_called_once()
        self.assertEqual(self.config.reload().activation_sound_path, str(sound))
        self.assertEqual(player._path, sound)
        self.assertIn('mine.wav', w.sound_name.text())
        w.sound_reset.click()
        self.assertEqual(self.config.reload().activation_sound_path, '')
        self.assertEqual(player._path, DEFAULT_SOUND)

    def test_missing_or_broken_custom_sound_falls_back_and_still_finishes(self):
        broken = Path(self.temp.name) / 'broken.mp3'
        broken.write_text('not audio')
        for path in (broken, Path(self.temp.name) / 'missing.mp3'):
            player = ActivationSound(custom_path=str(path))
            done = QSignalSpy(player.finished)
            # QTest waits hold the GIL, which deadlocks with Qt's audio thread.
            loop = QEventLoop()
            player.finished.connect(loop.quit)
            QTimer.singleShot(4000, loop.quit)
            QTimer.singleShot(0, player.play)
            loop.exec()
            self.assertEqual(done.count(), 1)
            self.assertEqual(player._path, DEFAULT_SOUND)

    def test_file_dialog_text_is_readable_in_both_themes(self):
        w = self.c._settings_dialog
        for theme in ('dark', 'light'):
            w._apply_theme(theme)
            dialog = QFileDialog(w, 'Choose', self.temp.name)
            dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
            dialog.setViewMode(QFileDialog.ViewMode.Detail)
            dialog.show()
            APP.processEvents()
            view = dialog.findChild(QTreeView)
            text = QColor(colors(theme)['text']).lightnessF()
            for widget in (view.viewport(), dialog):
                image = widget.grab().toImage()
                background = image.pixelColor(image.width() - 3, image.height() - 3).lightnessF()
                self.assertGreater(abs(text - background), .5, theme)
            dialog.close()

    def test_sound_preview_never_plays_during_capture(self):
        with patch.object(self.c._activation_sound, 'play') as play:
            self.c._state = AppState.RECORDING
            self.c._settings_dialog.sound_preview_requested.emit()
            play.assert_not_called()
            self.c._state = AppState.IDLE
            self.c._settings_dialog.sound_preview_requested.emit()
            play.assert_called_once()

    def test_bottom_center_on_offset_screen(self):
        from unittest.mock import Mock
        screen = Mock()
        screen.geometry.return_value = QRect(1920, 0, 1600, 900)
        screen.availableGeometry.return_value = QRect(1920, 40, 1600, 860)
        with patch('voice_assistant.ui.popup.QApplication.screenAt', return_value=screen):
            self.c._popup._position_on_screen()
        self.assertEqual(self.c._popup.x(), 1920 + (1600 - 260) // 2)
        self.assertEqual(self.c._popup.y(), round(900 * .75) - 52 // 2)

    def test_wayland_positioning_platform_keeps_explicit_overrides(self):
        from voice_assistant.main import configure_qt_platform
        with patch('voice_assistant.main.sys.platform', 'linux'):
            with patch.dict(os.environ, {'XDG_SESSION_TYPE': 'wayland', 'DISPLAY': ':0'}, clear=True):
                configure_qt_platform()
                self.assertEqual(os.environ['QT_QPA_PLATFORM'], 'xcb;wayland')
            with patch.dict(os.environ, {'XDG_SESSION_TYPE': 'wayland', 'DISPLAY': ':0', 'QT_QPA_PLATFORM': 'wayland'}, clear=True):
                configure_qt_platform()
                self.assertEqual(os.environ['QT_QPA_PLATFORM'], 'wayland')
            with patch.dict(os.environ, {'XDG_SESSION_TYPE': 'wayland'}, clear=True):
                configure_qt_platform()
                self.assertNotIn('QT_QPA_PLATFORM', os.environ)

    def test_appearance_saves_instantly_without_model_reload(self):
        w = self.c._settings_dialog
        with patch.object(self.c._whisper, 'load_model') as load:
            w.save.click()
            w.theme.setCurrentIndex(w.theme.findData('light'))
            load.assert_not_called()
        self.assertEqual(w.save.text(), 'Apply & reload')
        self.assertEqual(w.feedback.text(), 'Saved')
        self.assertEqual(self.config.reload().theme, 'light')

    def test_apply_model_reports_loading_then_ready(self):
        w = self.c._settings_dialog
        w.model.setCurrentIndex(w.model.findData('base'))
        with patch.object(self.c._whisper, 'load_model'):
            w.save.click()
        self.assertEqual(w.save.text(), 'Loading…')
        self.assertEqual(self.config.reload().model_name, 'base')
        self.c._whisper.model_loaded.emit()
        APP.processEvents()
        self.assertEqual(w.save.text(), 'Apply & reload')
        self.assertIn('Model ready', w.feedback.text())

    def test_apply_write_failure_is_visible_and_does_not_claim_success(self):
        w = self.c._settings_dialog
        previous = self.c._settings.theme
        with patch.object(self.config, 'save_settings', side_effect=OSError('Disk is full')):
            w.theme.setCurrentIndex(w.theme.findData('light'))
        self.assertEqual(self.c._settings.theme, previous)
        self.assertEqual(w.theme.currentData(), previous)
        self.assertIn('Disk is full', w._error)
        self.assertFalse(w.details.isHidden())
        self.assertEqual(w.save.text(), 'Apply & reload')

    def test_error_details_survive_success_and_open_from_voice_bar(self):
        w = self.c._settings_dialog
        w.navigation.button(4).click()
        self.c._on_transcription_error('GPU ran out of memory. Select a smaller model.')
        self.assertFalse(w.details.isHidden())
        w.hide()
        self.c._popup.message.click()
        self.assertTrue(w.isVisible())
        self.assertIn('smaller model', w._error)
        self.c._on_model_loaded()
        APP.processEvents()
        self.assertFalse(w.details.isHidden())
        self.c._clear_error()
        self.assertTrue(w.details.isHidden())
        self.assertIsNone(self.c._last_error)

    def test_model_apply_failure_is_visible_on_settings_page(self):
        w = self.c._settings_dialog
        w.model.setCurrentIndex(w.model.findData('base'))
        w.navigation.button(4).click()
        with patch.object(self.c._whisper, 'load_model'):
            w.save.click()
        self.c._whisper.model_load_error.emit('Model download failed; check your connection.')
        APP.processEvents()
        self.assertFalse(w.details.isHidden())
        self.assertIn('download failed', w._error)
        self.assertIn('could not load', w.feedback.text())
        self.assertNotEqual(w.save.text(), 'Applied ✓')

    def test_privacy_retention_is_preserved_by_appearance_changes(self):
        w = self.c._settings_dialog
        self.assertEqual(w.retention.currentData(), self.c._settings.audio_retention_hours)
        previous = self.c._settings.audio_retention_hours
        w.theme.setCurrentIndex(w.theme.findData('light'))
        w.save.click()
        self.assertEqual(self.config.reload().audio_retention_hours, previous)

    def test_settings_sections_sync_between_menu_and_rail(self):
        w = self.c._settings_dialog
        w.resize(520, 500)
        APP.processEvents()
        w.settings_section_menu.setCurrentIndex(6)
        self.assertEqual(w.settings_pages.currentIndex(), 6)
        self.assertTrue(w.settings_nav.button(6).isChecked())
        w.resize(920, 660)
        APP.processEvents()
        w.settings_nav.button(2).click()
        self.assertEqual(w.settings_pages.currentIndex(), 2)
        self.assertEqual(w.settings_section_menu.currentIndex(), 2)

    def test_model_advanced_options_are_disclosed_on_demand(self):
        w = self.c._settings_dialog
        self.assertTrue(w.advanced_options.isHidden())
        w.more_models.click()
        self.assertFalse(w.advanced_options.isHidden())
        w.more_models.click()
        self.assertTrue(w.advanced_options.isHidden())

    def test_all_pages_at_minimum_size(self):
        from PySide6.QtWidgets import QScrollArea

        w = self.c._settings_dialog
        for width in (520, 720, 920, 520):
            w.resize(width, 420)
            APP.processEvents()
            compact = width < 820
            self.assertEqual(w.sidebar.width(), 68 if compact else 200)
            self.assertEqual(w.settings_tabs.itemAtPosition(1, 0).widget(), w.settings_nav.button(1))
            self.assertEqual(w.settings_section_menu.isHidden(), not compact)
            self.assertEqual(w.settings_section_rail.isHidden(), compact)
            history_second_row = w.history_actions.itemAtPosition(1, 0)
            library_second_row = w.library_actions.itemAtPosition(1, 0)
            self.assertEqual(history_second_row.widget() if history_second_row else None,
                             w.history_delete if compact else None)
            self.assertEqual(library_second_row.widget() if library_second_row else None,
                             w.library_export if compact else None)
            for i in range(5):
                w.pages.setCurrentIndex(i)
                APP.processEvents()
                page = w.pages.currentWidget()
                scrolls = ([page] if isinstance(page, QScrollArea) else []) + page.findChildren(QScrollArea)
                for scroll in scrolls:
                    self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
            w.pages.setCurrentIndex(0)
            APP.processEvents()
            self.assertGreater(w.pages.currentWidget().verticalScrollBar().maximum(), 0)


if __name__ == '__main__':
    unittest.main()
