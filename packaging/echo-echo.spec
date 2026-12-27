# CPU desktop. Optional NVIDIA/PyTorch runtime lives outside the frozen bundle.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH).parent
cpu_assets = root / 'build/cpu-assets'
if not all((cpu_assets / name).is_file() for name in ('voice_assistant/models/whistle.cact', 'needle/libneedle3.so')):
    raise RuntimeError('Run scripts/stage-cpu-assets.py before freezing the Debian application.')
assets = [(str(root / 'voice_assistant/assets/icons/download.svg'), 'voice_assistant/assets/icons'),
          (str(root / 'voice_assistant/assets/icons/microphone.svg'), 'voice_assistant/assets/icons'),
          (str(root / 'voice_assistant/assets/icons/chevron-down.svg'), 'voice_assistant/assets/icons'),
          (str(root / 'voice_assistant/assets/activation.wav'), 'voice_assistant/assets'),
          (str(root / 'voice_assistant' / 'config'), 'voice_assistant/config'),
          (str(cpu_assets / 'voice_assistant/models/whistle.cact'), 'voice_assistant/models')]
engine_binary = (str(cpu_assets / 'needle/libneedle3.so'), 'needle')
a = Analysis([str(root / 'packaging' / 'entrypoint.py')], pathex=[str(root)],
    binaries=[engine_binary],
    datas=assets + collect_data_files('needle') + copy_metadata('cactus-needle')
        + [(str(root / 'voice_assistant/runtime'), 'voice_assistant/runtime'),
           (str(root / 'voice_assistant/core/inference_worker.py'), 'voice_assistant/core')],
    hiddenimports=['pynput.keyboard._xorg', 'pynput.mouse._xorg', 'needle.agent.whistle'],
    # GPU imports exist only in the external inference worker.
    excludes=['PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
              'PySide6.QtWebEngineQuick', 'PySide6.QtWebChannel',
              'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtQml', 'triton', 'datasets', 'accelerate', 'librosa', 'scipy', 'matplotlib',
              'transformers', 'IPython', 'pytest', 'tkinter', 'tensorboard', 'torchvision', 'torchaudio',
              'torch', 'whisper', 'faster_whisper', 'ctranslate2', 'nvidia', 'numba', 'llvmlite', 'tiktoken'],
    noarchive=False)
# TIFF input is not used; this Qt wheel plugin expects unavailable libtiff.so.5.
def runtime_file(item):
    name = item[0]
    # PortAudio/ALSA/PulseAudio are desktop services, not part of the frozen
    # Python runtime. The 22.04 PortAudio build lacks the PulseAudio host API;
    # shipping it breaks the default mic on newer Ubuntu releases.
    system_audio = {'libportaudio.so.2', 'libasound.so.2', 'libpulse.so.0'}
    return not (Path(name).name in system_audio
                or name.startswith('torch/test/')
                or (name.startswith('torch/bin/') and not name.endswith('/torch_shm_manager'))
                or name.endswith(('/libqtiff.so', '/libjitbackend_test.so', '/libtorchbind_test.so')))

a.binaries = [item for item in a.binaries if runtime_file(item)]
a.datas = [item for item in a.datas if runtime_file(item)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='echo-echo',
          console=True, strip=True, upx=False)
# Ubuntu 22.04 binutils strip corrupts PT_LOAD alignment in current NumPy wheels;
# keep collected shared libraries intact for the cross-release runtime.
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='echo-echo')
