from pathlib import Path

import librosa
import numpy as np

from wordy.config import SAMPLE_RATE

VIDEO_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".m4v",
        ".mov",
        ".mkv",
        ".webm",
        ".avi",
        ".wmv",
        ".flv",
        ".mpg",
        ".mpeg",
        ".ts",
        ".m2ts",
        ".3gp",
    }
)


def load_audio(path: str) -> np.ndarray:
    """Decode an audio or video file to 16 kHz mono float32 samples."""
    if Path(path).suffix.lower() in VIDEO_EXTENSIONS:
        return _load_video_audio(path)
    y, _ = librosa.load(path, sr=SAMPLE_RATE, mono=True)
    return y


def _load_video_audio(path: str) -> np.ndarray:
    """Decode the audio track of a video container with torchcodec."""
    # Lazy import: torchcodec pulls in torch, which must stay out of UI startup.
    from torchcodec.decoders import AudioDecoder

    name = Path(path).name
    try:
        decoder = AudioDecoder(path, sample_rate=SAMPLE_RATE)
        samples = decoder.get_all_samples()
    except Exception as exc:
        raise ValueError(f"No audio track found in {name}") from exc
    if samples.data.numel() == 0:
        raise ValueError(f"No audio track found in {name}")
    mono = samples.data.float().mean(dim=0).numpy()
    return np.asarray(mono, dtype=np.float32)
