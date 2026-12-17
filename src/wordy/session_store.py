"""Per-file session JSON in platformdirs.user_data_dir("Wordy")/sessions/, keyed by SHA1 of the absolute audio path; atomic writes."""

import hashlib
import json
import os
from pathlib import Path

import platformdirs

from wordy.utils import write_json_atomic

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


def validate_session_data(data, trusted_windows: int = 0) -> None:
    """Strictly validate the current session schema. Missing stages are invalid.
    `trusted_windows` is a count of leading whisper windows taken as already validated
    (they were checked by an earlier successful save and are never mutated in place), which
    keeps per-checkpoint saves O(new windows) instead of O(all windows)."""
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
    # Clamp to the actual length: a shorter list than the trusted prefix (e.g. the windows
    # were cleared) is not an error, it just means there is nothing left to trust.
    trusted = max(0, min(trusted_windows, len(windows)))
    for window in windows[trusted:]:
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

    def _get_store_directory(self) -> Path:
        base = platformdirs.user_data_dir("Wordy")
        sessions_dir = Path(base) / "sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)
        return sessions_dir

    def _get_session_path(self) -> Path:
        hash_key = hashlib.sha1(self.audio_path.encode("utf-8")).hexdigest()
        return self._store_dir / f"{hash_key}.json"

    def save(self, data: dict, *, trusted_windows: int = 0) -> bool:
        """Save with atomic write. Invalid data raises: a save that would be refused is a
        developer bug, not a runtime condition. `trusted_windows` skips re-validating that
        many leading whisper windows (they were validated by a previous successful save)."""
        validate_session_data(data, trusted_windows=trusted_windows)

        try:
            write_json_atomic(self._session_path, data, prefix="session_", compact=True)
            return True
        except Exception as e:
            print(f"Error saving session: {e}")
            return False

    def load(self) -> dict | None:
        if not self._session_path.exists():
            return None

        try:
            with open(self._session_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            validate_session_data(data)
            return data
        except json.JSONDecodeError:
            print(f"Error: Corrupted session file at {self._session_path}")
            return None
        except ValueError as exc:
            print(f"Ignoring invalid session file at {self._session_path}: {exc}")
            return None
        except Exception as e:
            print(f"Error loading session: {e}")
            return None
