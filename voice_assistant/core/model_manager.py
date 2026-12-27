"""Single owner for model resources; lifecycle and inference share one gate."""
from __future__ import annotations
from enum import Enum
from threading import Lock, Event
import gc
import logging
from typing import Any
from voice_assistant.core.hardware_manager import HardwareManager
from voice_assistant.core.transcription_engine import TranscriptionBackend, WhisperBackend

logger = logging.getLogger(__name__)


class ModelState(str, Enum):
    UNLOADED = 'unloaded'
    LOADING = 'loading'
    READY = 'ready'
    UNLOADING = 'unloading'
    ERROR = 'error'


class Cancelled(RuntimeError):
    pass


class ModelManager:
    def __init__(self, backend: TranscriptionBackend | None = None, hardware=None):
        from voice_assistant.core.whistle_backend import WhistleBackend
        self.backend = backend or WhistleBackend()
        self.hardware = hardware or HardwareManager(backend='whistle' if isinstance(self.backend, WhistleBackend) else 'whisper')
        self.on_state_changed = lambda state: None
        self.state = ModelState.UNLOADED
        self.name = ''
        self.device = ''
        self.fp16 = False
        self.mode = 'auto'
        self._model: Any = None
        self._gate = Lock()
        self._cancel = Event()

    @property
    def state(self) -> ModelState:
        return self._state

    @state.setter
    def state(self, value: ModelState) -> None:
        self._state = value
        self.on_state_changed(value)

    @property
    def compute_type(self):
        from voice_assistant.core.whistle_backend import WhistleBackend
        if isinstance(self.backend, WhistleBackend):
            return 'int8/quantized'
        return 'fp16' if self.fp16 else 'fp32'

    def _enter(self):
        if not self._gate.acquire(blocking=False):
            raise RuntimeError('Model is busy; wait for the current operation to finish.')

    def _release(self):
        self.state = ModelState.UNLOADING
        if self._model is not None and hasattr(self._model, 'close'):
            self._model.close()
        self._model = None
        self.name = self.device = ''
        gc.collect()
        self.hardware.release_cache()
        self.state = ModelState.UNLOADED

    def load(self, name: str, mode: str, fp16: bool = False, force=False):
        self._enter()
        loading_gpu = False
        try:
            self.mode = mode
            device = self.hardware.select(mode)
            precision = fp16 and device == 'cuda'
            if not force and self.state == ModelState.READY and (self.name, self.device, self.fp16) == (name, device, precision):
                return
            # Do not discard a good model for a selection that is not installed.
            if name not in self.backend.installed_models():
                raise RuntimeError(f"Model '{name}' is not installed. Open Models to download it; no automatic download was attempted.")
            self._release()
            self.state = ModelState.LOADING
            loading_gpu = device == 'cuda'
            retry_cpu = False
            try:
                self._model = self.backend.load(name, device)
            except Exception:
                if device != 'cuda' or mode != 'auto':
                    raise
                retry_cpu = True
            if retry_cpu:
                self.hardware.failed_gpu = True
                gc.collect()
                self.hardware.release_cache()
                device, precision = 'cpu', False
                loading_gpu = False
                self.hardware.selection_notice = 'GPU model loading failed; using Whistle on CPU.'
                name = self._cpu_fallback_name(name)
                self._model = self.backend.load(name, device)
            self.name, self.device, self.fp16 = name, device, precision
            self.state = ModelState.READY
            logger.info('event=model_ready model=%s device=%s', name, device)
        except Exception as exc:
            if self._model is None:
                self.state = ModelState.ERROR
            if loading_gpu:
                self.hardware.failed_gpu = True
                raise RuntimeError('GPU model loading failed. Select Whistle for CPU inference, or repair the GPU runtime in Models. ' + str(exc)) from None
            raise
        finally:
            self._gate.release()

    def _cpu_fallback_name(self, name):
        if isinstance(self.backend, WhisperBackend):
            from voice_assistant.core.whistle_backend import WhistleBackend
            fallback = WhistleBackend()
            if not fallback.installed_models():
                raise RuntimeError('GPU failed. Download Whistle in Models to enable offline CPU fallback.')
            self.backend = fallback
            self.hardware.backend = 'whistle'
            return 'whistle'
        return name

    def configure_backend(self, name):
        from voice_assistant.core.backend_registry import BACKENDS
        engines = BACKENDS
        if name not in engines:
            raise ValueError('Unsupported transcription engine')
        desired = engines[name]
        if type(self.backend) is desired:
            return
        self._enter()
        try:
            self._release()
            self.backend = desired()
            self.hardware = HardwareManager(backend=name)
        finally:
            self._gate.release()

    def unload(self):
        self._enter()
        try:
            self._release()
        finally:
            self._gate.release()

    def cancel(self):
        self._cancel.set()
        if self._model is not None and hasattr(self._model, 'cancel'):
            self._model.cancel()
            self.state = ModelState.ERROR

    def transcribe(self, audio, language='auto') -> str:
        self._enter()
        try:
            if self._model is None:
                raise RuntimeError('Model is not loaded.')
            if self.device == "cuda" and self.hardware.failed_gpu:
                raise RuntimeError("GPU inference previously failed. Select Whistle for CPU inference, or repair the GPU runtime in Models.")
            self._cancel.clear()
            retry_cpu = False
            try:
                text = self.backend.transcribe(self._model, audio, self.fp16, language)
            except Exception:
                if self._cancel.is_set():
                    raise Cancelled('Transcription cancelled.') from None
                if self.device != 'cuda':
                    self.state = ModelState.ERROR
                    raise RuntimeError('Local inference failed. Reload the model.') from None
                self.hardware.failed_gpu = True
                if self.mode != 'auto':
                    self.state = ModelState.ERROR
                    raise RuntimeError('GPU inference failed. Select Whistle for CPU inference or repair the GPU runtime in Models.') from None
                if self._cancel.is_set():
                    raise Cancelled('Transcription cancelled.')
                retry_cpu = True
            if retry_cpu:
                name = self.name
                self._release()
                self.state = ModelState.LOADING
                self.hardware.selection_notice = 'GPU inference failed; retried this recording on CPU.'
                try:
                    name = self._cpu_fallback_name(name)
                    self._model = self.backend.load(name, 'cpu')
                    self.name, self.device, self.fp16 = name, 'cpu', False
                    self.state = ModelState.READY
                    text = self.backend.transcribe(self._model, audio, False, language)
                except Exception:
                    self._release()
                    self.state = ModelState.ERROR
                    raise RuntimeError('GPU and CPU recovery failed. Reload the model.') from None
            if self._cancel.is_set():
                raise Cancelled('Transcription cancelled.')
            if not text:
                raise RuntimeError('No speech recognized. Check your microphone and try again.')
            return text
        finally:
            self._gate.release()
