"""Short local activation cue; capture starts only after playback finishes."""
from pathlib import Path
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer


class ActivationSound(QObject):
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False
        self._audio = QAudioOutput(self)
        self._audio.setVolume(.4)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        path = Path(__file__).parent.parent / "assets" / "activation.wav"
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.mediaStatusChanged.connect(self._status_changed)
        self._player.errorOccurred.connect(lambda *_: self._finish())
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self._finish)

    def play(self):
        self.stop()
        self._active = True
        # Never let a missing output device or codec prevent dictation.
        self._timeout.start(2500)
        if self._player.error() != QMediaPlayer.Error.NoError:
            self._finish()
            return
        self._player.setPosition(0)
        self._player.play()

    def stop(self):
        self._active = False
        self._timeout.stop()
        self._player.stop()

    def _status_changed(self, status):
        if status in (QMediaPlayer.MediaStatus.EndOfMedia, QMediaPlayer.MediaStatus.InvalidMedia):
            self._finish()

    def _finish(self):
        if self._active:
            self.stop()
            self.finished.emit()
