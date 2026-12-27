"""Stable local inference interface and installed OpenAI Whisper backend."""
from __future__ import annotations
from typing import Protocol, Any
from pathlib import Path
import hashlib
import os
from voice_assistant.core.whisper_catalog import MODELS


class TranscriptionBackend(Protocol):
    def installed_models(self) -> dict[str, Path]: ...
    def load(self, name: str, device: str) -> Any: ...
    def transcribe(self, model: Any, audio: Any, fp16: bool, language: str) -> str: ...


class WhisperBackend:
    """Never calls Whisper's downloading branch. Verify local checkpoints first."""
    def __init__(self, cache_dir: Path | None = None):
        self.cache_dir = cache_dir or Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'whisper'

    def installed_models(self) -> dict[str, Path]:
        return {name: self.cache_dir / url.rsplit('/', 1)[-1]
                for name, url in MODELS.items()
                if (self.cache_dir / url.rsplit('/', 1)[-1]).is_file()}

    def load(self, name: str, device: str):
        path = self.installed_models().get(name)
        if path is None:
            raise RuntimeError(f"Model '{name}' is not installed in {self.cache_dir}. Open Models to download it; no automatic download was attempted.")
        expected = MODELS[name].split('/')[-2]
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest != expected:
            raise RuntimeError(f"Cached model '{name}' failed checksum verification. Replace the local checkpoint before retrying.")
        if device != 'cuda':
            raise RuntimeError('OpenAI Whisper is the optional GPU engine. Select Whistle for CPU inference.')
        from voice_assistant.core.gpu_runtime import GpuRuntime
        from voice_assistant.core.worker_client import InferenceProcess
        python = GpuRuntime().python()
        if python is None:
            raise RuntimeError('GPU runtime is not installed. Download / repair this model in Models to enable GPU inference.')
        model = InferenceProcess(python)
        try:
            model.request('load', backend='whisper', name=name, path=str(path))
        except Exception:
            model.close()
            raise
        return model

    def transcribe(self, model, audio, fp16: bool, language: str) -> str:
        return model.transcribe(audio, fp16, language)

    def download(self, name, progress, cancel):
        if name not in MODELS:
            raise ValueError('Choose an official Whisper model.')
        from voice_assistant.core.gpu_runtime import GpuRuntime
        from voice_assistant.core.model_download import download_model
        GpuRuntime().install(progress, cancel)
        return download_model(name, self.cache_dir, progress, cancel)
