"""Per-file session JSON in platformdirs.user_data_dir("Wordy")/sessions/, keyed by SHA1 of the absolute audio path; atomic writes, debounced saves."""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

import platformdirs

from wordy.config import SAMPLE_RATE

SCHEMA_VERSION = 1
TRANSCRIBE_STAGES = ("pending", "partial", "done")
DIARIZE_STAGES = ("pending", "done")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_window(window) -> None:
    if not isinstance(window, dict):
        raise ValueError("whisper window must be an object")
    for key in ("tokens", "token_timestamps", "stride"):
        if key not in window:
            raise ValueError(f"whisper window missing {key!r}")
    tokens = window["tokens"]
    if not isinstance(tokens, list) or not all(
        isinstance(token, int) and not isinstance(token, bool) for token in tokens
    ):
        raise ValueError("whisper window tokens must be a list of integers")
    timestamps = window["token_timestamps"]
    if not isinstance(timestamps, list) or not all(_is_number(value) for value in timestamps):
        raise ValueError("whisper window token_timestamps must be a list of numbers")
    if len(tokens) != len(timestamps):
        raise ValueError("whisper window tokens and token_timestamps must have equal length")
    stride = window["stride"]
    if (
        not isinstance(stride, list)
        or len(stride) != 3
        or not all(_is_number(value) for value in stride)
    ):
        raise ValueError("whisper window stride must be a list of three numbers")


def _validate_transcript_word(word) -> None:
    if not isinstance(word, dict):
        raise ValueError("transcript word must be an object")
    for key in ("start", "end", "text"):
        if key not in word:
            raise ValueError(f"transcript word missing {key!r}")
    if not _is_number(word["start"]) or not _is_number(word["end"]):
        raise ValueError("transcript word start/end must be numbers")
    if not isinstance(word["text"], str):
        raise ValueError("transcript word text must be a string")


def validate_session_data(data) -> None:
    """Strictly validate the current session schema. Missing stages are invalid."""
    if not isinstance(data, dict):
        raise ValueError("session data must be an object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version {data.get('schema_version')!r}")
    for key in (
        "source",
        "sample_rate",
        "duration",
        "stages",
        "whisper",
        "transcript_words",
        "speakers",
        "bubbles",
    ):
        if key not in data:
            raise ValueError(f"session missing {key!r}")
    if not isinstance(data["source"], str):
        raise ValueError("source must be a string")
    if not _is_number(data["sample_rate"]) or data["sample_rate"] <= 0:
        raise ValueError("sample_rate must be a positive number")
    if not _is_number(data["duration"]) or data["duration"] < 0:
        raise ValueError("duration must be a non-negative number")

    stages = data["stages"]
    if not isinstance(stages, dict):
        raise ValueError("stages must be an object")
    for key in ("transcribe", "diarize"):
        if key not in stages:
            raise ValueError(f"stages missing {key!r}")
    transcribe = stages["transcribe"]
    diarize = stages["diarize"]
    if transcribe not in TRANSCRIBE_STAGES:
        raise ValueError(f"invalid transcribe stage {transcribe!r}")
    if diarize not in DIARIZE_STAGES:
        raise ValueError(f"invalid diarize stage {diarize!r}")
    if transcribe in ("pending", "partial") and diarize != "pending":
        raise ValueError("diarize cannot start before transcription is done")

    whisper = data["whisper"]
    if not isinstance(whisper, dict):
        raise ValueError("whisper must be an object")
    for key in ("chunk_length_s", "stride_length_s", "time_precision"):
        if key not in whisper:
            raise ValueError(f"whisper missing {key!r}")
        if not _is_number(whisper[key]):
            raise ValueError(f"whisper {key} must be a number")
    if whisper["chunk_length_s"] <= 0 or whisper["stride_length_s"] < 0:
        raise ValueError("invalid whisper chunk/stride metadata")
    if whisper["time_precision"] <= 0:
        raise ValueError("whisper time_precision must be positive")
    windows = whisper.get("windows")
    if not isinstance(windows, list):
        raise ValueError("whisper windows must be a list")
    for window in windows:
        _validate_window(window)

    transcript_words = data["transcript_words"]
    if not isinstance(transcript_words, list):
        raise ValueError("transcript_words must be a list")
    for word in transcript_words:
        _validate_transcript_word(word)
    if transcribe != "done" and transcript_words:
        raise ValueError("transcript_words must be empty until transcription is done")

    speakers = data["speakers"]
    if not isinstance(speakers, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in speakers.items()
    ):
        raise ValueError("speakers must be a string-to-string object")
    bubbles = data["bubbles"]
    if not isinstance(bubbles, list) or not all(isinstance(bubble, dict) for bubble in bubbles):
        raise ValueError("bubbles must be a list of objects")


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
            validate_session_data(self._data)
        except ValueError as exc:
            print(f"Refusing to save invalid session: {exc}")
            return False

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
                data = json.load(f)
            validate_session_data(data)
            self._data = data
            self._is_dirty = False
            return True
        except json.JSONDecodeError:
            print(f"Error: Corrupted session file at {self._session_path}")
            return False
        except ValueError as exc:
            print(f"Ignoring invalid session file at {self._session_path}: {exc}")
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
    def stages(self) -> dict[str, str]:
        return self._data["stages"]

    @stages.setter
    def stages(self, value: dict[str, str]) -> None:
        self._data["stages"] = value
        self.mark_dirty()

    @property
    def whisper(self) -> dict:
        return self._data["whisper"]

    @whisper.setter
    def whisper(self, value: dict) -> None:
        self._data["whisper"] = value
        self.mark_dirty()

    @property
    def transcript_words(self) -> list[dict]:
        return self._data["transcript_words"]

    @transcript_words.setter
    def transcript_words(self, value: list[dict]) -> None:
        self._data["transcript_words"] = value
        self.mark_dirty()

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
