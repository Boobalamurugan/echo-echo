"""Explicit official-checkpoint downloads; never used by offline model loading."""
from pathlib import Path
import hashlib
import os
import tempfile
from threading import Event
from urllib.request import urlopen


def download_model(name, cache_dir: Path, progress, cancel: Event, registry=None, opener=urlopen):
    if registry is None:
        from voice_assistant.core.whisper_catalog import MODELS
        registry = MODELS
    if name not in registry:
        raise ValueError('Choose an official Whisper model from the catalogue.')
    url = registry[name]
    expected = url.split('/')[-2]
    if not url.startswith('https://') or len(expected) != 64:
        raise ValueError('Invalid official model manifest.')
    cache_dir.mkdir(parents=True, exist_ok=True)
    destination = cache_dir / url.rsplit('/', 1)[-1]
    temporary = None
    try:
        # Each attempt owns its temporary file; interrupted attempts never become
        # installed models. Retry starts afresh rather than trusting partial data.
        with opener(url, timeout=15) as response:
            total = int(response.headers.get('Content-Length', 0))
            received = 0
            digest = hashlib.sha256()
            progress(0, total)
            with tempfile.NamedTemporaryFile(dir=cache_dir, prefix='.download-', suffix='.part', delete=False) as output:
                temporary = Path(output.name)
                while True:
                    if cancel.is_set():
                        raise RuntimeError('Model download cancelled. Retry when ready.')
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    output.write(block)
                    digest.update(block)
                    received += len(block)
                    progress(received, total)
                output.flush()
                os.fsync(output.fileno())
            if cancel.is_set():
                raise RuntimeError('Model download cancelled. Retry when ready.')
            if total and received != total:
                raise RuntimeError('Model download interrupted. Retry to download again.')
            if digest.hexdigest() != expected:
                raise RuntimeError('Downloaded model failed SHA-256 verification. Retry the download.')
            os.replace(temporary, destination)
            return destination
    except OSError as exc:
        raise RuntimeError('Model download failed. Check connection, free disk space and cache permissions, then retry.') from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
