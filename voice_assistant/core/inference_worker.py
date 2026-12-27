"""Standalone worker for frozen Whistle or the optional GPU Python environment.

Only stdin/stdout are used for IPC. Headers are JSON lines; audio is little-endian
float32 PCM immediately after its header. No audio is written to disk or logged.
This file is also shipped as data: the GPU environment need not install Echo.
"""
import json
import os
import sys

MAX_AUDIO_BYTES = 16000 * 4 * 60 * 60  # one hour of imported audio
MAX_HEADER = 65536


def run():
    source = sys.stdin.buffer
    output = os.fdopen(os.dup(sys.stdout.fileno()), 'wb')
    # Redirect native printf as well as Python prints away from the IPC stream.
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    model = None
    backend = None
    while True:
        line = source.readline(MAX_HEADER + 1)
        if not line:
            return 0
        if len(line) > MAX_HEADER:
            return 2
        try:
            request = json.loads(line)
            operation = request['operation']
            if operation == 'load':
                backend = request['backend']
                if backend == 'whistle':
                    os.environ['NEEDLE3_LIB_PATH'] = request['runtime']
                    import needle
                    model = needle.Whistle(weights=request['path'])
                elif backend == 'whisper':
                    import torch
                    import whisper
                    if not torch.cuda.is_available():
                        raise RuntimeError('CUDA is unavailable in the optional runtime.')
                    model = whisper.load_model(request['path'], device='cuda')
                    heads = whisper._ALIGNMENT_HEADS.get(request['name'])
                    if heads is not None:
                        model.set_alignment_heads(heads)
                else:
                    raise ValueError('Unsupported engine')
                result = None
            elif operation == 'transcribe':
                import numpy as np
                size = request['bytes']
                if type(size) is not int or not 0 < size <= MAX_AUDIO_BYTES or size % 4:
                    return 2
                data = source.read(size)
                if len(data) != size:
                    return 2
                if model is None:
                    raise RuntimeError('Model not loaded')
                audio = np.frombuffer(data, dtype='<f4').copy()
                language = request.get('language')
                if backend == 'whistle':
                    from needle.agent.whistle import LANGUAGES
                    result = model.transcribe(audio, language=language if language in LANGUAGES else None)['text'].strip()
                else:
                    options = {'verbose': None, 'fp16': bool(request.get('fp16'))}
                    if language and language != 'auto':
                        options['language'] = language
                    result = model.transcribe(audio, **options).get('text', '').strip()
            elif operation == 'probe':
                import whisper  # Validate the full inference dependency graph too.
                import torch
                # Validate the runtime and a real allocation before marking installation ready.
                if not torch.cuda.is_available():
                    raise RuntimeError('CUDA runtime is not compatible with this GPU/driver.')
                torch.zeros(1, device='cuda').sum().item()
                result = torch.__version__
            else:
                raise ValueError('Unknown operation')
            response = {'ok': True, 'result': result}
        except Exception:
            # Do not leak audio, transcripts, or arbitrary native exception payloads.
            response = {'ok': False, 'error': 'Local inference worker failed. Check runtime compatibility or repair the model.'}
        output.write(json.dumps(response).encode('utf-8') + b'\n')
        output.flush()


if __name__ == '__main__':
    raise SystemExit(run())
