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

    @property
    def session_path(self) -> str:
        return str(self._store.session_path)

    def load(self) -> bool:
        if not self._store.load():
            return False

        self.speakers = self._store.speakers
        self.bubbles = self._store.bubbles
        self.stages = dict(self._store.stages)
        self.whisper = dict(self._store.whisper)
        self.whisper["windows"] = list(self._store.whisper["windows"])
        self.transcript_words = self._store.transcript_words
        self._is_dirty = False
        self.sample_rate = self._store.sample_rate
        self.duration = self._store.duration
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
        self._store.data = self._payload()
        saved = self._store.save()
        if saved:
            self._is_dirty = False
        return saved

    def mark_dirty(self) -> None:
        self._is_dirty = True

    def is_dirty(self) -> bool:
        return self._is_dirty

    def is_complete(self) -> bool:
        return self.stages["transcribe"] == "done" and self.stages["diarize"] == "done"

    def resume_index(self) -> int:
        return len(self.whisper.get("windows", []))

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
        self.mark_dirty()
        return self.save()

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
        if self._is_dirty:
            return self.save()
        return self._store.flush()

    def to_dict(self) -> dict:
        return self._payload()
