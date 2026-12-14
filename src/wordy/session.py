"""Session persistence via SessionStore (platform user_data_dir("Wordy")/sessions/)."""

import os

from wordy.session_store import SessionStore


class SessionManager:
    def __init__(self, source_path: str, audio_info: dict) -> None:
        self.source_path = source_path
        self.audio_info = audio_info
        self._store = SessionStore(source_path)
        self.speakers: dict[str, str] = {}  # PyAnnote ID → display name
        self.bubbles: list[dict] = []
        self._is_dirty = False
        self.sample_rate = audio_info.get("sample_rate", 16000)
        self.duration = audio_info.get("duration", 0.0)

    @property
    def session_path(self) -> str:
        return str(self._store.session_path)

    def load(self) -> bool:
        if not self._store.load():
            return False

        self.speakers = self._store.speakers
        self.bubbles = self._store.bubbles
        self._is_dirty = False
        self.sample_rate = self._store.sample_rate
        self.duration = self._store.duration
        return True

    def save(self) -> bool:
        self._store.data = {
            "source": os.path.basename(self.source_path),
            "sample_rate": self.sample_rate,
            "duration": self.duration,
            "speakers": self.speakers,
            "bubbles": self.bubbles,
        }
        return self._store.save()

    def mark_dirty(self) -> None:
        self._is_dirty = True

    def is_dirty(self) -> bool:
        return self._is_dirty

    def update_bubble(self, index: int, **kwargs) -> None:
        if 0 <= index < len(self.bubbles):
            for key, value in kwargs.items():
                self.bubbles[index][key] = value
            self.mark_dirty()

    def add_bubble(self, bubble: dict) -> None:
        self.bubbles.append(bubble)
        self.mark_dirty()

    def update_speaker_name(self, pyannote_id: str, display_name: str) -> None:
        self.speakers[pyannote_id] = display_name
        self.mark_dirty()

    def get_bubble(self, index: int) -> dict | None:
        if 0 <= index < len(self.bubbles):
            return self.bubbles[index]
        return None

    def get_bubble_by_time(self, time: float) -> dict | None:
        for bubble in self.bubbles:
            if bubble["start"] <= time <= bubble["end"]:
                return bubble
        return None

    def get_speaker_display_name(self, pyannote_id: str) -> str:
        return self.speakers.get(pyannote_id, pyannote_id)

    def flush(self) -> bool:
        return self._store.flush()

    def to_dict(self) -> dict:
        return {
            "source": os.path.basename(self.source_path),
            "sample_rate": self.sample_rate,
            "duration": self.duration,
            "speakers": self.speakers,
            "bubbles": self.bubbles,
        }
