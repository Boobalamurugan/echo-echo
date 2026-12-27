"""Offline Whistle inference on low-end CPUs with bundled or cached weights."""
import hashlib
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

MODEL = 'whistle'
BUNDLED_MODEL = Path(__file__).resolve().parent.parent / 'models/whistle.cact'
# Pin both the model revision and its LFS digest: never execute unverified weights.
REVISION = '741118687e1f008f06d1351a402a731274789790'
SHA256 = 'b6e02f048568ac5d01a2042556c658061e699acbc0aa2a1439f52f3d461dffeb'
URL = f'https://huggingface.co/Cactus-Compute/whistle/resolve/{REVISION}/whistle.cact'
# The SDK's needle3/main/python wheel URL no longer exists. Use the matching
# release bucket instead, pinned by both wheel and extracted library checksums.
WHEEL_URL = ('https://huggingface.co/buckets/Southkdhjsb/needle3-bucket/resolve/python/'
             'cactus_needle-3.3.3-py3-none-manylinux2014_x86_64.whl')
WHEEL_SHA256 = 'b909897e11cf4da9566df6370f8a63564693fbd6edeaac0b8678b71865d4dc24'
ENGINE_SHA256 = '87476ff70e80334d7c766dbf236b72f42876072df22014c6ec8a9b087b82b260'


class WhistleBackend:
    def __init__(self, cache_dir=None):
        # The SDK playground stores Whistle here; reuse its verified weights
        # instead of requiring a second download in Echo Echo's own cache.
        from needle.agent import fetch
        self.cache_dir = Path(cache_dir) if cache_dir is not None else Path(fetch.cache_dir(fetch.WHISTLE))

    def installed_models(self):
        path = self.cache_dir / 'whistle.cact'
        if path.is_file():
            return {MODEL: path}
        return {MODEL: BUNDLED_MODEL} if BUNDLED_MODEL.is_file() else {}

    def load(self, name, device):
        if name != MODEL or device != 'cpu':
            raise ValueError('Whistle supports CPU inference only.')
        path = self.installed_models().get(name)
        if path is None:
            raise RuntimeError('Download Whistle in Models first.')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != SHA256:
                raise RuntimeError('Whistle checksum mismatch. Repair the model in Models.')
        import needle
        from needle.agent import fetch
        lib_name = fetch.lib_name(3)
        stem, suffix = os.path.splitext(lib_name)
        runtime = Path(needle.__file__).parent / f'{stem}3{suffix}'
        cached = Path(fetch.cache_dir(3)) / lib_name
        override = os.environ.get('NEEDLE3_LIB_PATH')
        if not (runtime.is_file() or cached.is_file() or (override and Path(override).is_file())):
            raise RuntimeError('Whistle runtime is missing. Repair Whistle in Models before loading offline.')
        # The child must use this already-present runtime, never the SDK fetch path.
        from voice_assistant.core.worker_client import InferenceProcess
        model = InferenceProcess()
        try:
            model.request('load', backend='whistle', name=name, path=str(path),
                          runtime=str(Path(override) if override else runtime if runtime.is_file() else cached))
        except Exception:
            model.close()
            raise
        return model

    def transcribe(self, model, audio, fp16, language):
        return model.transcribe(audio, False, language)

    def download(self, name, progress, cancel):
        if name != MODEL:
            raise ValueError('Choose Whistle for this engine.')
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache_dir / 'whistle.cact'
        part = self.cache_dir / '.whistle.download'
        try:
            with urlopen(URL, timeout=30) as response, part.open('wb') as output:
                total = int(response.headers.get('Content-Length', 0))
                digest = hashlib.sha256()
                received = 0
                while True:
                    if cancel.is_set():
                        raise RuntimeError('Download cancelled.')
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    output.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                    progress(received, total)
            if cancel.is_set():
                raise RuntimeError('Download cancelled.')
            if digest.hexdigest() != SHA256:
                raise RuntimeError('Whistle download checksum mismatch.')
            # The Debian build ships the engine; source installs explicitly
            # download the pinned engine instead of calling the SDK's dead URL.
            import needle
            from needle.agent import fetch
            stem, suffix = os.path.splitext(fetch.lib_name(3))
            bundled_engine = Path(needle.__file__).parent / f'{stem}3{suffix}'
            cached_engine = Path(fetch.cache_dir(3)) / fetch.lib_name(3)
            if not bundled_engine.is_file() and not cached_engine.is_file():
                self._download_engine(cached_engine, cancel)
            if cancel.is_set():
                raise RuntimeError('Download cancelled.')
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)

    @staticmethod
    def _download_engine(target, cancel):
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.needle-engine-', dir=target.parent) as directory:
            wheel = Path(directory) / 'needle.whl'
            digest = hashlib.sha256()
            with urlopen(WHEEL_URL, timeout=30) as response, wheel.open('wb') as output:
                while chunk := response.read(1024 * 256):
                    if cancel.is_set():
                        raise RuntimeError('Download cancelled.')
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != WHEEL_SHA256:
                raise RuntimeError('Needle engine download checksum mismatch.')
            part = Path(directory) / 'libneedle3.so'
            with ZipFile(wheel) as archive:
                with archive.open('needle/libneedle3.so') as source, part.open('wb') as output:
                    while chunk := source.read(1024 * 256):
                        if cancel.is_set():
                            raise RuntimeError('Download cancelled.')
                        output.write(chunk)
            with part.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != ENGINE_SHA256:
                    raise RuntimeError('Needle engine checksum mismatch.')
            if cancel.is_set():
                raise RuntimeError('Download cancelled.')
            part.replace(target)
