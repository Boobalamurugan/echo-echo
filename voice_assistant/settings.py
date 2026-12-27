"""Application settings dataclass.

Defines all configurable parameters with sensible defaults.
Provides serialization helpers for JSON config persistence.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


@dataclass
class Settings:
    """Application settings with defaults.

    Attributes:
        hotkey: Global keyboard shortcut string (pynput format).
        model_name: An installed Whisper model name or 'auto' for a hardware-aware choice.
        device: Compute device — "auto" detects CUDA, or explicit "cuda"/"cpu".
        dtype: Floating-point precision — "fp32" (default, safer) or "fp16" (faster).
        sample_rate: Audio recording sample rate in Hz.
        audio_retention_hours: Hours to keep recorded audio before auto-deletion.
        audio_output_dir: Subdirectory name for recordings (relative to voice_assistant/).
        popup_opacity: Floating popup window opacity (0.0–1.0).
        popup_width: Popup width in pixels.
        popup_height: Popup height in pixels.
        log_level: Python logging level string.
        tray_icon_path: Optional absolute path to a custom tray icon image.
        activation_sound_path: Optional absolute path to a custom activation sound; empty uses the default.
    """

    hotkey: str = "<ctrl>+<alt>+v"
    model_name: str = "auto"
    backend: str = "auto"
    device: str = "auto"
    dtype: str = "fp32"
    sample_rate: int = 16000
    audio_retention_hours: int = 24
    audio_output_dir: str = "recordings"
    popup_opacity: float = 0.95
    popup_width: int = 260
    popup_height: int = 52
    log_level: str = "INFO"
    tray_icon_path: str = ""
    language: str = "en"

    microphone_device: int | None = None
    schema_version: int = 2

    theme: str = "dark"
    recorder_placement: str = "bottom-center"
    reduced_motion: bool = False
    start_minimized: bool = False
    automatic_clipboard: bool = True
    launch_on_startup: bool = False
    close_to_tray: bool = True
    notifications: bool = True
    activation_sound: bool = True
    activation_sound_path: str = ""
    initial_model_setup_pending: bool = True

    # ── Serialization ──────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Convert settings to a JSON-serializable dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        """Create a Settings instance from a dictionary.

        Unknown keys are silently ignored so forward-compatible config
        files don't break older versions.
        """
        if not isinstance(data, dict):
            raise ValueError("Settings must be a JSON object")
        # Older configurations refer to existing OpenAI .pt checkpoints.
        if "backend" not in data:
            data = dict(data, backend="whisper")
        # Existing profiles predate first-run provisioning; never download for them silently.
        if 'initial_model_setup_pending' not in data:
            data = dict(data, initial_model_setup_pending=False)
        defaults = cls()
        filtered = {}
        for key, value in data.items():
            if key not in cls.__dataclass_fields__:
                continue
            default = getattr(defaults, key)
            if key == 'microphone_device':
                if value is None or (type(value) is int and value >= 0):
                    filtered[key] = value
            elif type(value) is type(default):
                filtered[key] = value
            elif isinstance(default, float) and type(value) is int:
                filtered[key] = float(value)
        if filtered.get('backend') == 'faster-whisper':
            # Removed engine: retain its cache on disk, never delete user models.
            filtered.update(backend='auto', model_name='auto')
            if filtered.get('device') == 'cuda':
                filtered['device'] = 'auto'
        choices = {'backend': {'auto', 'whisper', 'whistle'}, 'device': {'auto', 'cpu', 'cuda'}, 'dtype': {'fp16', 'fp32'},
                   'theme': {'dark', 'light', 'system'},
                   'recorder_placement': {'bottom-center', 'bottom-left', 'bottom-right'},
                   'log_level': {'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'}}
        if filtered.get('device') == 'gpu':
            filtered['device'] = 'cuda'
        for key, allowed in choices.items():
            if key in filtered and filtered[key] not in allowed:
                filtered.pop(key)
        for key in ('popup_width', 'popup_height'):
            if filtered.get(key, 1) < 1:
                filtered.pop(key)
        if filtered.get('audio_retention_hours', 0) < 0:
            filtered.pop('audio_retention_hours')
        if not 0.1 <= filtered.get('popup_opacity', .95) <= 1:
            filtered.pop('popup_opacity')
        from pathlib import Path
        output = Path(filtered.get('audio_output_dir', defaults.audio_output_dir))
        if output.is_absolute() or '..' in output.parts:
            filtered.pop('audio_output_dir', None)
        for key in ('model_name', 'hotkey', 'language'):
            if key in filtered and not filtered[key].strip():
                filtered.pop(key)
        filtered['sample_rate'] = 16000
        filtered['schema_version'] = 2
        return cls(**filtered)

    # ── Device / dtype resolution ──────────────────────────────

    def resolve_device(self) -> str:
        """Resolve 'auto' to the best available device.

        Returns:
            'cuda' if a CUDA GPU is available and device is 'auto' or 'cuda',
            otherwise 'cpu'.
        """
        if self.device == "cpu":
            return "cpu"

        from voice_assistant.core.hardware_manager import HardwareManager
        return HardwareManager(backend=self.backend).select(self.device)

    def resolve_fp16(self) -> bool:
        """Whether to use fp16 inference.

        Returns:
            True if dtype is 'fp16', False otherwise.
        """
        return self.dtype.lower() == "fp16"
