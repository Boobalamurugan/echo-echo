"""New Control Center flows without a physical microphone or model download."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEventLoop, QTimer, Qt, QPoint
from PySide6.QtTest import QTest
import numpy as np
import soundfile as sf
from voice_assistant.speech.whisper_engine import WhisperEngine
from voice_assistant.history import HistoryRepository
from voice_assistant.library import LibraryRepository
from voice_assistant.settings import Settings
from voice_assistant.ui.control_center import ControlCenter
from voice_assistant.ui.theme import colors, stylesheet


class RedesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_restrained_green_theme(self):
        self.assertEqual(colors('dark')['bg'], '#121914')
        self.assertEqual(colors('dark')['sidebar'], '#0F1511')
        self.assertEqual(colors('dark')['surface'], '#1C2720')
        self.assertEqual(colors('dark')['brand_lime'], '#A3FF12')
        self.assertEqual(colors('dark')['accent'], '#A3FF12')
        self.assertEqual(colors('dark')['primary'], '#8BBF86')
        self.assertEqual(colors('dark')['on_primary'], '#102016')
        self.assertEqual(colors('light')['bg'], '#F5F8F4')
        self.assertEqual(colors('light')['sidebar'], '#EAF0E9')
        self.assertEqual(colors('light')['surface'], '#FFFFFF')
        self.assertEqual(colors('light')['primary'], '#336B3E')
        self.assertEqual(colors('light')['on_primary'], '#FFFFFF')
        for mode in ('dark', 'light'):
            css = stylesheet(mode)
            self.assertIn(colors(mode)['primary'], css)
            self.assertIn(colors(mode)['accent'], css)
            self.assertIn('QComboBox::down-arrow', css)

    def test_light_and_dark_theme_components(self):
        from voice_assistant.ui.popup import FloatingPopup
        from voice_assistant.ui.tray import SystemTrayManager
        from voice_assistant.ui.onboarding import OnboardingDialog

        window = ControlCenter(Settings(theme='light'))
        self.assertIn('#F5F8F4', window.styleSheet())
        self.assertIn('#EAF0E9', window.styleSheet())
        window.theme.setCurrentIndex(window.theme.findData('dark'))
        self.assertEqual(window.theme.currentData(), 'dark')

        popup = FloatingPopup(theme='light')
        popup.show_recording()
        self.assertEqual(popup._theme_mode, 'light')
        popup.set_theme('dark')
        self.assertEqual(popup._theme_mode, 'dark')
        popup.show_transcribing()
        self.assertEqual(popup.state, 'processing')
        popup.show_error('mic error')
        self.assertEqual(popup.state, 'error')
        popup.hide()

        tray = SystemTrayManager(theme='light')
        self.assertIn('#FFFFFF', tray._menu.styleSheet())
        tray.set_theme('dark')
        self.assertIn('#1C2720', tray._menu.styleSheet())

        guide = OnboardingDialog(theme='light')
        self.assertEqual(guide.pages.count(), 4)
        guide.next_btn.click()
        self.assertEqual(guide.pages.currentIndex(), 1)
        guide.deleteLater()
        popup.deleteLater()
        window.deleteLater()

    def test_history_empty_and_no_results_states(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wav = root / '2026-01-01_01-00-00.wav'
            wav.write_bytes(b'RIFF')
            wav.with_suffix('.json').write_text(json.dumps(dict(
                timestamp='2026-01-01T01:00:00+00:00',
                duration_seconds=8.0,
                transcription='Meeting notes about Wayland',
                status='success',
            )))
            window = ControlCenter(Settings())
            window.history_store = HistoryRepository(root)
            window.refresh_history()
            for _ in range(50):
                self.app.processEvents()
                if window.history_list.count() > 0:
                    break
                QTest.qWait(10)
            self.assertFalse(window.history_list.isHidden())
            self.assertTrue(window.history_empty.isHidden())
            self.assertTrue(window.history_no_results.isHidden())
            window.history_search.setText('nonexistent-xyz')
            for _ in range(50):
                self.app.processEvents()
                if not window.history_no_results.isHidden():
                    break
                QTest.qWait(10)
            self.assertFalse(window.history_no_results.isHidden())
            self.assertTrue(window.history_empty.isHidden())
            window.deleteLater()

    def test_five_destinations_and_sections(self):
        window = ControlCenter(Settings())
        self.assertEqual(window.pages.count(), 5)
        self.assertEqual([window.navigation.button(i).accessibleName() for i in range(5)],
                         ['Home', 'History', 'Library', 'Models', 'Settings'])
        for i in range(5):
            window.navigation.button(i).click()
            self.assertEqual(window.pages.currentIndex(), i)
        self.assertEqual(window.settings_pages.count(), 9)

    def test_help_links_open_the_guide(self):
        from PySide6.QtWidgets import QPushButton
        from voice_assistant.ui.help_links import SHORTCUT_GUIDE_URL

        window = ControlCenter(Settings())
        page = window.settings_pages.widget(window.sections.index('Help'))
        with patch('voice_assistant.ui.control_center.QDesktopServices.openUrl', return_value=True) as opened:
            for link in page.findChildren(QPushButton):
                link.click()
        urls = [call.args[0].toString() for call in opened.call_args_list]
        self.assertEqual(len(urls), 4)
        self.assertEqual(urls[0], SHORTCUT_GUIDE_URL)

    def test_setup_guide_explains_wayland_shortcut(self):
        from PySide6.QtWidgets import QPushButton
        from voice_assistant.ui.onboarding import OnboardingDialog

        for needed in (True, False):
            guide = OnboardingDialog(needs_shortcut_setup=needed)
            asked = []
            guide.shortcut_help_requested.connect(lambda: asked.append(True))
            links = [b for b in guide.findChildren(QPushButton) if b.text() == 'Show me how']
            self.assertEqual(len(links), int(needed))
            for link in links:
                link.click()
            self.assertEqual(len(asked), int(needed))

    def test_settings_tabs_and_full_row_toggle(self):
        window = ControlCenter(Settings())
        window.show()
        window.navigation.button(4).click()
        self.app.processEvents()
        self.assertEqual(window.settings_pages.currentIndex(), 0)
        row = window.launch_on_startup.parentWidget()
        before = window.launch_on_startup.isChecked()
        QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(40, row.height() // 2))
        self.assertNotEqual(window.launch_on_startup.isChecked(), before)
        window.settings_nav.button(6).click()
        self.assertEqual(window.settings_pages.currentIndex(), 6)
        window.hide()

    def test_recording_states_and_error_details(self):
        window = ControlCenter(Settings())
        window.update_runtime('MODEL_UNLOADED', '', '')
        self.assertTrue(window.setup.isVisibleTo(window.pages.widget(0)))
        window.update_runtime('IDLE', 'whistle', 'cpu')
        self.assertEqual(window.record.text(), 'Start recording')
        window.update_runtime('RECORDING', 'whistle', 'cpu')
        self.assertEqual(window.record.text(), 'Stop recording')
        window.update_runtime('TRANSCRIBING', 'whistle', 'cpu')
        self.assertFalse(window.record.isEnabled())
        window.show_error('technical detail')
        self.assertEqual(window._error, 'technical detail')
        window.clear_error()
        window.show_transcription('Hello!')
        self.assertTrue(window.copy_result.isEnabled())

    def test_history_uses_existing_sidecar_and_deletes_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wav = root / '2026-01-01_01-00-00.wav'
            wav.write_bytes(b'RIFF')
            sidecar = wav.with_suffix('.json')
            sidecar.write_text(json.dumps(dict(timestamp='2026-01-01T01:00:00+00:00',
                duration_seconds=12.4, transcription='Hello world', status='success')))
            repo = HistoryRepository(root)
            self.assertEqual(repo.list()[0].text, 'Hello world')
            destination = root / 'export.txt'
            repo.export(repo.list()[0], destination)
            self.assertEqual(destination.read_text(), 'Hello world')
            repo.delete(repo.list()[0])
            self.assertFalse(wav.exists())
            self.assertEqual(repo.list(), [])

    def test_file_transcription_runs_in_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'speech.wav'
            sf.write(path, np.zeros(16000, dtype=np.float32), 16000)
            class Manager:
                def transcribe(self, audio, language):
                    self.sample_count = len(audio)
                    return 'Decoded locally'
            manager = Manager()
            engine = WhisperEngine(manager=manager)
            result = []
            loop = QEventLoop()
            engine.file_complete.connect(lambda text: (result.append(text), loop.quit()))
            engine.file_error.connect(lambda message: (result.append(message), loop.quit()))
            engine.transcribe_file(path)
            QTimer.singleShot(5000, loop.quit)
            loop.exec()
            self.assertEqual(result, ['Decoded locally'])
            self.assertEqual(manager.sample_count, 16000)

    def test_library_index_persists_without_copying_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = LibraryRepository(directory)
            entries = [dict(path='/tmp/example.wav', text='test', status='Completed')]
            repo.save(entries)
            self.assertEqual(repo.list(), entries)


if __name__ == '__main__':
    unittest.main()
