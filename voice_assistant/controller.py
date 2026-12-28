"""Application controller — central coordinator.

Implements the state machine that drives the entire recording →
transcription → clipboard flow.  Wires all component signals/slots
together and manages lifecycle.
"""

from __future__ import annotations

import logging
from enum import Enum, auto
from dataclasses import replace
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, QTimer, Slot, Qt
from PySide6.QtWidgets import QApplication

from voice_assistant.audio.recorder import AudioRecorder
from voice_assistant.audio.storage import AudioStorage
from voice_assistant.clipboard import ClipboardManager
from voice_assistant.config import ConfigManager
from voice_assistant.core.audio_engine import SoundSystemUnavailable
from voice_assistant.hotkeys import HotkeyManager
from voice_assistant.platform import get_platform
from voice_assistant.ipc import CommandServer, COMMAND_SHOW, send_command
from voice_assistant.settings import Settings
from voice_assistant.speech.whisper_engine import WhisperEngine
from voice_assistant.ui.popup import FloatingPopup
from voice_assistant.ui.activation_sound import ActivationSound
from voice_assistant.ui.settings_dialog import SettingsDialog
from voice_assistant.ui.tray import SystemTrayManager
from voice_assistant.utils import get_user_data_dir, get_user_state_dir, setup_logging

logger = logging.getLogger(__name__)

class AppState(Enum):
    """Application state machine states."""

    INITIALIZING = auto()
    LOADING_MODEL = auto()
    MODEL_UNLOADED = auto()
    IDLE = auto()
    STARTING_RECORDING = auto()
    RECORDING = auto()
    TRANSCRIBING = auto()
    INSERTING_TEXT = auto()
    SHUTTING_DOWN = auto()

