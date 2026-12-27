"""Qt worker adapter. Inference and model ownership live in core services."""
from __future__ import annotations
import logging
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from voice_assistant.core.model_manager import ModelManager, ModelState

logger = logging.getLogger(__name__)


class _Worker(QRunnable):
    def __init__(self, operation, callback, completed):
        super().__init__()
        self.operation, self.callback, self.completed = operation, callback, completed

    def run(self):
        try:
            value = self.callback()
            self.completed.emit(self.operation, (True, value))
        except Exception as exc:
            self.completed.emit(self.operation, (False, str(exc)))
        finally:
            self.callback = None


class WhisperEngine(QObject):
    recording_saved = Signal(object)
    transcription_complete = Signal(str)
    file_complete = Signal(str)
    file_error = Signal(str)
    transcription_error = Signal(str)
    model_loading = Signal(str)
    model_loaded = Signal()
    model_load_error = Signal(str)
    model_unloaded = Signal()
    state_changed = Signal(str)
    inventory_ready = Signal(object, object)
    shutdown_complete = Signal()
    download_progress = Signal(object, object)
    download_finished = Signal(bool, str)
    installed_ready = Signal(object)
    delete_finished = Signal(bool, str)
    initial_model_suggested = Signal(bool, object)
    _completed = Signal(str, object)

    def __init__(self, parent=None, manager=None):
        super().__init__(parent)
        self.manager = manager or ModelManager()
        self.manager.on_state_changed = lambda state: self.state_changed.emit(state.value)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._busy = False
        self._closing = False
        self._cancelled = False
        from threading import Event
        self._download_cancel = Event()
        self._completed.connect(self._finish)

    @property
    def is_loaded(self):
        return self.manager.state == ModelState.READY

    @property
    def model_name(self):
        return self.manager.name

    @property
    def device(self):
        return self.manager.device

    def _submit(self, operation, callback):
        if self._busy or self._closing:
            signal = self.file_error if operation == 'file' else self.transcription_error if operation == 'transcribe' else self.model_load_error
            signal.emit('Model is busy or shutting down.')
            return
        self._busy = True
        self._cancelled = False
        self._pool.start(_Worker(operation, callback, self._completed))

    @staticmethod
    def installed_models():
        from voice_assistant.core.backend_registry import installed_models
        return installed_models()

    def suggest_initial_model(self):
        """Inspect caches and compatible hardware off the UI thread, without network I/O."""
        def suggest():
            installed = self.installed_models()
            self.installed_ready.emit(installed)
            from voice_assistant.core.hardware_manager import HardwareManager
            from voice_assistant.core.backend_registry import auto_choice
            info = HardwareManager().detect()
            engine, name = auto_choice(installed, info)
            return (engine, name, name in installed[engine])
        self._submit('suggest', suggest)

    def load_model(self, model_name, device, fp16, force=False, backend=None, startup=False):
        def load():
            from voice_assistant.core.backend_registry import BACKENDS, auto_choice, startup_choice
            from voice_assistant.core.hardware_manager import HardwareManager
            from voice_assistant.speech.model_advisor import select_installed_model
            installed = self.installed_models()
            self.installed_ready.emit(installed)
            selected_backend, selected_device, selected_model = backend, device, model_name
            if startup:
                info = HardwareManager().detect()
                selected_backend, selected_model, selected_device = startup_choice(
                    installed, info, backend, device, model_name)
            elif backend == 'auto':
                hardware = HardwareManager()
                # A deliberate reload retries the GPU after a transient driver/suspend failure.
                hardware.failed_gpu = self.manager.hardware.failed_gpu and not force
                info = hardware.detect()
                if hardware.failed_gpu:
                    from dataclasses import replace
                    info = replace(info, cuda=False)
                selected_backend, selected_model = auto_choice(installed, info, device, model_name)
            if selected_backend == 'whistle':
                if selected_device == 'cuda':
                    raise RuntimeError('Whistle is CPU-only. Choose Auto / CPU or the OpenAI Whisper GPU engine.')
                selected_device, selected_model = 'cpu', 'whistle'
            if selected_backend is not None:
                self.manager.configure_backend(selected_backend)
            if force:
                self.manager.hardware.failed_gpu = False
            info = self.manager.hardware.detect(refresh=True)
            catalog = self.manager.backend.installed_models()
            if selected_model == 'auto':
                selected_model = select_installed_model(catalog, info, selected_device,
                                                       gpu=info.cuda and selected_device != 'cpu')
            self.inventory_ready.emit(info, catalog)
            try:
                self.manager.load(selected_model, selected_device,
                                  fp16 if backend != 'auto' else False, force=force)
            except Exception as exc:
                if not startup or selected_backend == 'whistle' or 'whistle' not in installed.get('whistle', {}):
                    raise
                logger.warning('GPU startup load failed; using offline Whistle: %s', exc)
                self.manager.configure_backend('whistle')
                self.manager.load('whistle', 'cpu', False)
                self.manager.hardware.selection_notice = 'GPU model unavailable; using Whistle on CPU.'
            else:
                if startup and selected_backend == 'whistle' and backend != 'whistle':
                    self.manager.hardware.selection_notice = 'No fitting GPU model ready; using Whistle on CPU.'
        self.model_loading.emit(f"Loading installed model '{model_name}'…")
        self._submit('load', load)

    def download_model(self, name, backend=None):
        if self._busy or self._closing:
            self.download_finished.emit(False, "Model is busy or shutting down.")
            return
        self._download_cancel.clear()
        def install():
            from voice_assistant.core.model_download import download_model
            from voice_assistant.core.transcription_engine import WhisperBackend
            from voice_assistant.core.backend_registry import BACKENDS
            selected = backend or ('whistle' if name == 'whistle' else 'whisper')
            choices = BACKENDS
            if selected not in choices or (name == 'whistle') != (selected == 'whistle'):
                raise ValueError('Choose a supported model and engine.')
            target = choices[selected]()
            if hasattr(target, 'download'):
                target.download(name, self.download_progress.emit, self._download_cancel)
            else:
                download_model(name, target.cache_dir, self.download_progress.emit, self._download_cancel)
            self.inventory_ready.emit(self.manager.hardware.detect(), target.installed_models())
            self.installed_ready.emit(self.installed_models())
            return name
        self._submit("download", install)

    def delete_model(self, backend, name):
        if self._busy or self._closing:
            self.delete_finished.emit(False, 'Model is busy or shutting down.')
            return

        def remove():
            from voice_assistant.core.backend_registry import BACKENDS
            choices = BACKENDS
            if backend not in choices:
                raise ValueError('Unsupported model engine.')
            if (self.manager.state == ModelState.READY and self.manager.name == name
                    and isinstance(self.manager.backend, choices[backend])):
                raise RuntimeError('Release model memory before deleting the active model.')
            target = choices[backend]()
            path = target.installed_models().get(name)
            if path is None:
                raise RuntimeError('Model is no longer installed.')
            # Only remove catalogued paths inside the expected cache, never a symlink.
            if path.is_symlink() or path.parent.resolve() != target.cache_dir.resolve():
                raise RuntimeError('Cannot delete a model outside its cache.')
            path.unlink()
            self.installed_ready.emit(self.installed_models())
            return f'Deleted {backend} · {name}.'

        self._submit('delete', remove)

    def cancel_download(self):
        self._download_cancel.set()

    def unload_model(self):
        self.model_loading.emit('Releasing model-owned resources…')
        self._submit('unload', self.manager.unload)

    def transcribe(self, audio_path, language='auto', storage=None):
        def process():
            if storage is not None:
                path = storage.save_recording(audio_path)
                self.recording_saved.emit(path)
            # NumPy capture stays in memory: no WAV decode or second audio copy.
            return self.manager.transcribe(audio_path, language)
        self._submit('transcribe', process)

    def transcribe_file(self, path, language='auto'):
        """Decode a verified 16-kHz mono WAV away from the UI thread."""
        def process():
            import soundfile as sf
            info = sf.info(str(path))
            if info.format != 'WAV' or info.samplerate != 16000 or info.channels != 1:
                raise ValueError('Choose a mono 16 kHz WAV file. Other audio formats are not supported yet.')
            audio, _ = sf.read(str(path), dtype='float32')
            return self.manager.transcribe(audio, language)
        self._submit('file', process)

    def cancel(self):
        self._cancelled = True
        self.manager.cancel()

    def shutdown(self):
        if self._closing:
            return
        self._closing = True
        self.cancel_download()
        self.cancel()
        if not self._busy:
            self._start_shutdown()

    def _start_shutdown(self):
        self._busy = True
        self._pool.start(_Worker('shutdown', self.manager.unload, self._completed))

    @Slot(str, object)
    def _finish(self, operation, outcome):
        self._busy = False
        ok, value = outcome
        if operation == 'shutdown':
            self.shutdown_complete.emit()
            return
        if self._closing:
            self._start_shutdown()
            return
        if operation == 'suggest':
            self.initial_model_suggested.emit(ok, value)
        elif operation == 'download':
            self.download_finished.emit(ok, value)
        elif operation == 'delete':
            self.delete_finished.emit(ok, value)
        elif operation == 'file':
            (self.file_error if self._cancelled or not ok else self.file_complete).emit(
                'Transcription cancelled.' if self._cancelled else value)
        elif operation == 'transcribe':
            if self._cancelled:
                self.transcription_error.emit('Transcription cancelled.')
            elif ok:
                self.transcription_complete.emit(value)
            else:
                self.transcription_error.emit(value)
        elif ok:
            (self.model_loaded if operation == 'load' else self.model_unloaded).emit()
        else:
            self.model_load_error.emit(value)

    def load_model_sync(self, model_name, device, fp16):
        self.manager.load(model_name, device, fp16)

    def transcribe_sync(self, audio_path):
        return self.manager.transcribe(audio_path)
