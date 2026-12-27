"""Hardware inventory and conservative execution-device policy."""
from __future__ import annotations
from dataclasses import dataclass
import os
import logging
import platform
from pathlib import Path


@dataclass(frozen=True)
class HardwareInfo:
    cpu: str
    cores: int
    ram_available_gb: float | None
    gpus: tuple[str, ...]
    cuda: bool
    vram_total_gb: float | None = None
    vram_free_gb: float | None = None
    ram_total_gb: float | None = None
    gpu_supported: bool = False


class HardwareManager:
    def __init__(self, torch_module=None, backend="whisper"):
        self.backend = backend
        self._torch = torch_module
        self.failed_gpu = False
        self.selection_notice = ""
        self._info: HardwareInfo | None = None

    @property
    def torch(self):
        # Only an explicitly injected runtime (legacy integrations/tests). The
        # desktop process must never import torch merely to inspect hardware.
        return self._torch

    def detect(self, refresh=False) -> HardwareInfo:
        if self._info is not None and not refresh:
            return self._info
        ram = ram_total = None
        cpu = platform.processor() or platform.machine()
        try:
            cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name"))
        except (OSError, StopIteration):
            pass
        try:
            values = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
            ram = int(values['MemAvailable'].split()[0]) / 1024**2
            ram_total = int(values['MemTotal'].split()[0]) / 1024**2
        except (OSError, KeyError, ValueError):
            pass
        gpus = []
        cuda = False
        total = free = None
        gpu_supported = False
        if self._torch is not None:
            try:
                cuda = bool(self._torch.cuda.is_available())
                gpu_supported = cuda
                if cuda:
                    gpus = [self._torch.cuda.get_device_name(i) for i in range(self._torch.cuda.device_count())]
                    free_bytes, total_bytes = self._torch.cuda.mem_get_info(0)
                    free, total = free_bytes / 1024**3, total_bytes / 1024**3
            except Exception:
                cuda = False
        else:
            from voice_assistant.core.gpu_runtime import detect_nvidia, GpuRuntime
            gpu = detect_nvidia()
            if gpu:
                gpus = [gpu.name]
                gpu_supported = gpu.supported
                free, total = gpu.free_gb, gpu.total_gb
                cuda = gpu.supported and GpuRuntime().python() is not None
        if not gpus:
            # PCI IDs describe detected hardware, not inference compatibility.
            for card in Path('/sys/class/drm').glob('card[0-9]*/device'):
                try:
                    vendor = (card / 'vendor').read_text().strip()
                    device = (card / 'device').read_text().strip()
                    name = {'0x10de': 'NVIDIA', '0x1002': 'AMD', '0x8086': 'Intel'}.get(vendor, vendor)
                    gpus.append(f'{name} PCI {device} (CUDA unavailable)')
                except OSError:
                    pass
        if self.backend == 'whistle':
            cuda = False
        if cuda:
            gpus = [name.replace(' (CUDA unavailable)', '') for name in gpus] or ['NVIDIA GPU']
        self._info = HardwareInfo(cpu, os.cpu_count() or 1,
                                  ram, tuple(gpus), cuda, total, free, ram_total, gpu_supported)
        return self._info

    def select(self, mode: str) -> str:
        self.selection_notice = ''
        if mode not in {'cpu', 'auto', 'cuda'}:
            raise ValueError('Unsupported execution device')
        if mode == 'cpu':
            return 'cpu'
        if self.backend == 'whistle':
            if mode == 'cuda':
                raise RuntimeError('Whistle supports CPU inference only. Select Auto or CPU.')
            return 'cpu'
        supported = self.detect().cuda and not self.failed_gpu
        if mode == 'cuda' and not supported and self._torch is not None and self._torch.version.cuda is None:
            self.selection_notice = 'This installation includes CPU inference only. Your saved CUDA preference is preserved; running on CPU.'
            return 'cpu'
        if mode == 'cuda' and not supported:
            raise RuntimeError('GPU inference unavailable or previously failed. Download / repair the optional GPU runtime in Models, or select Whistle.')
        if not supported:
            self.selection_notice = 'GPU runtime unavailable or previously failed; using CPU.'
        return 'cuda' if supported else 'cpu'

    def release_cache(self) -> None:
        # Only the current process's unused allocator cache; never other processes.
        try:
            if self._torch is not None and self._torch.cuda.is_available():
                self._torch.cuda.empty_cache()
        except Exception:
            logging.getLogger(__name__).warning('event=allocator_cache_release_unavailable')
