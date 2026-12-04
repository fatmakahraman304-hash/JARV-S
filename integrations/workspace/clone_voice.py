"""Optional XTTS inference in a cancellable child process."""
import json
import sys
from pathlib import Path

if __name__ == '__main__':
    config = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    try:
        import torch
        from TTS.api import TTS
    except ImportError:
        raise SystemExit('Ses klonlama için requirements-voice-clone.txt bağımlılıklarını kur')
    model = TTS(config.get('model', 'tts_models/multilingual/multi-dataset/xtts_v2')).to('cuda' if torch.cuda.is_available() else 'cpu')
    model.tts_to_file(text=config['text'], speaker_wav=[config['reference']], language=config.get('language', 'tr'), file_path=config['output'])
