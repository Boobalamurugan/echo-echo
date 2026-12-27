"""Regression contracts; these are not real desktop or clean-install tests."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from voice_assistant.core.model_download import download_model
from voice_assistant.settings import Settings
from voice_assistant.ipc import send_command


class Downloads(unittest.TestCase):
    def setUp(self):
        self.data = b'checkpoint-fixture'
        self.registry = {'base': 'https://example.test/' + hashlib.sha256(self.data).hexdigest() + '/base.pt'}
        self.cancel = Event()

    def response(self, data=None, length=None):
        stream = io.BytesIO(self.data if data is None else data)
        stream.headers = {'Content-Length': str(len(self.data) if length is None else length)}
        return Mock(return_value=stream)

    def test_verified_install_is_atomic_and_reports_size(self):
        with TemporaryDirectory() as directory:
            updates = []
            path = download_model('base', Path(directory), lambda *v: updates.append(v), self.cancel, self.registry, self.response())
            self.assertEqual(path.read_bytes(), self.data)
            self.assertEqual(updates[-1], (len(self.data), len(self.data)))
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_corrupt_download_preserves_previous_model(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'base.pt'
            path.write_bytes(b'previous')
            with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
                download_model('base', Path(directory), Mock(), self.cancel, self.registry, self.response(b'bad', 3))
            self.assertEqual(path.read_bytes(), b'previous')
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_interruption_and_retry(self):
        with TemporaryDirectory() as directory:
            cache = Path(directory)
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                download_model('base', cache, Mock(), self.cancel, self.registry, self.response(b'short'))
            self.assertEqual(list(cache.iterdir()), [])
            download_model('base', cache, Mock(), self.cancel, self.registry, self.response())
            self.assertEqual((cache / 'base.pt').read_bytes(), self.data)

    def test_cancel_cleans_temporary_file(self):
        with TemporaryDirectory() as directory:
            def progress(*_):
                self.cancel.set()
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                download_model('base', Path(directory), progress, self.cancel, self.registry, self.response())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_disk_failure_never_installs(self):
        with TemporaryDirectory() as directory, patch('voice_assistant.core.model_download.os.replace', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(RuntimeError, 'free disk'):
                download_model('base', Path(directory), Mock(), self.cancel, self.registry, self.response())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_unknown_provider_cannot_trigger_network(self):
        opener = Mock()
        with self.assertRaises(ValueError):
            download_model('custom/repository', Path('/unused'), Mock(), self.cancel, self.registry, opener)
        opener.assert_not_called()


class DistributionContracts(unittest.TestCase):
    def test_package_glibc_guard_rejects_newer_binaries(self):
        script = Path(__file__).parents[1] / 'scripts/package-deb.py'
        spec = importlib.util.spec_from_file_location('package_deb_test', script)
        package_deb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(package_deb)
        with TemporaryDirectory() as directory:
            binary = Path(directory) / 'echo-echo'
            binary.write_bytes(b'\x7fELFfake')
            with patch.object(package_deb.subprocess, 'run', return_value=Mock(stdout='GLIBC_2.35')):
                package_deb.check_glibc_baseline(Path(directory))
            with patch.object(package_deb.subprocess, 'run', return_value=Mock(stdout='GLIBC_2.43')):
                with self.assertRaisesRegex(SystemExit, 'requires GLIBC_2.43'):
                    package_deb.check_glibc_baseline(Path(directory))

    def test_missing_ipc_ack_is_failure(self):
        with patch('voice_assistant.ipc.QLocalSocket') as socket:
            socket.return_value.waitForConnected.return_value = True
            socket.return_value.waitForReadyRead.return_value = False
            ok, message = send_command('show')
            self.assertFalse(ok)
            self.assertIn('acknowledge', message)

    def test_bundled_defaults_match_dataclass(self):
        defaults = json.loads((Path(__file__).parents[1] / 'voice_assistant/config/config.json').read_text())
        self.assertEqual(Settings.from_dict(defaults), Settings())
        self.assertTrue(Settings().automatic_clipboard)
        self.assertFalse(Settings().start_minimized)

class LinuxStartup(unittest.TestCase):
    def test_enable_disable_only_touches_owned_entry(self):
        from voice_assistant.platform.linux import LinuxAdapter
        with TemporaryDirectory() as directory, patch.dict('os.environ', {'XDG_CONFIG_HOME': directory}):
            adapter = LinuxAdapter()
            adapter.set_autostart(True)
            target = Path(directory) / 'autostart/io.github.navee.echo.desktop'
            self.assertIn('Terminal=false', target.read_text())
            unrelated = target.parent / 'other.desktop'
            unrelated.write_text('preserve')
            adapter.set_autostart(False)
            self.assertFalse(target.exists())
            self.assertEqual(unrelated.read_text(), 'preserve')

    def test_failed_startup_write_preserves_previous_entry(self):
        from voice_assistant.platform.linux import LinuxAdapter
        with TemporaryDirectory() as directory, patch.dict('os.environ', {'XDG_CONFIG_HOME': directory}):
            adapter = LinuxAdapter()
            adapter.set_autostart(True)
            target = Path(directory) / 'autostart/io.github.navee.echo.desktop'
            original = target.read_text()
            with patch('voice_assistant.platform.linux.os.replace', side_effect=OSError('full')):
                with self.assertRaises(OSError):
                    adapter.set_autostart(True)
            self.assertEqual(target.read_text(), original)
            self.assertEqual(list(target.parent.iterdir()), [target])

class InstanceOwnership(unittest.TestCase):
    def test_second_server_cannot_replace_first_socket(self):
        from PySide6.QtCore import QCoreApplication
        from voice_assistant.ipc import CommandServer
        app = QCoreApplication.instance() or QCoreApplication([])
        with TemporaryDirectory() as directory, patch('voice_assistant.ipc.tempfile.gettempdir', return_value=directory):
            first, second = CommandServer(), CommandServer()
            try:
                self.assertTrue(first.start())
                self.assertFalse(second.start())
                self.assertTrue(first._server.isListening())
                first.stop()
                self.assertTrue(second.start())
            finally:
                first.stop()
                second.stop()
