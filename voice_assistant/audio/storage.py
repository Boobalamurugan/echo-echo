"""Audio storage with timestamped filenames and metadata.

Saves each recording as a WAV file alongside a JSON metadata sidecar.
Automatically cleans up recordings older than the configured retention period.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import soundfile as sf

from voice_assistant.utils import ensure_directory

logger = logging.getLogger(__name__)


class AudioStorage:
    """Manages timestamped audio recordings with metadata.

    Args:
        base_dir: Root directory for recordings (absolute or relative to CWD).
        retention_hours: Hours to keep recordings before auto-deletion.
        sample_rate: Default sample rate used when saving recordings.
    """

    def __init__(
        self,
        base_dir: Path,
        retention_hours: int = 24,
        sample_rate: int = 16000,
    ) -> None:
        self._base_dir = Path(base_dir)
        self._retention_hours = retention_hours
        self._sample_rate = sample_rate
        ensure_directory(self._base_dir)

    # ── Public API ────────────────────────────────────────────

    def save_recording(
        self,
        audio_data: np.ndarray,
        sample_rate: Optional[int] = None,
    ) -> Path:
        """Save an audio recording with a timestamped filename.

        Creates both a ``.wav`` and a ``.json`` metadata sidecar.

        Args:
            audio_data: 1-D float32 NumPy array of audio samples.
            sample_rate: Override sample rate (defaults to instance setting).

        Returns:
            Absolute path to the saved WAV file.
        """
        sr = sample_rate or self._sample_rate
        now = datetime.now(timezone.utc).astimezone()
        stem = now.strftime("%Y-%m-%d_%H-%M-%S")

        wav_path = self._base_dir / f"{stem}.wav"
        meta_path = self._base_dir / f"{stem}.json"

        # Avoid overwriting if two recordings happen in the same second
        counter = 1
        while wav_path.exists():
            wav_path = self._base_dir / f"{stem}_{counter}.wav"
            meta_path = self._base_dir / f"{stem}_{counter}.json"
            counter += 1

        # Save WAV
        sf.write(str(wav_path), audio_data, sr)
        duration = len(audio_data) / sr

        # Save initial metadata
        metadata: dict[str, Any] = {
            "timestamp": now.isoformat(),
            "duration_seconds": round(duration, 2),
            "sample_rate": sr,
            "model_used": None,
            "device": None,
            "dtype": None,
            "transcription": None,
            "status": "recorded",
        }
        self._write_metadata(meta_path, metadata)

        logger.info(
            "Recording saved: %s (%.2f s, %d samples)",
            wav_path.name,
            duration,
            len(audio_data),
        )
        return wav_path

    def update_metadata(
        self,
        wav_path: Path,
        *,
        transcription: Optional[str] = None,
        status: Optional[str] = None,
        model_used: Optional[str] = None,
        device: Optional[str] = None,
        dtype: Optional[str] = None,
    ) -> None:
        """Update the JSON metadata sidecar for a recording.

        Only provided (non-None) fields are updated; existing fields
        are preserved.

        Args:
            wav_path: Path to the WAV file whose metadata to update.
            transcription: Transcribed text result.
            status: New status string (e.g. "success", "error").
            model_used: Whisper model name used for transcription.
            device: Compute device used ("cuda" / "cpu").
            dtype: Data type used ("fp32" / "fp16").
        """
        meta_path = wav_path.with_suffix(".json")
        if not meta_path.exists():
            logger.warning("Metadata file not found: %s", meta_path)
            return

        try:
            with open(meta_path, "r", encoding="utf-8") as fh:
                metadata = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to read metadata %s: %s", meta_path, exc)
            metadata = {}

        updates: dict[str, Any] = {
            "transcription": transcription,
            "status": status,
            "model_used": model_used,
            "device": device,
            "dtype": dtype,
        }
        for key, value in updates.items():
            if value is not None:
                metadata[key] = value

        self._write_metadata(meta_path, metadata)
        logger.debug("Metadata updated: %s", meta_path.name)

    def cleanup_old_recordings(self) -> int:
        """Delete recordings older than the configured retention period.

        Returns:
            Number of recording pairs (wav + json) deleted.
        """
        if self._retention_hours <= 0:
            return 0

        cutoff = time.time() - (self._retention_hours * 3600)
        deleted = 0

        for wav_file in self._base_dir.glob("*.wav"):
            try:
                if wav_file.stat().st_mtime < cutoff:
                    meta_file = wav_file.with_suffix(".json")
                    wav_file.unlink(missing_ok=True)
                    meta_file.unlink(missing_ok=True)
                    deleted += 1
                    logger.debug("Cleaned up old recording: %s", wav_file.name)
            except OSError as exc:
                logger.warning("Error cleaning up %s: %s", wav_file, exc)

        if deleted:
            logger.info(
                "Cleaned up %d recording(s) older than %d hours.",
                deleted,
                self._retention_hours,
            )
        return deleted

    # ── Internal ──────────────────────────────────────────────

    @staticmethod
    def _write_metadata(path: Path, data: dict[str, Any]) -> None:
        """Write a metadata dict to a JSON file."""
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
