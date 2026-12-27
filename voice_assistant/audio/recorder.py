"""Qt signal adapter for the framework-independent audio engine."""
from PySide6.QtCore import QObject, Signal, QTimer
from voice_assistant.core.audio_engine import AudioEngine


class AudioRecorder(QObject):
    audio_level_changed = Signal(float)
    recording_finished = Signal(object)
    recording_error = Signal(str)

    def __init__(self, sample_rate=16000, parent=None, engine=None):
        super().__init__(parent)
        self.engine = engine or AudioEngine(sample_rate)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(25)
        self._poll_timer.timeout.connect(self._emit_level)

    @property
    def sample_rate(self):
        return self.engine.sample_rate

    @property
    def is_recording(self):
        return self.engine.is_recording

    def start_recording(self):
        if self.is_recording:
            return
        try:
            self.engine.start()
            self._poll_timer.start()
        except Exception as exc:
            self.recording_error.emit(str(exc))

    def stop_recording(self):
        if not self.is_recording:
            return
        self._poll_timer.stop()
        try:
            audio = self.engine.stop()
        except Exception as exc:
            self.recording_error.emit(str(exc))
        else:
            self.recording_finished.emit(audio)

    def cancel_recording(self):
        self._poll_timer.stop()
        try:
            self.engine.cancel()
        except Exception:
            self.recording_error.emit("Could not close the microphone cleanly.")

    def _emit_level(self):
        if self.engine.error:
            error = self.engine.error
            self.cancel_recording()
            self.recording_error.emit(error)
        else:
            self.audio_level_changed.emit(self.engine.level)
