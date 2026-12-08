"""Decode an audio file to a 16 kHz mono float32 NumPy array (no truncation)."""

import librosa
import numpy as np

from wordy.config import SAMPLE_RATE


def load_audio(path: str) -> np.ndarray:
    y, _ = librosa.load(path, sr=SAMPLE_RATE, mono=True)
    return y
