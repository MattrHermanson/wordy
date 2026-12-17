"""Session schema v2 tests: migration from v1, resume checkpoints, trusted-prefix saves."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


V2_WHISPER_FRESH = {
    "engine": "whispercpp",
    "model": "ggml-base.bin",
    "language": "en",
    "progress_seconds": 0.0,
    "partial_words": [],
}

WORD = {"start": 0.0, "end": 0.5, "text": "hello"}


def v1_session(**overrides) -> dict:
    data = {
        "schema_version": 1,
        "source": "audio.mp3",
        "sample_rate": 16000,
        "duration": 2.5,
        "stages": {"transcribe": "done", "diarize": "done"},
        "whisper": {
            "chunk_length_s": 30,
            "stride_length_s": 5,
            "time_precision": 0.02,
            "windows": [],
        },
        "transcript_words": [],
        "speakers": {"SPEAKER_00": "A", "SPEAKER_01": "B"},
        "bubbles": [],
    }
    data.update(overrides)
    return data


def v2_session(**overrides) -> dict:
    data = {
        "schema_version": 2,
        "source": "audio.mp3",
        "sample_rate": 16000,
        "duration": 2.5,
        "stages": {"transcribe": "pending", "diarize": "pending"},
        "whisper": dict(V2_WHISPER_FRESH),
        "transcript_words": [],
        "speakers": {},
        "bubbles": [],
    }
    data.update(overrides)
    return data


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        from wordy.session_store import SessionStore

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = patch(
            "wordy.session_store.platformdirs.user_data_dir", return_value=self._tmp.name
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.audio_path = str(Path(self._tmp.name) / "audio.mp3")
        self.store = SessionStore(self.audio_path)

    def _write_raw(self, data: dict) -> None:
        self.store._session_path.write_text(json.dumps(data), encoding="utf-8")

    def _read_raw(self) -> dict:
        return json.loads(self.store._session_path.read_text(encoding="utf-8"))

    def test_finished_v1_migrates_preserving_names_edits_and_resaves_v2(self) -> None:
        from wordy.session import SessionManager

        bubbles = [
            {
                "speaker": "SPEAKER_00",
                "start": 0.0,
                "end": 2.5,
                "text": "Edited transcript text",
                "words": [{"start": 0.0, "end": 0.5, "text": "Edited"}],
                "edited": True,
            }
        ]
        speakers = {"SPEAKER_00": "Jane Reporter", "SPEAKER_01": "B"}
        self._write_raw(v1_session(bubbles=bubbles, speakers=speakers))

        manager = SessionManager(self.audio_path, {"sample_rate": 16000, "duration": 0.0})
        self.assertTrue(manager.load())
        self.assertEqual(manager.speakers, speakers)
        self.assertEqual(manager.bubbles, bubbles)
        self.assertEqual(manager.stages, {"transcribe": "done", "diarize": "done"})
        self.assertEqual(
            manager.whisper,
            {
                "engine": "whispercpp",
                "model": "ggml-base.bin",
                "language": "en",
                "progress_seconds": 2.5,
                "partial_words": [],
            },
        )
        self.assertEqual(manager.transcript_words, [])

        on_disk = self._read_raw()
        self.assertEqual(on_disk["schema_version"], 2)
        self.assertEqual(on_disk["speakers"], speakers)
        self.assertEqual(on_disk["bubbles"], bubbles)
        self.assertEqual(on_disk["whisper"], manager.whisper)
        self.assertNotIn("windows", on_disk["whisper"])

    def test_partial_v1_migrates_to_fresh_v2_restart_state(self) -> None:
        from wordy.session import SessionManager

        bubbles = [{"speaker": "SPEAKER_00", "start": 0.0, "end": 1.0, "text": "old"}]
        self._write_raw(
            v1_session(
                stages={"transcribe": "partial", "diarize": "pending"},
                whisper={
                    "chunk_length_s": 30,
                    "stride_length_s": 5,
                    "time_precision": 0.02,
                    "windows": [
                        {
                            "tokens": [1, 2, 3],
                            "token_timestamps": [0.0, 0.1, 0.2],
                            "stride": [0, 0, 0],
                        }
                    ],
                },
                speakers={"SPEAKER_00": "Alice"},
                bubbles=bubbles,
            )
        )

        manager = SessionManager(self.audio_path, {"sample_rate": 16000, "duration": 0.0})
        self.assertTrue(manager.load())
        self.assertEqual(manager.stages, {"transcribe": "partial", "diarize": "pending"})
        self.assertEqual(manager.speakers, {"SPEAKER_00": "Alice"})
        self.assertEqual(manager.bubbles, bubbles)
        self.assertEqual(manager.whisper, V2_WHISPER_FRESH)
        self.assertEqual(manager.get_resume_state(), (0.0, []))
        self.assertNotIn("windows", manager.whisper)

        on_disk = self._read_raw()
        self.assertEqual(on_disk["schema_version"], 2)
        self.assertEqual(on_disk["whisper"], V2_WHISPER_FRESH)
        self.assertEqual(on_disk["stages"], {"transcribe": "partial", "diarize": "pending"})
        self.assertEqual(on_disk["speakers"], {"SPEAKER_00": "Alice"})
        self.assertEqual(on_disk["bubbles"], bubbles)

    def test_pending_v1_migrates_to_fresh_v2(self) -> None:
        self._write_raw(v1_session(stages={"transcribe": "pending", "diarize": "pending"}))
        data = self.store.load()
        self.assertIsNotNone(data)
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["whisper"], V2_WHISPER_FRESH)
        self.assertEqual(self._read_raw()["schema_version"], 2)

    def test_trusted_prefix_skips_leading_partial_words(self) -> None:
        from wordy.session_store import SessionStore

        data = v2_session(
            stages={"transcribe": "partial", "diarize": "pending"},
            whisper={
                **V2_WHISPER_FRESH,
                "progress_seconds": 1.0,
                "partial_words": [WORD, {"start": 0.5, "end": 1.0, "text": "world"}],
            },
        )
        self.assertTrue(self.store.save(data))

        # Mutate the leading already-validated word into an invalid shape.
        data["whisper"]["partial_words"][0] = {"start": "bad", "end": 0.5, "text": "hello"}
        with self.assertRaisesRegex(ValueError, "transcript word start/end must be numbers"):
            self.store.save(data)
        self.assertTrue(self.store.save(data, trusted_words=1))

        # A trusted count larger than the list is clamped, not an error.
        data["whisper"]["partial_words"][1] = {"start": 0.5, "text": "world"}
        self.assertTrue(self.store.save(data, trusted_words=99))

        data["whisper"]["partial_words"] = [WORD, {"start": 0.5, "end": 1.0, "text": "world"}]
        self.assertTrue(self.store.save(data))
        self.assertIsNotNone(SessionStore(self.audio_path).load())

    def test_checkpoint_resume_transcript_and_final_flow(self) -> None:
        from wordy.session import SessionManager

        meta = {"engine": "whispercpp", "model": "ggml-base.bin", "language": "en"}
        manager = SessionManager(self.audio_path, {"sample_rate": 16000, "duration": 2.5})
        self.assertEqual(manager.get_resume_state(), (0.0, []))
        self.assertTrue(manager.save_checkpoint([WORD], 0.5, meta))
        self.assertEqual(manager.stages, {"transcribe": "partial", "diarize": "pending"})
        self.assertEqual(manager.get_resume_state(), (0.5, [WORD]))

        second = {"start": 0.5, "end": 1.0, "text": "world"}
        self.assertTrue(manager.save_checkpoint([second], 1.0))
        self.assertEqual(manager.get_resume_state(), (1.0, [WORD, second]))

        resumed = SessionManager(self.audio_path, {"sample_rate": 16000, "duration": 0.0})
        self.assertTrue(resumed.load())
        self.assertEqual(resumed.get_resume_state(), (1.0, [WORD, second]))

        self.assertTrue(resumed.save_transcript([WORD, second], meta))
        self.assertEqual(resumed.stages, {"transcribe": "done", "diarize": "pending"})
        self.assertEqual(resumed.transcript_words, [WORD, second])
        self.assertEqual(resumed.whisper["progress_seconds"], 2.5)
        self.assertEqual(resumed.whisper["partial_words"], [])

        bubbles = [{"speaker": "SPEAKER_00", "start": 0.0, "end": 1.0, "text": "hi", "words": []}]
        self.assertTrue(resumed.save_final(bubbles=bubbles, speakers={"SPEAKER_00": "A"}))
        self.assertEqual(resumed.stages, {"transcribe": "done", "diarize": "done"})
        self.assertEqual(resumed.transcript_words, [])
        self.assertEqual(resumed.whisper["partial_words"], [])
        self.assertEqual(resumed.whisper["progress_seconds"], 2.5)
        self.assertEqual(self._read_raw()["bubbles"], bubbles)

    def test_strict_validation_rejects_bad_v2_payloads(self) -> None:
        base = v2_session()

        with self.assertRaisesRegex(ValueError, "whisper missing 'engine'"):
            self.store.save(
                {
                    **base,
                    "whisper": {
                        "model": "ggml-base.bin",
                        "language": "en",
                        "progress_seconds": 0.0,
                        "partial_words": [],
                    },
                }
            )

        for bad_progress in ("1.0", -1.0, True):
            with (
                self.subTest(progress_seconds=bad_progress),
                self.assertRaisesRegex(
                    ValueError, "progress_seconds must be a non-negative number"
                ),
            ):
                self.store.save(
                    {**base, "whisper": {**V2_WHISPER_FRESH, "progress_seconds": bad_progress}}
                )

        for missing in ("start", "end", "text"):
            with (
                self.subTest(missing=missing),
                self.assertRaisesRegex(ValueError, f"transcript word missing {missing!r}"),
            ):
                word = {key: value for key, value in WORD.items() if key != missing}
                partial = v2_session(
                    stages={"transcribe": "partial", "diarize": "pending"},
                    whisper={**V2_WHISPER_FRESH, "progress_seconds": 0.5, "partial_words": [word]},
                )
                self.store.save(partial)

        with self.assertRaisesRegex(
            ValueError, "transcript_words must be empty until transcription is done"
        ):
            self.store.save(
                v2_session(
                    stages={"transcribe": "partial", "diarize": "pending"},
                    transcript_words=[WORD],
                )
            )

        with self.assertRaisesRegex(
            ValueError, "partial_words must be empty once transcription is done"
        ):
            self.store.save(
                v2_session(
                    stages={"transcribe": "done", "diarize": "done"},
                    whisper={**V2_WHISPER_FRESH, "progress_seconds": 2.5, "partial_words": [WORD]},
                )
            )

        with self.assertRaisesRegex(ValueError, "unsupported schema_version 3"):
            self.store.save({**base, "schema_version": 3})

        self._write_raw({**base, "schema_version": 3})
        self.assertIsNone(self.store.load())

        bad_v2 = v2_session()
        bad_v2["whisper"] = {**V2_WHISPER_FRESH, "progress_seconds": "nope"}
        self._write_raw(bad_v2)
        self.assertIsNone(self.store.load())
        self.assertEqual(self._read_raw()["whisper"]["progress_seconds"], "nope")


if __name__ == "__main__":
    unittest.main()
