"""Lightweight backend registry and one Auto policy for setup and reload."""
from voice_assistant.core.transcription_engine import WhisperBackend
from voice_assistant.core.whistle_backend import WhistleBackend

BACKENDS = {'whistle': WhistleBackend, 'whisper': WhisperBackend}


def installed_models():
    return {name: factory().installed_models() for name, factory in BACKENDS.items()}


def startup_choice(installed, hardware, backend='auto', device='auto', model='auto'):
    """Use a fitting local GPU model at launch, otherwise the offline CPU model.

    Launch recovery does not change saved preferences or download anything. Manual
    GPU selections and reloads continue to use the strict device policy.
    """
    if backend == 'whistle' or device == 'cpu' or not hardware.cuda:
        return 'whistle', 'whistle', 'cpu'
    gpu_models = installed.get('whisper', {})
    if model in gpu_models:
        from voice_assistant.speech.model_advisor import WHISPER_MODELS
        sizes = {item.name: item.vram_fp32_gb for item in WHISPER_MODELS}
        if (hardware.vram_free_gb is not None and model in sizes
                and sizes[model] <= hardware.vram_free_gb * .8):
            return 'whisper', model, 'auto'
    try:
        from voice_assistant.speech.model_advisor import select_installed_model
        selected = select_installed_model(gpu_models, hardware, gpu=True)
        return 'whisper', selected, 'auto'
    except RuntimeError:
        return 'whistle', 'whistle', 'cpu'


def auto_choice(installed, hardware, device='auto', model='auto'):
    """GPU only when its runtime AND a fitting model are local; otherwise Whistle.

    No network activity here. Explicit GPU requests do not silently use CPU.
    """
    from voice_assistant.speech.model_advisor import select_installed_model
    gpu_models = installed.get('whisper', {})
    if device != 'cpu' and hardware.cuda and model != 'whistle':
        try:
            selected = select_installed_model(gpu_models, hardware, gpu=True) if model == 'auto' else model
            if selected in gpu_models:
                return 'whisper', selected
        except RuntimeError:
            pass
    if device == 'cuda':
        raise RuntimeError('GPU runtime or model is unavailable. Download / repair an OpenAI Whisper model in Models, or select Auto / Whistle.')
    return 'whistle', 'whistle'
