"""Session persistence module for Wordy transcription sessions.

Manages loading and saving session state using session_store.py for
persistent storage in platform user_data_dir("Wordy")/sessions/.
Stores edits, speaker renames, and bubble state so that reopening a
file reloads the saved state without re-transcription.
"""

import os

from wordy.session_store import SessionStore


class SessionManager:
    """Manages session persistence for Wordy transcription sessions."""

    def __init__(self, source_path: str, audio_info: dict) -> None:
        """
        Initialize session manager.

        Args:
            source_path: Path to source audio file
            audio_info: Dict with 'sample_rate' and 'duration'
        """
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
        """Return the session file path."""
        return str(self._store.session_path)

    def load(self) -> bool:
        """
        Load session from store.

        Returns:
            True if loaded successfully, False if no session exists
        """
        if not self._store.load():
            return False

        self.speakers = self._store.speakers
        self.bubbles = self._store.bubbles
        self._is_dirty = False
        self.sample_rate = self._store.sample_rate
        self.duration = self._store.duration
        return True

    def save(self) -> bool:
        """
        Save session to store.

        Returns:
            True if saved successfully, False on error
        """
        self._store.data = {
            "source": os.path.basename(self.source_path),
            "sample_rate": self.sample_rate,
            "duration": self.duration,
            "speakers": self.speakers,
            "bubbles": self.bubbles,
        }
        return self._store.save()

    def mark_dirty(self) -> None:
        """Mark session as having unsaved changes."""
        self._is_dirty = True

    def is_dirty(self) -> bool:
        """Check if session has unsaved changes."""
        return self._is_dirty

    def update_bubble(self, index: int, **kwargs) -> None:
        """
        Update a bubble's fields and mark as dirty.

        Args:
            index: Bubble index to update
            **kwargs: Fields to update (text, edited, words, etc.)
        """
        if 0 <= index < len(self.bubbles):
            for key, value in kwargs.items():
                self.bubbles[index][key] = value
            self.mark_dirty()

    def add_bubble(self, bubble: dict) -> None:
        """Add a new bubble and mark as dirty."""
        self.bubbles.append(bubble)
        self.mark_dirty()

    def update_speaker_name(self, pyannote_id: str, display_name: str) -> None:
        """
        Update speaker display name mapping.

        Args:
            pyannote_id: Original PyAnnote speaker ID (e.g., SPEAKER_00)
            display_name: New display name (e.g., Speaker00)
        """
        self.speakers[pyannote_id] = display_name
        self.mark_dirty()

    def get_bubble(self, index: int) -> dict | None:
        """Get bubble by index."""
        if 0 <= index < len(self.bubbles):
            return self.bubbles[index]
        return None

    def get_bubble_by_time(self, time: float) -> dict | None:
        """Get bubble containing the given time."""
        for bubble in self.bubbles:
            if bubble["start"] <= time <= bubble["end"]:
                return bubble
        return None

    def get_speaker_display_name(self, pyannote_id: str) -> str:
        """Get display name for a PyAnnote speaker ID."""
        return self.speakers.get(pyannote_id, pyannote_id)

    def flush(self) -> bool:
        """Force save immediately (used on quit)."""
        return self._store.flush()

    def to_dict(self) -> dict:
        """Convert session to dictionary for serialization."""
        return {
            "source": os.path.basename(self.source_path),
            "sample_rate": self.sample_rate,
            "duration": self.duration,
            "speakers": self.speakers,
            "bubbles": self.bubbles,
        }
