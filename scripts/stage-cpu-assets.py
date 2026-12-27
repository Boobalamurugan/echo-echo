"""Fetch and verify the CPU model and native engine before freezing the Debian app.

The SDK's 3.3.3 engine URL in Cactus-Compute/needle3 now returns 404.
The matching Linux wheel is hosted in the Needle 3 release bucket instead.
Never execute an unverified wheel or accept a changed release silently.
"""
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_assistant.core.whistle_backend import SHA256, URL, WHEEL_URL, WHEEL_SHA256, ENGINE_SHA256
LICENSE_URL = 'https://huggingface.co/Cactus-Compute/whistle/raw/741118687e1f008f06d1351a402a731274789790/LICENSE'
LICENSE_SHA256 = 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'


def fetch_verified(url: str, expected: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.asset-', delete=False) as temp:
        part = Path(temp.name)
    try:
        digest = hashlib.sha256()
        with urlopen(url, timeout=30) as response, part.open('wb') as output:
            while block := response.read(1024 * 256):
                digest.update(block)
                output.write(block)
        if digest.hexdigest() != expected:
            raise RuntimeError(f'CPU asset checksum mismatch: {url}')
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def stage(destination: Path) -> None:
    model = destination / 'voice_assistant/models/whistle.cact'
    engine = destination / 'needle/libneedle3.so'
    fetch_verified(URL, SHA256, model)
    fetch_verified(LICENSE_URL, LICENSE_SHA256, destination / 'LICENSE-cactus.txt')
    wheel = destination / 'needle3.whl'
    engine.parent.mkdir(parents=True, exist_ok=True)
    try:
        fetch_verified(WHEEL_URL, WHEEL_SHA256, wheel)
        with ZipFile(wheel) as archive:
            with archive.open('needle/libneedle3.so') as source, engine.open('wb') as output:
                shutil.copyfileobj(source, output)
        with engine.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != ENGINE_SHA256:
                raise RuntimeError('Needle 3 engine checksum mismatch.')
    finally:
        wheel.unlink(missing_ok=True)


if __name__ == '__main__':
    stage(ROOT / 'build/cpu-assets')