class ApplicationController(QObject):
    """Central coordinator that owns all components and manages state.

    Lifecycle:
        1. ``__init__`` loads config, sets up logging, creates components.
        2. ``start()`` begins the hotkey listener, tray, and model loading.
        3. Hotkey toggles between RECORDING and IDLE/TRANSCRIBING.
        4. Results flow through signals back to the popup and clipboard.
    """

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)

        self._closing = False
        self._target = None
        self._last_transcription = ""
        self._hardware_info = None
        self._catalog = {}
        self._platform = get_platform()
        self._last_error = None
        self._runtime_message = ""
        self._microphones_listed = False
        self._sound_error = ""
        self._testing_microphone = False
        self._active_device = ""
        self._state = AppState.INITIALIZING
        self._current_audio_path: Optional[Path] = None
        self._active_file: Optional[str] = None
        self._download_name = None
        self._initial_model_download = False
        self._pending_device = None
        self._resume_reload = False
        self._settings_dialog: Optional[SettingsDialog] = None

        # ── Configuration ─────────────────────────────────────
        self._config_manager = ConfigManager()
        self._settings: Settings = self._config_manager.get_settings()

        # ── Logging ───────────────────────────────────────────
        setup_logging(
            log_level=self._settings.log_level,
            log_dir=get_user_state_dir() / "logs",
        )
        logger.info("Voice Assistant starting…")
        logger.info("Settings: %s", self._settings)

        # ── Components ────────────────────────────────────────
        self._recorder = AudioRecorder(
            sample_rate=self._settings.sample_rate,
            parent=self,
        )

        self._recorder.engine.device = self._settings.microphone_device

        recordings_dir = get_user_data_dir() / self._settings.audio_output_dir
        self._storage = AudioStorage(
            base_dir=recordings_dir,
            retention_hours=self._settings.audio_retention_hours,
            sample_rate=self._settings.sample_rate,
        )

        self._whisper = WhisperEngine(parent=self)
        self._activation_sound = ActivationSound(self, self._settings.activation_sound_path)
        self._activation_sound.finished.connect(self._on_activation_sound_finished)
        self._activation_sound.unplayable.connect(self._on_activation_sound_unplayable)
        self._clipboard = ClipboardManager()
        self._hotkey = HotkeyManager(
            hotkey=self._settings.hotkey,
            parent=self,
        )
        self._command_server = CommandServer(parent=self)

        self._popup = FloatingPopup(
            opacity=self._settings.popup_opacity,
            width=self._settings.popup_width,
            height=self._settings.popup_height,
            theme=self._settings.theme,
        )

        self._tray = SystemTrayManager(
            icon_path=self._settings.tray_icon_path,
            theme=self._settings.theme,
            parent=self,
        )

        self._apply_popup_preferences()
        QApplication.styleHints().colorSchemeChanged.connect(self._on_system_theme_changed)
        self._mic_timer = QTimer(self)
        self._mic_timer.setSingleShot(True)
        self._mic_timer.timeout.connect(self._finish_microphone_test)

        # ── Wire signals/slots ────────────────────────────────
        self._connect_signals()

        # ── Cleanup timer (every hour) ────────────────────────
        self._cleanup_timer = QTimer(self)
        self._cleanup_timer.setInterval(3600 * 1000)  # 1 hour
        self._cleanup_timer.timeout.connect(self._run_cleanup)
        # BOOTTIME advances while Linux is suspended; MONOTONIC does not.
        # A sleep/wake cycle can invalidate CUDA contexts in the worker.
        self._sleep_clock = self._suspend_gap()
        self._resume_timer = QTimer(self)
        self._resume_timer.setInterval(5000)
        self._resume_timer.timeout.connect(self._check_resume)

    # ── Public API ────────────────────────────────────────────

    def start(self) -> bool:
        """Start all background services and load the Whisper model."""
        # Initial cleanup
        self._run_cleanup()
        self._cleanup_timer.start()
        self._resume_timer.start()

        if not self._command_server.start():
            logger.warning("Echo Echo is already running; exiting this instance.")
            self._cleanup_timer.stop()
            send_command(COMMAND_SHOW)
            return False

        # Tray
        self._tray.show()
        self._tray.update_status("Loading model…")

        # Hotkey listener
        if not self._hotkey.start():
            self._runtime_message = self._hotkey.error

        # A fresh Auto profile provisions one conservative hardware-appropriate model.
        # Older profiles and explicit user selections remain offline-only.
        if (self._settings.initial_model_setup_pending and
                self._settings.backend == 'auto' and self._settings.model_name == 'auto'):
            self._state = AppState.LOADING_MODEL
            self._runtime_message = 'Checking hardware for the first speech model…'
            self._whisper.suggest_initial_model()
        else:
            self._load_configured_model("Loading speech model", startup=True)
        from PySide6.QtWidgets import QSystemTrayIcon
        if not self._settings.start_minimized or not QSystemTrayIcon.isSystemTrayAvailable():
            self._on_open_settings()
        return True

    def shutdown(self) -> None:
        """Clean up resources before exiting."""
        if self._closing:
            return
        self._closing = True
        self._state = AppState.SHUTTING_DOWN
        self._runtime_message = "Finishing local inference before exit…"
        self._cleanup_timer.stop()
        self._resume_timer.stop()
        self._mic_timer.stop()
        self._activation_sound.stop()
        self._command_server.stop()
        self._hotkey.stop()
        self._recorder.cancel_recording()
        self._whisper.shutdown()

    def _finish_shutdown(self):
        logger.info("event=shutdown_complete")
        if self._settings_dialog is not None:
            self._settings_dialog.hide()
            self._settings_dialog.deleteLater()
        self._popup.hide()
        self._popup.deleteLater()
        self._tray.hide()
        app = QApplication.instance()
        if app:
            app.quit()

    @staticmethod
    def _suspend_gap():
        import time
        if not hasattr(time, 'CLOCK_BOOTTIME'):
            return None
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()

    def _check_resume(self):
        gap = self._suspend_gap()
        if gap is None:
            return
        if self._sleep_clock is not None and gap - self._sleep_clock > 2:
            self._resume_reload = True
        self._sleep_clock = gap
        if self._resume_reload and not self._busy():
            self._resume_reload = False
            if self._settings.device != 'cpu' and self._settings.backend != 'whistle':
                self._load_configured_model('Refreshing GPU after system wake', force=True)

    # ── Signal wiring ─────────────────────────────────────────

    def _connect_signals(self) -> None:
        """Wire all component signals to controller slots."""
        # Hotkey
        self._hotkey.hotkey_activated.connect(self._on_hotkey)
        self._command_server.toggle_requested.connect(self.toggle_recording)
        self._command_server.quit_requested.connect(self._on_quit)
        self._command_server.show_requested.connect(self._on_open_settings)

        # Recorder
        self._recorder.audio_level_changed.connect(
            self._popup.waveform.update_level
        )
        self._recorder.recording_finished.connect(self._on_recording_finished)
        self._recorder.recording_error.connect(self._on_recording_error)

        # Whisper
        self._whisper.download_progress.connect(self._on_download_progress)
        self._whisper.download_finished.connect(self._on_download_finished)
        self._whisper.installed_ready.connect(self._on_installed_models)
        self._whisper.delete_finished.connect(self._on_delete_finished)
        self._whisper.initial_model_suggested.connect(self._on_initial_model_suggested)
        self._whisper.recording_saved.connect(self._on_recording_saved)
        self._whisper.state_changed.connect(self._refresh_ui)
        self._whisper.shutdown_complete.connect(self._finish_shutdown)
        self._whisper.model_unloaded.connect(self._on_model_unloaded)
        self._whisper.inventory_ready.connect(self._on_inventory)
        self._whisper.model_loading.connect(self._on_model_loading)
        self._whisper.model_loaded.connect(self._on_model_loaded)
        self._whisper.model_load_error.connect(self._on_model_load_error)
        self._whisper.transcription_complete.connect(
            self._on_transcription_complete
        )
        self._whisper.transcription_error.connect(
            self._on_transcription_error
        )
        self._whisper.file_complete.connect(self._on_file_complete)
        self._whisper.file_error.connect(self._on_file_error)

        # Tray
        self._tray.quit_requested.connect(self._on_quit)
        self._tray.settings_requested.connect(self._on_open_settings)
        self._tray.toggle_requested.connect(self.toggle_recording)
        self._tray.cancel_requested.connect(self._cancel_recording)
        self._popup.stop_requested.connect(self.toggle_recording)
        self._popup.cancel_requested.connect(self._cancel_recording)
        self._popup.retry_requested.connect(self._retry)
        self._popup.details_requested.connect(self._open_error_details)
        self._recorder.audio_level_changed.connect(self._on_audio_level)
        self._recorder.audio_level_changed.connect(self._popup.indicator.update_level)

    # ── Hotkey handler ────────────────────────────────────────

    @Slot()
    def _on_hotkey(self) -> None:
        """Toggle recording on/off when the hotkey is pressed."""
        self.toggle_recording()

    @Slot()
    def toggle_recording(self) -> None:
        """Toggle recording from hotkeys, tray actions, or IPC commands."""
        if self._closing or self._testing_microphone:
            return
        logger.debug("Toggle requested — current state: %s", self._state.name)

        if self._state == AppState.LOADING_MODEL:
            logger.info("Model is still loading — recording has not started.")
            self._popup.show_loading(self._runtime_message or 'Loading speech model…')
            return

        if self._state == AppState.MODEL_UNLOADED:
            logger.info("Model is unloaded — reload it before recording.")
            self._report_error("Speech model required. Open Models to download one.")

            return

        if self._state == AppState.TRANSCRIBING:
            logger.info("Transcription in progress — ignoring hotkey.")
            return

        if self._state == AppState.IDLE:
            self._start_recording()
        elif self._state == AppState.STARTING_RECORDING:
            self._cancel_recording()
        elif self._state == AppState.RECORDING:
            self._stop_recording()

    # ── Recording ─────────────────────────────────────────────

    def _start_recording(self) -> None:
        """Begin audio capture and show the popup."""
        self._target = None if self._settings_dialog and self._settings_dialog.isActiveWindow() else self._platform.capture_target()
        if self._settings.activation_sound:
            self._state = AppState.STARTING_RECORDING
            self._runtime_message = "Get ready · activation sound"
            self._tray.update_status("Activating")
            self._popup.show_starting()
            self._activation_sound.play()
        else:
            self._begin_recording()

    def _on_activation_sound_finished(self):
        if self._state == AppState.STARTING_RECORDING:
            self._begin_recording()

    def _on_activation_sound_unplayable(self):
        logger.warning("The chosen activation sound could not be played; using the default sound.")
        if self._settings_dialog:
            self._settings_dialog.sound_unplayable()

    def _preview_activation_sound(self):
        # Playing during capture would record the sound itself.
        if self._state not in {AppState.STARTING_RECORDING, AppState.RECORDING}:
            self._activation_sound.play()

    def _begin_recording(self):
        if self._state not in {AppState.IDLE, AppState.STARTING_RECORDING}:
            return
        self._runtime_message = ""
        self._state = AppState.RECORDING
        self._tray.update_status("Recording")
        self._popup.show_recording()
        self._recorder.start_recording()
        logger.info("Recording started.")

    def _stop_recording(self) -> None:
        """Stop audio capture — the recorder will emit recording_finished."""
        self._recorder.stop_recording()
        logger.info("Recording stopped — waiting for audio data.")

    @Slot(object)
    def _on_recording_finished(self, audio_data: np.ndarray) -> None:
        """Handle completed recording: save and transcribe."""
        self._state = AppState.TRANSCRIBING
        self._tray.update_status("Transcribing")
        self._popup.show_transcribing()

        self._whisper.transcribe(audio_data, language=self._settings.language, storage=self._storage)

    @Slot(object)
    def _on_recording_saved(self, path: Path) -> None:
        self._current_audio_path = path

    @Slot(str)
    def _on_recording_error(self, message: str) -> None:
        """Handle a recording error."""
        logger.error("Recording error: %s", message)
        self._runtime_message = message
        if self._testing_microphone:
            self._mic_timer.stop()
            self._testing_microphone = False
            self._recorder.cancel_recording()
            if self._settings_dialog:
                self._settings_dialog.mic_status.setText(message)
            self._report_error(message)
            self._refresh_ui()
            return
        self._state = AppState.IDLE
        self._tray.update_status("Idle")
        self._report_error(message)

    # ── Transcription ─────────────────────────────────────────

    @Slot(str)
    def _on_transcription_complete(self, text: str) -> None:
        """Handle successful transcription."""
        if self._closing:
            return
        logger.info("event=transcription_complete")
        self._state = AppState.INSERTING_TEXT
        if not text.strip():
            self._on_transcription_error("No speech recognized. Check your microphone and try again.")
            return
        self._active_device = self._whisper.device
        self._tray.update_model_info(f"{self._whisper.model_name} ({self._active_device})")
        self._last_transcription = text
        if not self._settings.automatic_clipboard:
            if self._current_audio_path:
                self._update_metadata(self._current_audio_path, transcription=text, status="success",
                    model_used=self._whisper.model_name or self._settings.model_name,
                    device=self._active_device, dtype=self._whisper.manager.compute_type)
                self._current_audio_path = None
            self._target = None
            self._runtime_message = "Transcription ready · choose Copy in Home. Clipboard unchanged. " + self._whisper.manager.hardware.selection_notice
            self._state = AppState.IDLE
            self._tray.update_status("Transcription ready")
            self._popup.hide_popup()
            self._on_open_settings()
            self._settings_dialog.show_transcription(text)
            self._settings_dialog.pages.setCurrentIndex(0)
            self._settings_dialog.navigation.button(0).setChecked(True)
            return

        if not self._clipboard.copy_to_clipboard(text):
            if self._current_audio_path:
                self._update_metadata(
                    self._current_audio_path,
                    transcription=text,
                    status="clipboard_error",
                    model_used=self._whisper.model_name or self._settings.model_name,
                    device=self._active_device,
                    dtype=self._whisper.manager.compute_type,
                )
                self._current_audio_path = None

            self._runtime_message = "Failed to copy transcription to clipboard."
            self._report_error(self._runtime_message)
            self._tray.update_status("Idle")
            self._state = AppState.IDLE

            return

        # Update metadata
        if self._current_audio_path:
            self._update_metadata(
                self._current_audio_path,
                transcription=text,
                status="success",
                model_used=self._whisper.model_name or self._settings.model_name,
                device=self._active_device,
                dtype=self._whisper.manager.compute_type,
            )
            self._current_audio_path = None

        inserted = self._platform.insert_text(self._target)
        self._target = None
        self._runtime_message = "Paste sent to the original application" if inserted else "Copied to clipboard · paste with Ctrl+V"
        # Update UI
        self._popup.show_success(text)
        if self._settings.notifications:
            self._tray.notify_copied(inserted=inserted)
        self._tray.update_status("Idle")
        self._state = AppState.IDLE
        if self._settings_dialog:
            self._settings_dialog.show_transcription(text)

    @Slot(str)
    def _on_transcription_error(self, message: str) -> None:
        """Handle a transcription error."""
        if message == "Transcription cancelled.":
            if self._current_audio_path:
                self._update_metadata(self._current_audio_path, status="cancelled")
                self._current_audio_path = None
            self._runtime_message = message if self._whisper.is_loaded else 'Transcription cancelled. Reload the model before recording again.'
            self._state = AppState.IDLE if self._whisper.is_loaded else AppState.MODEL_UNLOADED
            self._tray.update_status("Idle" if self._whisper.is_loaded else "Model unloaded")
            self._popup.hide_popup()
            self._refresh_ui()
            return
        logger.error("Transcription error: %s", message)
        self._runtime_message = message

        # Update metadata
        if self._current_audio_path:
            self._update_metadata(
                self._current_audio_path,
                status="error",
                model_used=self._whisper.model_name or self._settings.model_name,
            )
            self._current_audio_path = None

        self._active_device = self._whisper.device
        self._state = AppState.IDLE if self._whisper.is_loaded else AppState.MODEL_UNLOADED
        self._tray.update_status("Idle" if self._whisper.is_loaded else "Model unloaded")
        self._report_error(message)

    def _transcribe_file(self, path):
        if self._busy() or not self._whisper.is_loaded or self._active_file:
            self._report_error('Finish the current operation or install a speech model first.')
            return
        self._active_file = path
        self._state = AppState.TRANSCRIBING
        self._settings_dialog._file_in_progress = path
        self._settings_dialog.library_status(path, 'Transcribing')
        self._whisper.transcribe_file(path, language=self._settings.language)

    def _on_file_complete(self, text):
        path, self._active_file = self._active_file, None
        if self._settings_dialog and path:
            self._settings_dialog._file_in_progress = None
            self._settings_dialog.library_status(path, 'Completed', text)
        self._state = AppState.IDLE
        self._refresh_ui()

    def _on_file_error(self, message):
        path, self._active_file = self._active_file, None
        if self._settings_dialog and path:
            self._settings_dialog._file_in_progress = None
            self._settings_dialog.library_status(path, 'Failed')
        self._state = AppState.IDLE if self._whisper.is_loaded else AppState.MODEL_UNLOADED
        if message != 'Transcription cancelled.':
            self._report_error(message)
        else:
            self._runtime_message = message if self._whisper.is_loaded else 'Transcription cancelled. Reload the model before recording again.'
            self._refresh_ui()

    def _update_metadata(self, *args, **kwargs):
        try:
            self._storage.update_metadata(*args, **kwargs)
        except OSError:
            self._report_error("Could not update local recording metadata. Check available disk space.")

    # ── Model loading ─────────────────────────────────────────

    @Slot(str)
    def _on_model_loading(self, message: str) -> None:
        """Show model loading progress in the management UI."""
        logger.info(message)
        self._runtime_message = message
        if self._popup.state == 'loading':
            self._popup.setToolTip(f'{message}\nRecording has not started. Press the shortcut again when ready.')
        self._refresh_ui()

    @Slot()
    def _on_model_loaded(self) -> None:
        """Handle successful model loading."""
        logger.info("Whisper model ready.")
        self._runtime_message = self._whisper.manager.hardware.selection_notice or "Ready to record"
        self._active_device = self._whisper.device
        self._tray.update_model_info(f"{self._whisper.model_name} ({self._active_device})")
        self._state = AppState.IDLE
        self._tray.update_status("Idle")
        if self._popup.isVisible():
            self._popup.show_ready(self._settings.hotkey)
        self._refresh_ui()

    @Slot(str)
    def _on_model_load_error(self, message: str) -> None:
        """Handle model loading failure."""
        logger.error("Model load error: %s", message)
        self._runtime_message = message
        self._state = AppState.IDLE if self._whisper.is_loaded else AppState.MODEL_UNLOADED
        self._active_device = self._whisper.device
        missing_model = not self._whisper.is_loaded and ('No model installed' in message or 'is not installed' in message)
        self._tray.update_status('Download a speech model' if missing_model else 'Model operation failed')
        if missing_model:
            self._runtime_message = 'No model downloaded · Open Models to download a speech model.'
            self._refresh_ui()
            return
        self._report_error(message)
        if self._settings_dialog and self._whisper.is_loaded:
            self._settings_dialog.apply_failed("The requested model could not load. The previous model remains active.")
            self._settings_dialog._applying_model = False

    # ── Cleanup ───────────────────────────────────────────────

    @Slot()
    def _run_cleanup(self) -> None:
        """Delete old recordings that exceed the retention period."""
        try:
            self._storage.cleanup_old_recordings()
        except Exception as exc:
            logger.warning("Cleanup error: %s", exc)
            self._report_error(f"Could not clean up local recording files: {exc}")

    @Slot()
    def _on_clear_vram(self) -> None:
        """Unload Whisper model to free VRAM."""
        if self._busy():
            return
        self._state = AppState.LOADING_MODEL
        self._whisper.unload_model()

    def _on_model_unloaded(self):
        self._active_device = ""
        self._runtime_message = "Model unloaded. Reload to resume dictation."
        self._state = AppState.MODEL_UNLOADED
        self._tray.update_status("Model unloaded")
        self._tray.update_model_info("unloaded")
        self._popup.hide_popup()

    def _on_inventory(self, hardware, catalog):
        self._hardware_info, self._catalog = hardware, catalog
        if self._settings_dialog:
            self._settings_dialog.update_inventory(hardware, catalog)

    def _on_initial_model_suggested(self, ok, choice):
        if self._closing:
            return
        if not ok:
            self._state = AppState.MODEL_UNLOADED
            self._report_error(f'Could not choose a first model: {choice}. Select one in Models.')
            return
        engine, name, already_installed = choice
        # A failed download must not start over on every launch (including offline launches).
        self._on_settings_changed(replace(self._settings, initial_model_setup_pending=False))
        if self._settings.initial_model_setup_pending:
            self._state = AppState.MODEL_UNLOADED
            return
        self._state = AppState.MODEL_UNLOADED
        if already_installed:
            self._load_configured_model('Loading automatically selected model', startup=True)
        else:
            self._initial_model_download = True
            self._download_model((engine, name))

    def _on_installed_models(self, installed):
        self._installed_models = installed
        if self._settings_dialog:
            self._settings_dialog.update_installed_models(installed)

    def _use_installed_model(self, engine, name):
        if self._busy():
            self._report_error('Finish the current operation before switching models.')
            return
        changes = {'backend': engine, 'model_name': name}
        # Whistle runs on CPU, but that is an execution detail, not a lasting
        # device preference. Older versions persisted CPU when selecting it;
        # restore automatic hardware selection when leaving Whistle in Models.
        if ((self._settings.backend == 'whistle' and engine != 'whistle' and self._settings.device == 'cpu')
                or (engine == 'whistle' and self._settings.device == 'cuda')):
            changes['device'] = 'auto'
        updated = replace(self._settings, **changes)
        if updated == self._settings:
            self._reload_model()
        else:
            self._on_settings_changed(updated)

    def _switch_device(self, device):
        if self._busy():
            return
        if device == self._active_device and self._whisper.is_loaded:
            return
        from voice_assistant.core.backend_registry import installed_models
        from voice_assistant.core.hardware_manager import HardwareManager
        from voice_assistant.speech.model_advisor import WHISPER_MODELS, select_installed_model
        installed = installed_models()
        if device == 'cpu':
            if 'whistle' not in installed['whistle']:
                self._pending_device = device
                self._download_model(('whistle', 'whistle'))
                if self._download_name is None:
                    self._pending_device = None
                return
            updated = replace(self._settings, backend='auto', model_name='auto', device='cpu', dtype='fp32')
        elif device == 'cuda':
            info = HardwareManager().detect(refresh=True)
            if not (info.cuda or info.gpu_supported):
                self._report_error('A compatible NVIDIA GPU is not available.')
                return
            try:
                select_installed_model(installed['whisper'], info, 'cuda', gpu=True)
            except RuntimeError:
                # Pick a memory-safe checkpoint; never download a multi-GB runtime silently.
                budget = (info.vram_free_gb or 1.5) * .8
                candidates = [m for m in WHISPER_MODELS if m.vram_fp32_gb <= min(2.5, budget)]
                name = max(candidates, key=lambda m: m.vram_fp32_gb).name if candidates else 'tiny'
                self._pending_device = device
                self._download_model(('whisper', name))
                if self._download_name is None:
                    self._pending_device = None
                return
            updated = replace(self._settings, backend='auto', model_name='auto', device='cuda', dtype='fp32')
        else:
            return
        if updated == self._settings:
            self._reload_model()
        else:
            self._on_settings_changed(updated)

    def _delete_installed_model(self, engine, name):
        if self._busy():
            self._report_error('Finish the current operation before deleting a model.')
            return
        self._state = AppState.LOADING_MODEL
        self._whisper.delete_model(engine, name)

    def _on_delete_finished(self, ok, message):
        self._state = AppState.IDLE if self._whisper.is_loaded else AppState.MODEL_UNLOADED
        if ok:
            self._runtime_message = message
            if self._settings_dialog:
                self._settings_dialog.download_status.setText(message)
        else:
            self._report_error(message)

    # ── Settings dialog ───────────────────────────────────────

    def _list_microphones(self) -> None:
        """Fill the microphone menus; retried on the next open if sound is not available yet."""
        try:
            self._settings_dialog.update_microphones(self._recorder.engine.list_devices())
            self._microphones_listed = True
            if self._sound_error and self._settings_dialog._error == self._sound_error:
                self._clear_error()
            self._sound_error = ""
        except SoundSystemUnavailable as exc:
            logger.warning("Sound system unavailable: %s", exc.__cause__)
            self._sound_error = str(exc)
            self._settings_dialog.mic_status.setText(self._sound_error)
            self._settings_dialog.show_error(self._sound_error, "Sound is not available", self._sound_error)
        except Exception:
            self._settings_dialog.mic_status.setText("Microphone enumeration unavailable; check system sound settings.")

    @Slot()
    def _on_open_settings(self) -> None:
        """Open the settings dialog."""
        if self._settings_dialog is None:
            self._settings_dialog = SettingsDialog(self._settings)
            self._settings_dialog.update_inventory(self._hardware_info, self._catalog)
            if hasattr(self, '_installed_models'):
                self._settings_dialog.update_installed_models(self._installed_models)
            self._settings_dialog.update_platform(self._platform.capabilities, self._hotkey.registered_shortcut, self._hotkey.error)
            self._settings_dialog.settings_changed.connect(self._on_settings_changed)
            self._settings_dialog.clear_vram_requested.connect(self._on_clear_vram)
            self._settings_dialog.reload_requested.connect(self._reload_model)
            self._settings_dialog.recording_requested.connect(self.toggle_recording)
            self._settings_dialog.retry_requested.connect(self._retry)
            self._settings_dialog.cancel_requested.connect(self._cancel_recording)
            self._settings_dialog.microphone_test_requested.connect(self._test_microphone)
            self._settings_dialog.error_reported.connect(self._report_error)
            self._settings_dialog.error_dismissed.connect(self._clear_error)
            self._settings_dialog.download_requested.connect(self._download_model)
            self._settings_dialog.use_model_requested.connect(self._use_installed_model)
            self._settings_dialog.device_requested.connect(self._switch_device)
            self._settings_dialog.delete_model_requested.connect(self._delete_installed_model)
            self._settings_dialog.cancel_download_requested.connect(self._whisper.cancel_download)
            self._settings_dialog.copy_requested.connect(self._copy_transcription)
            self._settings_dialog.file_requested.connect(self._transcribe_file)
            self._settings_dialog.file_cancel_requested.connect(self._whisper.cancel)
            self._settings_dialog.sound_preview_requested.connect(self._preview_activation_sound)
            self._settings_dialog.quit_requested.connect(self._on_quit)
            self._settings_dialog.show_transcription(self._last_transcription)
            if self._download_name is not None:
                self._settings_dialog.set_download_progress(0, 0)
        if self._last_error:
            self._settings_dialog.show_error(self._last_error)
        if not self._microphones_listed:
            self._list_microphones()
        self._refresh_ui()
        self._settings_dialog.show()
        self._settings_dialog.raise_()
        self._settings_dialog.activateWindow()

    @Slot(object)
    def _on_settings_changed(self, new_settings: Settings) -> None:
        """Apply new settings: save config and reload model if needed."""
        old_settings = self._settings
        if (new_settings.backend, new_settings.model_name) != (old_settings.backend, old_settings.model_name):
            new_settings = replace(new_settings, initial_model_setup_pending=False)
        engine_fields = ("backend", "model_name", "device", "dtype", "language", "hotkey", "audio_retention_hours", "microphone_device")
        if self._busy() and any(getattr(new_settings, field) != getattr(old_settings, field) for field in engine_fields):
            if self._settings_dialog:
                self._settings_dialog.apply_failed(
                    "Finish recording, microphone testing or model loading before changing transcription settings. Appearance changes can be saved now.")
            return
        try:
            if new_settings.hotkey != old_settings.hotkey:
                self._hotkey.replace(new_settings.hotkey)
        except (RuntimeError, ValueError) as exc:
            if self._settings_dialog:
                self._settings_dialog.apply_failed(str(exc))
            return
        startup_changed = new_settings.launch_on_startup != old_settings.launch_on_startup
        try:
            if startup_changed:
                self._platform.set_autostart(new_settings.launch_on_startup)
            self._config_manager.save_settings(new_settings)
        except (OSError, NotImplementedError) as exc:
            if startup_changed:
                try:
                    self._platform.set_autostart(old_settings.launch_on_startup)
                except OSError:
                    self._report_error("Could not restore login startup. Check desktop Startup Applications.")
            if new_settings.hotkey != old_settings.hotkey:
                self._hotkey.replace(old_settings.hotkey)
            if self._settings_dialog:
                self._settings_dialog.apply_failed(f"Could not save preferences: {exc}")
            return
        model_changed = any(getattr(new_settings, field) != getattr(old_settings, field)
                            for field in ("backend", "model_name", "device", "dtype"))
        self._settings = new_settings
        if new_settings.activation_sound_path != old_settings.activation_sound_path:
            self._activation_sound.set_custom_path(new_settings.activation_sound_path)
        self._apply_popup_preferences()
        if self._settings_dialog:
            self._settings_dialog.settings_saved(new_settings, reloading=model_changed)

        self._recorder.engine.device = new_settings.microphone_device

        # Update storage retention
        if new_settings.audio_retention_hours != old_settings.audio_retention_hours:
            self._storage._retention_hours = new_settings.audio_retention_hours
            logger.info(
                "Audio retention changed to %d hours.",
                new_settings.audio_retention_hours,
            )

        if model_changed:
            self._load_configured_model("Reloading Whisper model", force=new_settings.device == 'cuda' and old_settings.device != 'cuda')
        self._refresh_ui()

    def _load_configured_model(self, action: str, force: bool = False, startup: bool = False) -> None:
        self._runtime_message = action
        self._popup.hide_popup()
        self._state = AppState.LOADING_MODEL
        device = self._settings.device
        fp16 = self._settings.resolve_fp16()
        model_info = (
            f"{self._settings.model_name} "
            f"({device}, {'fp16' if fp16 else 'fp32'})"
        )
        self._tray.update_model_info(model_info)
        self._tray.update_status("Loading model…")
        logger.info("%s: %s", action, model_info)
        self._whisper.load_model(
            model_name=self._settings.model_name,
            device=device,
            fp16=fp16,
            force=force,
            backend=self._settings.backend,
            startup=startup,
        )

    def _download_model(self, choice):
        if self._busy():
            self._report_error("Finish the current operation before downloading a model.")
            return
        engine, name = choice if isinstance(choice, tuple) else (None, choice)
        if engine == 'whisper' or (engine is None and name != 'whistle'):
            from voice_assistant.core.gpu_runtime import GpuRuntime, detect_nvidia
            gpu = detect_nvidia()
            if gpu is None or not gpu.supported:
                self._report_error('OpenAI Whisper requires a compatible NVIDIA GPU (driver 580+, compute capability 7.5+). Use Whistle on CPU instead.')
                return
            if GpuRuntime().python() is None:
                from PySide6.QtWidgets import QMessageBox
                from voice_assistant.ui.theme import colors, stylesheet
                theme = self._settings.theme
                palette = colors(theme)
                dialog = QMessageBox(self._settings_dialog)
                dialog.setWindowTitle('Enable optional NVIDIA GPU runtime?')
                dialog.setText('Download the optional NVIDIA GPU runtime and Whisper model?')
                dialog.setInformativeText('This uses several GB in your user data. No drivers are installed; audio stays local. Whistle works on CPU without this download.')
                dialog.setIcon(QMessageBox.Icon.Question)
                dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
                dialog.setDefaultButton(QMessageBox.StandardButton.No)
                dialog.setStyleSheet(stylesheet(theme) + f"QMessageBox {{ background: {palette['bg']}; }} QMessageBox QLabel {{ color: {palette['text']}; background: transparent; }}")
                if dialog.exec() != QMessageBox.StandardButton.Yes:
                    return
        self._download_name = (engine, name)
        self._state = AppState.LOADING_MODEL
        self._runtime_message = "Downloading verified local model weights; audio stays local."
        if self._settings_dialog:
            self._settings_dialog.set_download_progress(0, 0)
        self._whisper.download_model(name, backend=engine)

    def _on_download_progress(self, received, total):
        if self._settings_dialog:
            self._settings_dialog.set_download_progress(received, total)

    def _on_download_finished(self, ok, message):
        self._state = AppState.IDLE if self._whisper.is_loaded else AppState.MODEL_UNLOADED
        if self._settings_dialog:
            self._settings_dialog.download_complete(ok, message)
        if ok:
            self._runtime_message = 'Speech model verified. Loading…'
            (engine, name), self._download_name = self._download_name, None
            if self._pending_device:
                device, self._pending_device = self._pending_device, None
                self._switch_device(device)
                return
            if engine is None:
                engine = 'whistle' if name == 'whistle' else 'whisper'
            if self._initial_model_download:
                self._initial_model_download = False
                self._load_configured_model('Loading automatically selected model', startup=True)
            else:
                self._use_installed_model(engine, name)
            return
        self._download_name = None
        self._pending_device = None
        self._initial_model_download = False
        self._report_error(message)
        self._refresh_ui()

    def _copy_transcription(self):
        if self._last_transcription and self._clipboard.copy_to_clipboard(self._last_transcription):
            self._runtime_message = "Copied to clipboard · paste in your target application."
            self._refresh_ui()
        elif self._last_transcription:
            self._report_error("Could not copy transcription. Select and copy the text in Home.")

    def _report_error(self, message):
        """Keep details until dismissed; the recorder provides a direct way to open them."""
        self._last_error = message
        if self._settings_dialog:
            self._settings_dialog.show_error(message)
        self._popup.show_error(message)

    def _open_error_details(self):
        self._on_open_settings()
        self._popup.hide_popup()

    def _clear_error(self):
        self._last_error = None
        if self._settings_dialog:
            self._settings_dialog.clear_error()
        if self._popup.state == "error":
            self._popup.hide_popup()

    @property
    def _state(self):
        return self._state_value

    @_state.setter
    def _state(self, value):
        self._state_value = value
        logger.info("event=recording_state state=%s", value.name)
        QTimer.singleShot(0, self, self._refresh_ui)

    def _refresh_ui(self, *_):
        if not hasattr(self, "_tray"):
            return
        self._tray.update_actions(self._state.name, self._testing_microphone)
        if self._settings_dialog:
            self._settings_dialog.update_runtime(self._state.name, self._whisper.model_name or self._settings.model_name,
                self._active_device, self._runtime_message, self._testing_microphone)


    def _busy(self):
        return self._closing or self._testing_microphone or self._state in {
            AppState.INITIALIZING, AppState.LOADING_MODEL, AppState.STARTING_RECORDING, AppState.RECORDING, AppState.TRANSCRIBING, AppState.INSERTING_TEXT}

    def _apply_popup_preferences(self):
        self._popup.placement = self._settings.recorder_placement
        self._popup.reduced_motion = self._settings.reduced_motion or not QApplication.isEffectEnabled(
            Qt.UIEffect.UI_AnimateCombo)
        self._popup.set_theme(self._settings.theme)
        self._tray.set_theme(self._settings.theme)

    def _on_system_theme_changed(self, *_):
        if self._settings.theme == 'system':
            self._popup.set_theme('system')
            self._tray.set_theme('system')

    def _reload_model(self):
        if self._busy():
            return
        backend, name = self._settings.backend, self._settings.model_name
        if backend in {'whisper', 'whistle'} and name != 'auto' and hasattr(self, '_installed_models'):
            if name not in self._installed_models.get(backend, {}):
                self._runtime_message = f'{name} is not downloaded. Download it in Models.'
                if self._settings_dialog:
                    self._settings_dialog.open_models()
                    self._settings_dialog.download_status.setText(self._runtime_message)
                self._refresh_ui()
                return
        self._load_configured_model("Reloading Whisper model", force=True)

    def _retry(self):
        self._clear_error()
        if self._settings_dialog and not self._microphones_listed:
            self._list_microphones()
            if self._sound_error:
                return
        if self._state == AppState.MODEL_UNLOADED:
            self._on_open_settings()
            self._settings_dialog.open_models()
        elif self._state == AppState.IDLE:
            self.toggle_recording()

    def _cancel_recording(self):
        if self._testing_microphone:
            self._finish_microphone_test()
        elif self._state == AppState.TRANSCRIBING:
            self._whisper.cancel()
            self._runtime_message = "Cancelling · stopping the local inference worker"
            self._refresh_ui()
        elif self._state in {AppState.STARTING_RECORDING, AppState.RECORDING}:
            self._activation_sound.stop()
            self._recorder.cancel_recording()
            self._runtime_message = "Recording cancelled"
            self._state = AppState.IDLE
            self._tray.update_status("Idle")
        self._popup.hide_popup()

    def _test_microphone(self):
        if self._testing_microphone:
            self._finish_microphone_test()
            return
        if self._state in {AppState.STARTING_RECORDING, AppState.RECORDING} or self._recorder.is_recording:
            if self._settings_dialog:
                self._settings_dialog.mic_status.setText("Stop recording before testing the microphone.")
            return
        self._testing_microphone = True
        self._settings_dialog.mic_status.setText("Listening for 3 seconds…")
        self._settings_dialog.meter.setValue(0)
        self._mic_peak = 0.0
        self._refresh_ui()
        self._recorder.start_recording()
        if self._testing_microphone:
            self._mic_timer.start(3000)

    def _on_audio_level(self, level):
        if self._settings_dialog and self._state == AppState.RECORDING:
            self._settings_dialog.live_meter.setValue(round(level * 100))
            self._settings_dialog.watch_hero.set_audio_level(level)
        if self._testing_microphone and self._settings_dialog:
            self._mic_peak = max(self._mic_peak, level)
            pct = round(level * 100)
            self._settings_dialog.meter.setValue(pct)
            if getattr(self._settings_dialog, '_onboarding_dialog', None):
                self._settings_dialog._onboarding_dialog.mic_bar.setValue(pct)

    def _finish_microphone_test(self):
        self._mic_timer.stop()
        if not self._testing_microphone:
            return
        self._recorder.cancel_recording()
        self._testing_microphone = False
        self._settings_dialog.mic_status.setText(
            "Microphone signal detected" if self._mic_peak > .01 else "No clear signal. Check your system input and try again.")
        if getattr(self._settings_dialog, '_onboarding_dialog', None):
            self._settings_dialog._onboarding_dialog.mic_test_lbl.setText(
                "Input detected" if self._mic_peak > .01 else "No clear signal detected"
            )
        self._refresh_ui()

    # ── Quit ──────────────────────────────────────────────────

    @Slot()
    def _on_quit(self) -> None:
        """Handle quit request from the tray menu."""
        if self._settings_dialog is not None:
            self._settings_dialog.hide()
        self.shutdown()
