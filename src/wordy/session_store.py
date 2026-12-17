"""Per-file session JSON in platformdirs.user_data_dir("Wordy")/sessions/, keyed by SHA1 of the absolute audio path; atomic writes."""

import hashlib
import json
import os
from pathlib import Path

import platformdirs

from wordy.utils import write_json_atomic

SCHEMA_VERSION = 2
TRANSCRIBE_STAGES = ("pending", "partial", "done")
DIARIZE_STAGES = ("pending", "done")

WHISPER_ENGINE = "whispercpp"
WHISPER_MODEL = "ggml-base.bin"
WHISPER_LANGUAGE = "en"


def fresh_whisper(progress_seconds: float = 0.0) -> dict:
    """Return a fresh v2 whisper checkpoint payload (no transcribed words yet)."""
    return {
        "engine": WHISPER_ENGINE,
        "model": WHISPER_MODEL,
        "language": WHISPER_LANGUAGE,
        "progress_seconds": progress_seconds,
        "partial_words": [],
    }


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_whisper_meta(whisper) -> None:
    if not isinstance(whisper, dict):
        raise ValueError("whisper must be an object")
    for key in ("engine", "model", "language"):
        if key not in whisper:
            raise ValueError(f"whisper missing {key!r}")
        if not isinstance(whisper[key], str):
            raise ValueError(f"whisper {key} must be a string")
    if "progress_seconds" not in whisper:
        raise ValueError("whisper missing 'progress_seconds'")
    progress_seconds = whisper["progress_seconds"]
    if not _is_number(progress_seconds) or progress_seconds < 0:
        raise ValueError("whisper progress_seconds must be a non-negative number")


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


def validate_session_data(data, trusted_words: int = 0) -> None:
    """Strictly validate the current session schema. Missing stages are invalid.
    `trusted_words` is a count of leading whisper partial_words taken as already validated
    (they were checked by an earlier successful save and are never mutated in place), which
    keeps per-checkpoint saves O(new words) instead of O(all partial words)."""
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
    _validate_whisper_meta(whisper)
    partial_words = whisper.get("partial_words")
    if not isinstance(partial_words, list):
        raise ValueError("whisper partial_words must be a list")
    # Clamp to the actual length: a shorter list than the trusted prefix (e.g. the words
    # were cleared) is not an error, it just means there is nothing left to trust.
    trusted = max(0, min(trusted_words, len(partial_words)))
    for word in partial_words[trusted:]:
        _validate_transcript_word(word)
    if transcribe == "done" and partial_words:
        raise ValueError("whisper partial_words must be empty once transcription is done")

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


def _migrate_v1_to_v2(data: dict) -> dict:
    """Upgrade a schema v1 session to v2 without losing speakers, bubbles, or edits.

    Finished v1 sessions (transcribe == "done") keep their transcript state and become
    finished v2 sessions with progress_seconds = duration and no partial_words. Pending and
    partial v1 sessions keep their identity, stages, speakers, and bubbles, but the old
    window checkpoint is meaningless to the new engine, so whisper resets to a fresh v2
    payload (progress_seconds 0.0) and transcription restarts from the beginning."""
    stages = data.get("stages")
    if not isinstance(stages, dict):
        raise ValueError("stages must be an object")
    old_whisper = data.get("whisper")
    if not isinstance(old_whisper, dict):
        raise ValueError("whisper must be an object")
    for key in ("chunk_length_s", "stride_length_s", "time_precision"):
        if key not in old_whisper:
            raise ValueError(f"whisper missing {key!r}")
        if not _is_number(old_whisper[key]):
            raise ValueError(f"whisper {key} must be a number")
    if old_whisper["chunk_length_s"] <= 0 or old_whisper["stride_length_s"] < 0:
        raise ValueError("invalid whisper chunk/stride metadata")
    if old_whisper["time_precision"] <= 0:
        raise ValueError("whisper time_precision must be positive")
    if not isinstance(old_whisper.get("windows"), list):
        raise ValueError("whisper windows must be a list")

    finished = stages.get("transcribe") == "done"
    migrated = dict(data)
    migrated["schema_version"] = SCHEMA_VERSION
    migrated["stages"] = dict(stages)
    migrated["whisper"] = fresh_whisper(data.get("duration", 0.0) if finished else 0.0)
    return migrated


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

    def save(self, data: dict, *, trusted_words: int = 0) -> bool:
        """Save with atomic write. Invalid data raises: a save that would be refused is a
        developer bug, not a runtime condition. `trusted_words` skips re-validating that
        many leading whisper partial_words (they were validated by a previous successful
        save)."""
        validate_session_data(data, trusted_words=trusted_words)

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
            schema_version = data.get("schema_version") if isinstance(data, dict) else None
            if (
                isinstance(schema_version, int)
                and not isinstance(schema_version, bool)
                and schema_version == 1
            ):
                data = _migrate_v1_to_v2(data)
                validate_session_data(data)
                # Persist the upgrade so v1 files become v2 on disk as soon as they load.
                self.save(data)
                return data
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
