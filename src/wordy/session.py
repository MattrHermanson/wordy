"""Session persistence module for Wordy transcription sessions.

Manages loading and saving session state to a sidecar JSON file (<source>.wordy.json).
Stores edits, speaker renames, and bubble state so that reopening a file reloads
the saved state without re-transcription.
"""

import json
import os
from typing import Optional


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
        self.sidecar_path = self._get_sidecar_path()
        self.speakers: dict[str, str] = {}  # PyAnnote ID → display name
        self.bubbles: list[dict] = []
        self._is_dirty = False  # Track if session has unsaved changes
        self.sample_rate = audio_info.get("sample_rate", 16000)
        self.duration = audio_info.get("duration", 0.0)

    def _get_sidecar_path(self) -> str:
        """Return path to sidecar JSON file next to source."""
        parent = os.path.dirname(self.source_path)
        name = os.path.basename(self.source_path)
        name_without_ext, ext = os.path.splitext(name)
        return os.path.join(parent, f"{name_without_ext}.wordy.json")

    def load(self) -> bool:
        """
        Load session from sidecar JSON file.

        Returns:
            True if loaded successfully, False if no sidecar exists
        """
        if not os.path.exists(self.sidecar_path):
            return False

        try:
            with open(self.sidecar_path, "r") as f:
                data = json.load(f)

            self._validate_and_convert(data)
            self.speakers = data.get("speakers", {})
            self.bubbles = data.get("bubbles", [])
            self._is_dirty = False
            return True

        except json.JSONDecodeError:
            print(f"Error: Corrupted session file at {self.sidecar_path}")
            return False
        except Exception as e:
            print(f"Error loading session: {e}")
            return False

    def _validate_and_convert(self, data: dict) -> None:
        """Validate JSON data and convert to internal representation."""
        # Extract basic audio info
        self.sample_rate = data.get("sample_rate", 16000)
        self.duration = data.get("duration", 0.0)

        # Validate speakers dict (PyAnnote ID → display name)
        speakers = data.get("speakers", {})
        if not isinstance(speakers, dict):
            raise ValueError("Invalid speakers format")

        # Validate bubbles list
        bubbles = data.get("bubbles", [])
        if not isinstance(bubbles, list):
            raise ValueError("Invalid bubbles format")

        # Convert bubbles to internal representation
        self.bubbles = []
        for bubble in bubbles:
            converted = {
                "speaker": bubble.get("speaker", ""),
                "start": bubble.get("start", 0.0),
                "end": bubble.get("end", 0.0),
                "words": bubble.get("words", []),
                "text": bubble.get("text", ""),
                "edited": bubble.get("edited", False),
            }
            self.bubbles.append(converted)

    def save(self) -> bool:
        """
        Save session to sidecar JSON file.

        Returns:
            True if saved successfully, False on error
        """
        try:
            data = {
                "source": os.path.basename(self.source_path),
                "sample_rate": self.sample_rate,
                "duration": self.duration,
                "speakers": self.speakers,
                "bubbles": self.bubbles,
            }

            # Write with pretty formatting
            with open(self.sidecar_path, "w") as f:
                json.dump(data, f, indent=2)

            self._is_dirty = False
            return True

        except Exception as e:
            print(f"Error saving session: {e}")
            return False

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

    def get_bubble(self, index: int) -> Optional[dict]:
        """Get bubble by index."""
        if 0 <= index < len(self.bubbles):
            return self.bubbles[index]
        return None

    def get_bubble_by_time(self, time: float) -> Optional[dict]:
        """Get bubble containing the given time."""
        for bubble in self.bubbles:
            if bubble["start"] <= time <= bubble["end"]:
                return bubble
        return None

    def get_speaker_display_name(self, pyannote_id: str) -> str:
        """Get display name for a PyAnnote speaker ID."""
        return self.speakers.get(pyannote_id, pyannote_id)

    def to_dict(self) -> dict:
        """Convert session to dictionary for serialization."""
        return {
            "source": os.path.basename(self.source_path),
            "sample_rate": self.sample_rate,
            "duration": self.duration,
            "speakers": self.speakers,
            "bubbles": self.bubbles,
        }
