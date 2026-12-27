"""Short local activation cue; capture starts only after playback finishes."""
from pathlib import Path
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

DEFAULT_SOUND = Path(__file__).parent.parent / "assets" / "activation.wav"
MAX_DURATION_MS = 2500


class ActivationSound(QObject):
    finished = Signal()
    unplayable = Signal()  # The chosen file failed; the default sound replaces it.

    def __init__(self, parent=None, custom_path=""):
        super().__init__(parent)
        self._active = False
        self._path = None
        self._custom_path = ""
        self._rejected = False
        self._audio = QAudioOutput(self)
        self._audio.setVolume(.4)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        self._player.mediaStatusChanged.connect(self._status_changed)
        self._player.errorOccurred.connect(lambda *_: self._failed())
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self._finish)
        self.set_custom_path(custom_path)

    def set_custom_path(self, path):
        """Use the user's audio file, or the default sound when path is empty."""
        self._custom_path = path
        self._rejected = False
        if not self._active:  # A cue that is already playing must still finish.
            self._load(self._wanted_path())

    def _wanted_path(self):
        if self._custom_path and not self._rejected and Path(self._custom_path).is_file():
            return Path(self._custom_path)
        return DEFAULT_SOUND

    def _load(self, path):
        if path != self._path:
            self._path = path
            self._player.setSource(QUrl.fromLocalFile(str(path)))

    def play(self):
        self.stop()
        self._load(self._wanted_path())
        self._active = True
        # Never let a missing output device, codec or long file prevent dictation.
        self._timeout.start(MAX_DURATION_MS)
        if self._player.error() != QMediaPlayer.Error.NoError:
            self._failed()
            return
        self._player.setPosition(0)
        self._player.play()

    def stop(self):
        self._active = False
        self._timeout.stop()
        self._player.stop()

    def _status_changed(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._finish()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._failed()

    def _failed(self):
        if self._path == DEFAULT_SOUND:
            self._finish()
            return
        # Leave the player's own callback before replacing its source.
        failed = self._path
        QTimer.singleShot(0, lambda: self._fall_back(failed))

    def _fall_back(self, failed):
        if self._path != failed:
            return
        self._rejected = True
        self._load(DEFAULT_SOUND)
        self.unplayable.emit()
        if self._active:
            self._player.play()

    def _finish(self):
        if self._active:
            self.stop()
            self.finished.emit()
