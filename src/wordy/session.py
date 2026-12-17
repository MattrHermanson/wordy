"""Session persistence via SessionStore (platform user_data_dir("Wordy")/sessions/).

The active transcription checkpoint lives in `session.whisper`: v2 session files store
`{"engine", "model", "language", "progress_seconds", "partial_words"}`. Resume state for an
unfinished transcription is `session.whisper["progress_seconds"]` (seconds of audio already
transcribed) plus `session.whisper["partial_words"]` (words produced so far); use
`SessionManager.get_resume_state()` to read both at once.
"""

import os

from wordy.session_store import SCHEMA_VERSION, SessionStore, fresh_whisper


class SessionManager:
    """Owns one file's session state and persists schema v2 checkpoints/finals.

    Checkpoint flow: `save_checkpoint` appends only the new words from each engine
    checkpoint; `save_transcript` records the complete word list and marks transcribe done;
    `save_final` drops the flat word list once bubbles carry the word timings.
    """

    def __init__(self, source_path: str, audio_info: dict) -> None:
        self.source_path = source_path
        self.audio_info = audio_info
        self._store = SessionStore(source_path)
        self.speakers: dict[str, str] = {}  # PyAnnote ID → display name
        self.bubbles: list[dict] = []
        self.stages: dict[str, str] = {"transcribe": "pending", "diarize": "pending"}
        self.whisper: dict = fresh_whisper()
        self.transcript_words: list[dict] = []
        self._is_dirty = False
        self.sample_rate = audio_info.get("sample_rate", 16000)
        self.duration = audio_info.get("duration", 0.0)
        # Leading partial_words already validated by an earlier save; keyed on the list
        # object's identity so a replaced list (load, save_transcript/final clearing)
        # revalidates fully.
        self._trusted_words_id: int | None = None
        self._trusted_words_count = 0

    def load(self) -> bool:
        data = self._store.load()
        if data is None:
            return False

        self.speakers = data["speakers"]
        self.bubbles = data["bubbles"]
        self.stages = dict(data["stages"])
        self.whisper = dict(data["whisper"])
        self.whisper["partial_words"] = list(data["whisper"]["partial_words"])
        self.transcript_words = data["transcript_words"]
        self._is_dirty = False
        self.sample_rate = data["sample_rate"]
        self.duration = data["duration"]
        self._trusted_words_id = None
        self._trusted_words_count = 0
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
        # Trust the leading partial_words validated by the previous successful save, but
        # only while it is the same list object: a replaced list (loaded, or cleared by
        # save_transcript/save_final) means the prefix no longer refers to data this
        # manager already validated.
        partial_words = self.whisper.get("partial_words")
        trusted = 0
        if partial_words is not None and id(partial_words) == self._trusted_words_id:
            trusted = min(self._trusted_words_count, len(partial_words))
        saved = self._store.save(self._payload(), trusted_words=trusted)
        if saved:
            if partial_words is not None:
                self._trusted_words_id = id(partial_words)
                self._trusted_words_count = len(partial_words)
            self._is_dirty = False
        return saved

    def mark_dirty(self) -> None:
        self._is_dirty = True

    def is_dirty(self) -> bool:
        return self._is_dirty

    def _apply_whisper_meta(self, meta: dict | None) -> None:
        if not meta:
            return
        for key in ("engine", "model", "language"):
            if key in meta:
                self.whisper[key] = meta[key]

    def get_resume_state(self) -> tuple[float, list[dict]]:
        """Return `(progress_seconds, partial_words)` from the active whisper checkpoint.

        A fresh, pending, or finished session yields `(0.0, [])` or `(duration, [])`; a
        partial session yields the audio offset to resume from and the words already
        produced. The same values are available directly on `self.whisper`."""
        return self.whisper["progress_seconds"], list(self.whisper["partial_words"])

    def save_checkpoint(
        self,
        new_words: list[dict],
        progress_seconds: float,
        meta: dict | None = None,
    ) -> bool:
        """Persist a transcription checkpoint. `new_words` must contain only words produced
        since the previous checkpoint; they are appended to `whisper["partial_words"]`.
        `progress_seconds` is the audio position reached (resume offset). `meta` may supply
        `engine`, `model`, and `language` (missing keys keep their current values)."""
        self._apply_whisper_meta(meta)
        self.whisper.setdefault("partial_words", []).extend(new_words)
        self.whisper["progress_seconds"] = progress_seconds
        self.stages["transcribe"] = "partial"
        self.stages["diarize"] = "pending"
        self.mark_dirty()
        return self.save()

    def save_transcript(self, words: list[dict], meta: dict | None = None) -> bool:
        """Persist the completed transcription (`words` is the full word list):
        transcript_words gets the full list, progress_seconds becomes the duration, and
        partial_words is cleared."""
        self._apply_whisper_meta(meta)
        self.transcript_words = list(words)
        self.stages["transcribe"] = "done"
        self.stages["diarize"] = "pending"
        self.whisper["progress_seconds"] = self.duration
        self.whisper["partial_words"] = []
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
        self.whisper["progress_seconds"] = self.duration
        self.whisper["partial_words"] = []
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
