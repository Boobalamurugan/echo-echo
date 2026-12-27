"""Bounded mono float32 capture. No Qt or UI dependencies."""
from __future__ import annotations

from threading import Lock
import numpy as np
import sounddevice as sd


class AudioEngine:
    def __init__(self, sample_rate: int = 16000, device: int | None = None,
                 max_seconds: int = 300, backend=sd) -> None:
        if sample_rate != 16000:
            raise ValueError("Whisper capture requires 16000 Hz")
        self.sample_rate = sample_rate
        self.device = device
        self.max_samples = sample_rate * max_seconds
        self.backend = backend
        self._lock = Lock()
        self._stream = None
        self._frames: list[np.ndarray] = []
        self._samples = 0
        self.level = 0.0
        self.error: str | None = None

    def list_devices(self) -> list[tuple[int, str]]:
        return [(i, d['name']) for i, d in enumerate(self.backend.query_devices())
                if d['max_input_channels'] > 0]

    @property
    def is_recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        if self.is_recording:
            raise RuntimeError("A recording is already active")
        self._frames.clear()
        self._samples = 0
        self.level = 0.0
        self.error = None
        stream = None
        try:
            self.backend.check_input_settings(device=self.device, channels=1,
                dtype='float32', samplerate=self.sample_rate)
            stream = self.backend.InputStream(device=self.device, samplerate=self.sample_rate,
                channels=1, dtype='float32', blocksize=400, callback=self._callback,
                finished_callback=self._finished)
            self._stream = stream
            stream.start()
        except Exception:
            self._stream = None
            if stream is not None:
                stream.close()
            self._frames.clear()
            raise RuntimeError("Microphone unavailable. Check the selected input and permissions.") from None

    def _callback(self, data, frames, time_info, status) -> None:
        with self._lock:
            if status:
                self.error = "Audio input overflow or device error; please record again."
                return
            if self._samples + len(data) > self.max_samples:
                self.error = "Recording limit reached (5 minutes). Stop and record a shorter segment."
                return
            block = data[:, 0].copy()
            self._frames.append(block)
            self._samples += len(block)
            self.level = min(float(np.sqrt(np.mean(block * block))) * 5, 1.0)

    def _finished(self) -> None:
        if self._stream is not None:
            self.error = "Microphone stopped unexpectedly. Reconnect it and try again."

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()

    def stop(self) -> np.ndarray:
        try:
            self._close()
            with self._lock:
                if self.error:
                    raise RuntimeError(self.error)
                if not self._frames:
                    raise RuntimeError("Empty recording — no audio captured.")
                return np.concatenate(self._frames)
        finally:
            self._frames.clear()
            self._samples = 0
            self.level = 0.0

    def cancel(self) -> None:
        try:
            self._close()
        finally:
            self._frames.clear()
            self._samples = 0
            self.level = 0.0
