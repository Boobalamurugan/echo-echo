"""Local file transcription index; original audio remains in its original location."""
import json
from pathlib import Path


class LibraryRepository:
    def __init__(self, directory):
        self.path = Path(directory) / 'library.json'

    def list(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def save(self, entries):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(self.path)
