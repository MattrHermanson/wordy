"""Session store module for Wordy transcription sessions.

Manages session persistence in platform user_data_dir("Wordy")/sessions/
using SHA1 hashes of audio paths for file naming. Provides atomic writes,
debounced autosave, and session management utilities.
"""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Optional

import platformdirs

from wordy.config import SAMPLE_RATE


class SessionStore:
    """Stores Wordy transcription sessions in platform user data directory."""

    def __init__(self, audio_path: str) -> None:
        """
        Initialize session store for a specific audio file.

        Args:
            audio_path: Path to the source audio file
        """
        self.audio_path = os.path.abspath(audio_path)
        self._store_dir = self._get_store_directory()
        self._session_path = self._get_session_path()
        self._is_dirty = False
        self._last_save_time: Optional[float] = None
        self._debounce_delay = 1.0  # seconds
        self._save_callback: Optional[callable] = None

    def _get_store_directory(self) -> Path:
        """Return the platform user data directory for Wordy sessions."""
        base = platformdirs.user_data_dir("Wordy")
        sessions_dir = Path(base) / "sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)
        return sessions_dir

    def _get_session_path(self) -> Path:
        """Return path to session file based on SHA1 hash of audio path."""
        hash_key = hashlib.sha1(self.audio_path.encode("utf-8")).hexdigest()
        return self._store_dir / f"{hash_key}.json"

    @property
    def session_path(self) -> Path:
        """Return the full path to the session file."""
        return self._session_path

    def _debounced_save(self) -> None:
        """Schedule a debounced save if not already pending."""
        now = time.time()
        if self._save_callback and self._last_save_time:
            if now - self._last_save_time < self._debounce_delay:
                return
        self._last_save_time = now
        if self._save_callback:
            self._save_callback()

    def schedule_save(self, callback: callable) -> None:
        """
        Set the save callback for debounced autosave.

        Args:
            callback: Function to call when save is triggered
        """
        self._save_callback = callback

    def mark_dirty(self) -> None:
        """Mark session as having unsaved changes."""
        self._is_dirty = True
        self._debounced_save()

    def is_dirty(self) -> bool:
        """Check if session has unsaved changes."""
        return self._is_dirty

    def save(self) -> bool:
        """
        Save session to file with atomic write.

        Returns:
            True if saved successfully, False on error
        """
        if not self._is_dirty:
            return True

        try:
            # Write to temp file first
            fd, temp_path = tempfile.mkstemp(suffix=".json", prefix="session_", dir=self._store_dir)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, separators=(",", ":"), ensure_ascii=False)

                # Atomic replace
                os.replace(temp_path, self._session_path)
                self._is_dirty = False
                self._last_save_time = time.time()
                return True
            except Exception:
                # Clean up temp file on error
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
                raise

        except Exception as e:
            print(f"Error saving session: {e}")
            return False

    def flush(self) -> bool:
        """Force save immediately (used on quit)."""
        if self._is_dirty:
            return self.save()
        return True

    def load(self) -> bool:
        """
        Load session from file.

        Returns:
            True if loaded successfully, False if no session exists
        """
        if not self._session_path.exists():
            return False

        try:
            with open(self._session_path, "r", encoding="utf-8") as f:
                self._data = json.load(f)
            self._is_dirty = False
            return True
        except json.JSONDecodeError:
            print(f"Error: Corrupted session file at {self._session_path}")
            return False
        except Exception as e:
            print(f"Error loading session: {e}")
            return False

    @property
    def data(self) -> dict:
        """Get session data."""
        return self._data

    @data.setter
    def data(self, value: dict) -> None:
        """Set session data and mark as dirty."""
        self._data = value
        self.mark_dirty()

    def update_bubble(self, index: int, **kwargs) -> None:
        """
        Update a bubble's fields and mark as dirty.

        Args:
            index: Bubble index to update
            **kwargs: Fields to update (text, edited, words, etc.)
        """
        if 0 <= index < len(self._data.get("bubbles", [])):
            for key, value in kwargs.items():
                self._data["bubbles"][index][key] = value
            self.mark_dirty()

    def update_speaker_name(self, pyannote_id: str, display_name: str) -> None:
        """
        Update speaker display name mapping.

        Args:
            pyannote_id: Original PyAnnote speaker ID
            display_name: New display name
        """
        self._data["speakers"][pyannote_id] = display_name
        self.mark_dirty()

    def get_speaker_display_name(self, pyannote_id: str) -> str:
        """Get display name for a PyAnnote speaker ID."""
        return self._data.get("speakers", {}).get(pyannote_id, pyannote_id)

    @property
    def bubbles(self) -> list[dict]:
        """Get bubbles list."""
        return self._data.get("bubbles", [])

    @bubbles.setter
    def bubbles(self, value: list[dict]) -> None:
        """Set bubbles and mark as dirty."""
        self._data["bubbles"] = value
        self.mark_dirty()

    @property
    def speakers(self) -> dict[str, str]:
        """Get speakers dict."""
        return self._data.get("speakers", {})

    @speakers.setter
    def speakers(self, value: dict[str, str]) -> None:
        """Set speakers and mark as dirty."""
        self._data["speakers"] = value
        self.mark_dirty()

    @property
    def sample_rate(self) -> int:
        """Get sample rate."""
        return self._data.get("sample_rate", SAMPLE_RATE)

    @sample_rate.setter
    def sample_rate(self, value: int) -> None:
        """Set sample rate."""
        self._data["sample_rate"] = value

    @property
    def duration(self) -> float:
        """Get duration."""
        return self._data.get("duration", 0.0)

    @duration.setter
    def duration(self, value: float) -> None:
        """Set duration."""
        self._data["duration"] = value


def list_sessions() -> list[Path]:
    """
    List all session files in the store directory.

    Returns:
        List of session file paths
    """
    store_dir = Path(platformdirs.user_data_dir("Wordy")) / "sessions"
    if not store_dir.exists():
        return []
    return sorted(store_dir.glob("*.json"))


def total_size_bytes() -> int:
    """
    Calculate total size of all session files.

    Returns:
        Total size in bytes
    """
    store_dir = Path(platformdirs.user_data_dir("Wordy")) / "sessions"
    if not store_dir.exists():
        return 0

    total = 0
    for session_file in store_dir.glob("*.json"):
        try:
            total += session_file.stat().st_size
        except OSError:
            pass
    return total


def delete_all() -> int:
    """
    Delete all session files.

    Returns:
        Number of files deleted
    """
    store_dir = Path(platformdirs.user_data_dir("Wordy")) / "sessions"
    if not store_dir.exists():
        return 0

    count = 0
    for session_file in store_dir.glob("*.json"):
        try:
            session_file.unlink()
            count += 1
        except OSError:
            pass
    return count
