"""Local dictation history backed by existing WAV/JSON recording pairs."""
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class HistoryEntry:
    path: Path
    timestamp: datetime
    duration: float
    text: str
    status: str
    audio_exists: bool


class HistoryRepository:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def list(self):
        entries = []
        for path in self.directory.glob('*.json'):
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if not data.get('transcription'):
                    continue
                entries.append(HistoryEntry(path, datetime.fromisoformat(data['timestamp']),
                    float(data.get('duration_seconds') or 0), data['transcription'],
                    data.get('status', 'success'), path.with_suffix('.wav').is_file()))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(entries, key=lambda item: item.timestamp, reverse=True)

    def get(self, path):
        return next((item for item in self.list() if item.path == Path(path)), None)

    def delete(self, entry):
        # Only entries in the configured directory may be deleted.
        if entry.path.parent.resolve() != self.directory.resolve():
            raise ValueError('Recording is outside the history directory')
        entry.path.unlink()
        entry.path.with_suffix('.wav').unlink(missing_ok=True)

    def export(self, entry, destination):
        Path(destination).write_text(entry.text, encoding='utf-8')
