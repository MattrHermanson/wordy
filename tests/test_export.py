"""Export renderers: exact output for each supported format."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from wordy.export import ExportManager


class FakeSession:
    """Just the surface ExportManager touches on SessionManager."""

    source_path = "/recordings/interview.mp4"

    def __init__(self, bubbles=None) -> None:
        self.bubbles = (
            bubbles
            if bubbles is not None
            else [
                {
                    "speaker": "SPEAKER_00",
                    "start": 1.0,
                    "end": 4.25,
                    "text": "Hello there.",
                    "words": [],
                    "edited": False,
                },
                {
                    "speaker": "SPEAKER_01",
                    "start": 4.5,
                    "end": 9.0,
                    "text": "Hi, good to be here.",
                    "words": [],
                    "edited": False,
                },
            ]
        )
        self.speakers = {"SPEAKER_00": "A", "SPEAKER_01": "B"}

    def get_speaker_display_name(self, pyannote_id: str) -> str:
        return self.speakers.get(pyannote_id, pyannote_id)


class ExportRendererTests(unittest.TestCase):
    def test_txt_default_options(self) -> None:
        out = ExportManager(FakeSession(), format="txt")._render_txt()
        self.assertEqual(
            out,
            "Speaker A (00:04)\nHello there.\n\nSpeaker B (00:09)\nHi, good to be here.\n",
        )

    def test_txt_without_speakers_and_timestamps(self) -> None:
        manager = ExportManager(
            FakeSession(), format="txt", include_speakers=False, include_timestamps=False
        )
        self.assertEqual(manager._render_txt(), "Hello there.\n\nHi, good to be here.\n")

    def test_md_includes_heading_and_turns(self) -> None:
        out = ExportManager(FakeSession(), format="md")._render_md()
        self.assertTrue(out.startswith("# Transcript\n\n### A — 00:04\nHello there.\n"))
        self.assertIn("### B — 00:09\nHi, good to be here.\n", out)

    def test_srt_numbers_cues_with_comma_timestamps(self) -> None:
        out = ExportManager(FakeSession(), format="srt")._render_srt()
        self.assertEqual(
            out,
            "1\n00:00:01,000 --> 00:00:04,250\nSpeaker A: Hello there.\n"
            "\n2\n00:00:04,500 --> 00:00:09,000\nSpeaker B: Hi, good to be here.\n",
        )

    def test_srt_without_speakers(self) -> None:
        manager = ExportManager(FakeSession(), format="srt", include_speakers=False)
        self.assertIn("00:00:01,000 --> 00:00:04,250\nHello there.", manager._render_srt())
        self.assertNotIn("Speaker", manager._render_srt())

    def test_vtt_has_header_and_period_timestamps(self) -> None:
        out = ExportManager(FakeSession(), format="vtt")._render_vtt()
        self.assertTrue(out.startswith("WEBVTT\n\n00:00:01.000 --> 00:00:04.250\n"))
        self.assertIn("Speaker B: Hi, good to be here.\n", out)

    def test_hour_long_timestamps_pad_hours(self) -> None:
        bubble = {
            "speaker": "SPEAKER_00",
            "start": 3600.0,
            "end": 3661.5,
            "text": "Long haul.",
            "words": [],
            "edited": False,
        }
        session = FakeSession([bubble])
        srt = ExportManager(session, format="srt")._render_srt()
        vtt = ExportManager(session, format="vtt")._render_vtt()
        self.assertIn("01:00:00,000 --> 01:01:01,500", srt)
        self.assertIn("01:00:00.000 --> 01:01:01.500", vtt)

    def test_unknown_format_raises(self) -> None:
        with self.assertRaises(ValueError):
            ExportManager(FakeSession(), format="pdf")

    def test_generate_export_path_uses_format_extension(self) -> None:
        manager = ExportManager(FakeSession(), format="md")
        self.assertTrue(manager.generate_export_path("/a/b/call.wav").endswith("call.md"))

    def test_export_writes_file_and_rejects_empty_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "out.md")
            manager = ExportManager(FakeSession(), path, format="md")
            self.assertTrue(manager.export())
            written = Path(path).read_text(encoding="utf-8")
            self.assertIn("# Transcript", written)

        self.assertFalse(ExportManager(FakeSession(bubbles=[]), format="txt").export())
        self.assertFalse(ExportManager(None, format="txt").export())


if __name__ == "__main__":
    unittest.main()
