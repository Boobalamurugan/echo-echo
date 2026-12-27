"""No microphone, clipboard, IPC, or network access during package diagnostics."""
import argparse
import json
from pathlib import Path
import tempfile


def run(args):
    parser = argparse.ArgumentParser()
    parser.add_argument('--model-cache', type=Path)
    parser.add_argument('--model', default='whistle')
    parser.add_argument('--audio', type=Path)
    parser.add_argument('--backend', choices=['whistle', 'whisper'], default='whistle')
    parser.add_argument('--device', choices=['auto', 'cpu', 'cuda'], default='cpu')
    options = parser.parse_args(args)
    import numpy as np
    import sounddevice
    import soundfile
    from voice_assistant import __version__
    from voice_assistant.core.model_manager import ModelManager
    from voice_assistant.core.transcription_engine import WhisperBackend
    from voice_assistant.core.hardware_manager import HardwareManager
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from voice_assistant.ui.popup import FloatingPopup
    from voice_assistant.ui.control_center import ControlCenter
    from voice_assistant.settings import Settings
    app = QApplication.instance() or QApplication([])
    popup = FloatingPopup()
    window = ControlCenter(Settings())
    popup.show_recording()
    app.processEvents()
    popup.indicator.update_level(.8)
    QTest.qWait(120)
    if popup.indicator.grab().isNull():
        raise RuntimeError('Native recorder indicator did not render.')
    popup.hide()
    window.hide()
    sounddevice.get_portaudio_version()
    with tempfile.TemporaryDirectory() as directory:
        wav = Path(directory) / 'silence.wav'
        soundfile.write(wav, np.zeros(1600, dtype=np.float32), 16000)
        soundfile.read(wav)
    from voice_assistant.core.gpu_runtime import GpuRuntime
    from voice_assistant.core.backend_registry import BACKENDS
    result = dict(version=__version__, optional_gpu_installed=GpuRuntime().python() is not None,
                  native_indicator=True, portaudio=True, soundfile=True,
                  backends=list(BACKENDS), inference='not requested')
    if options.model_cache:
        backend = BACKENDS[options.backend](options.model_cache)
        manager = ModelManager(backend, HardwareManager(backend=options.backend))
        manager.load(options.model, options.device)
        audio = np.zeros(16000, dtype=np.float32)
        if options.audio:
            audio, rate = soundfile.read(options.audio, dtype='float32')
            if rate != 16000 or audio.ndim != 1:
                raise ValueError('Diagnostic audio must be mono, 16000 Hz.')
        text = manager.transcribe(audio, 'en') if options.audio else manager.backend.transcribe(manager._model, audio, False, 'en')
        active_device = manager.device
        if options.audio and not text:
            raise RuntimeError('Speech fixture produced no text.')
        manager.unload()
        result.update(inference=active_device + ' completed', backend=options.backend, recognized_text=text, released=manager._model is None)
    print(json.dumps(result, indent=2))
    return 0
