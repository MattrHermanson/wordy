"""Smoke tests: module imports, headless App construction, and SessionStore validation."""

from __future__ import annotations

import importlib
import pkgutil
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


class SmokeTests(unittest.TestCase):
    def test_all_modules_import(self) -> None:
        import wordy

        package_dir = Path(wordy.__file__).resolve().parent
        modules = [f"wordy.{info.name}" for info in pkgutil.iter_modules([str(package_dir)])]
        modules += [
            f"wordy.app.{info.name}" for info in pkgutil.iter_modules([str(package_dir / "app")])
        ]
        self.assertIn("wordy.app.app", modules)
        for name in sorted(modules):
            with self.subTest(module=name):
                importlib.import_module(name)

    def test_app_boots_headless(self) -> None:
        try:
            from wordy.app import App

            app = App()
        except tk.TclError as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        try:
            app.withdraw()
            app.update_idletasks()
            self.assertEqual(app.current, "nofile")
            self.assertIsNotNone(app.no_file_screen)
            self.assertIsNotNone(app.main_screen)
        finally:
            app.on_quit()

    def test_session_store_rejects_fresh_whisper_meta_and_roundtrips(self) -> None:
        from wordy.session_store import SessionStore

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("wordy.session_store.platformdirs.user_data_dir", return_value=tmp),
        ):
            audio_path = str(Path(tmp) / "audio.mp3")
            store = SessionStore(audio_path)
            base = {
                "schema_version": 2,
                "source": audio_path,
                "sample_rate": 16000,
                "duration": 0.5,
                "stages": {"transcribe": "pending", "diarize": "pending"},
                "transcript_words": [],
                "speakers": {},
                "bubbles": [],
            }
            with self.assertRaisesRegex(ValueError, "whisper missing"):
                store.save({**base, "whisper": {"partial_words": []}})

            valid = {
                **base,
                "stages": {"transcribe": "done", "diarize": "done"},
                "whisper": {
                    "engine": "whispercpp",
                    "model": "ggml-base.bin",
                    "language": "en",
                    "progress_seconds": 0.5,
                    "partial_words": [],
                },
                "transcript_words": [{"start": 0.0, "end": 0.5, "text": "hi"}],
                "speakers": {"SPEAKER_00": "A"},
                "bubbles": [
                    {
                        "speaker": "SPEAKER_00",
                        "start": 0.0,
                        "end": 0.5,
                        "text": "hi",
                        "words": [],
                        "edited": False,
                    }
                ],
            }
            self.assertTrue(store.save(valid))
            self.assertEqual(store.load(), valid)


if __name__ == "__main__":
    unittest.main()
