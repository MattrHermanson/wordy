"""Per-file session JSON in platformdirs.user_data_dir("Wordy")/sessions/, keyed by SHA1 of the absolute audio path; atomic writes, debounced saves."""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

import platformdirs

from wordy.config import SAMPLE_RATE


class SessionStore:
    def __init__(self, audio_path: str) -> None:
        self.audio_path = os.path.abspath(audio_path)
        self._store_dir = self._get_store_directory()
        self._session_path = self._get_session_path()
        self._is_dirty = False
        self._last_save_time: float | None = None
        self._debounce_delay = 1.0  # seconds
        self._save_callback: callable | None = None

    def _get_store_directory(self) -> Path:
        base = platformdirs.user_data_dir("Wordy")
        sessions_dir = Path(base) / "sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)
        return sessions_dir

    def _get_session_path(self) -> Path:
        hash_key = hashlib.sha1(self.audio_path.encode("utf-8")).hexdigest()
        return self._store_dir / f"{hash_key}.json"

    @property
    def session_path(self) -> Path:
        return self._session_path

    def _debounced_save(self) -> None:
        now = time.time()
        if self._save_callback and self._last_save_time:
            if now - self._last_save_time < self._debounce_delay:
                return
        self._last_save_time = now
        if self._save_callback:
            self._save_callback()

    def schedule_save(self, callback: callable) -> None:
        self._save_callback = callback

    def mark_dirty(self) -> None:
        self._is_dirty = True
        self._debounced_save()

    def is_dirty(self) -> bool:
        return self._is_dirty

    def save(self) -> bool:
        """Save with atomic write (temp file, then os.replace)."""
        if not self._is_dirty:
            return True

        try:
            fd, temp_path = tempfile.mkstemp(suffix=".json", prefix="session_", dir=self._store_dir)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, separators=(",", ":"), ensure_ascii=False)

                os.replace(temp_path, self._session_path)
                self._is_dirty = False
                self._last_save_time = time.time()
                return True
            except Exception:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
                raise

        except Exception as e:
            print(f"Error saving session: {e}")
            return False

    def flush(self) -> bool:
        if self._is_dirty:
            return self.save()
        return True

    def load(self) -> bool:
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
        return self._data

    @data.setter
    def data(self, value: dict) -> None:
        self._data = value
        self.mark_dirty()

    def update_bubble(self, index: int, **kwargs) -> None:
        if 0 <= index < len(self._data.get("bubbles", [])):
            for key, value in kwargs.items():
                self._data["bubbles"][index][key] = value
            self.mark_dirty()

    def update_speaker_name(self, pyannote_id: str, display_name: str) -> None:
        self._data["speakers"][pyannote_id] = display_name
        self.mark_dirty()

    def get_speaker_display_name(self, pyannote_id: str) -> str:
        return self._data.get("speakers", {}).get(pyannote_id, pyannote_id)

    @property
    def bubbles(self) -> list[dict]:
        return self._data.get("bubbles", [])

    @bubbles.setter
    def bubbles(self, value: list[dict]) -> None:
        self._data["bubbles"] = value
        self.mark_dirty()

    @property
    def speakers(self) -> dict[str, str]:
        return self._data.get("speakers", {})

    @speakers.setter
    def speakers(self, value: dict[str, str]) -> None:
        self._data["speakers"] = value
        self.mark_dirty()

    @property
    def sample_rate(self) -> int:
        return self._data.get("sample_rate", SAMPLE_RATE)

    @sample_rate.setter
    def sample_rate(self, value: int) -> None:
        self._data["sample_rate"] = value

    @property
    def duration(self) -> float:
        return self._data.get("duration", 0.0)

    @duration.setter
    def duration(self, value: float) -> None:
        self._data["duration"] = value


def list_sessions() -> list[Path]:
    store_dir = Path(platformdirs.user_data_dir("Wordy")) / "sessions"
    if not store_dir.exists():
        return []
    return sorted(store_dir.glob("*.json"))


def total_size_bytes() -> int:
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
