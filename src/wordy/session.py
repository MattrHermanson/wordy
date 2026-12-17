"""Session persistence via SessionStore (platform user_data_dir("Wordy")/sessions/)."""

import os

from wordy.session_store import SCHEMA_VERSION, SessionStore


class SessionManager:
    def __init__(self, source_path: str, audio_info: dict) -> None:
        self.source_path = source_path
        self.audio_info = audio_info
        self._store = SessionStore(source_path)
        self.speakers: dict[str, str] = {}  # PyAnnote ID → display name
        self.bubbles: list[dict] = []
        self.stages: dict[str, str] = {"transcribe": "pending", "diarize": "pending"}
        self.whisper: dict = {"windows": []}
        self.transcript_words: list[dict] = []
        self._is_dirty = False
        self.sample_rate = audio_info.get("sample_rate", 16000)
        self.duration = audio_info.get("duration", 0.0)
        # Leading whisper windows already validated by an earlier save; keyed on the list
        # object's identity so a replaced list (load, save_final clearing) revalidates fully.
        self._trusted_windows_id: int | None = None
        self._trusted_windows_count = 0

    def load(self) -> bool:
        data = self._store.load()
        if data is None:
            return False

        self.speakers = data["speakers"]
        self.bubbles = data["bubbles"]
        self.stages = dict(data["stages"])
        self.whisper = dict(data["whisper"])
        self.whisper["windows"] = list(data["whisper"]["windows"])
        self.transcript_words = data["transcript_words"]
        self._is_dirty = False
        self.sample_rate = data["sample_rate"]
        self.duration = data["duration"]
        return True

    def _payload(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "source": os.path.basename(self.source_path),
            "sample_rate": self.sample_rate,
            "duration": self.duration,
            "stages": dict(self.stages),
            "whisper": self.whisper,
            "transcript_words": self.transcript_words,
            "speakers": self.speakers,
            "bubbles": self.bubbles,
        }

    def save(self) -> bool:
        # Trust the leading windows validated by the previous successful save, but only while
        # it is the same list object: a replaced list (loaded, or cleared by save_final) means
        # the prefix no longer refers to data this manager already validated.
        windows = self.whisper.get("windows")
        trusted = 0
        if windows is not None and id(windows) == self._trusted_windows_id:
            trusted = min(self._trusted_windows_count, len(windows))
        saved = self._store.save(self._payload(), trusted_windows=trusted)
        if saved:
            if windows is not None:
                self._trusted_windows_id = id(windows)
                self._trusted_windows_count = len(windows)
            self._is_dirty = False
        return saved

    def mark_dirty(self) -> None:
        self._is_dirty = True

    def is_dirty(self) -> bool:
        return self._is_dirty

    def _apply_whisper_meta(self, meta: dict | None) -> None:
        if not meta:
            return
        self.whisper = {
            "chunk_length_s": meta["chunk_length_s"],
            "stride_length_s": meta["stride_length_s"],
            "time_precision": meta["time_precision"],
            "windows": self.whisper.get("windows", []),
        }

    def save_checkpoint(self, windows: list[dict], meta: dict | None = None) -> bool:
        self._apply_whisper_meta(meta)
        self.whisper.setdefault("windows", []).extend(windows)
        self.stages["transcribe"] = "partial"
        self.stages["diarize"] = "pending"
        self.mark_dirty()
        return self.save()

    def save_transcript(self, words: list[dict], meta: dict | None = None) -> bool:
        self._apply_whisper_meta(meta)
        self.transcript_words = list(words)
        self.stages["transcribe"] = "done"
        self.stages["diarize"] = "pending"
        self.whisper["windows"] = []
        self.mark_dirty()
        return self.save()

    def save_final(
        self,
        bubbles: list[dict] | None = None,
        speakers: dict[str, str] | None = None,
        duration: float | None = None,
    ) -> bool:
        if bubbles is not None:
            self.bubbles = bubbles
        if speakers is not None:
            self.speakers = speakers
        if duration is not None:
            self.duration = duration
        self.stages["transcribe"] = "done"
        self.stages["diarize"] = "done"
        self.whisper["windows"] = []
        # The word timings live on in each bubble; the flat word list is only needed to
        # resume an unfinished pipeline, so drop it to halve the stored payload.
        self.transcript_words = []
        self.mark_dirty()
        return self.save()

    def update_bubble(self, index: int, **kwargs) -> None:
        if 0 <= index < len(self.bubbles):
            for key, value in kwargs.items():
                self.bubbles[index][key] = value
            self.mark_dirty()

    def update_speaker_name(self, pyannote_id: str, display_name: str) -> None:
        self.speakers[pyannote_id] = display_name
        self.mark_dirty()

    def get_bubble(self, index: int) -> dict | None:
        if 0 <= index < len(self.bubbles):
            return self.bubbles[index]
        return None

    def get_speaker_display_name(self, pyannote_id: str) -> str:
        return self.speakers.get(pyannote_id, pyannote_id)

    def flush(self) -> bool:
        if self._is_dirty:
            return self.save()
        return True
