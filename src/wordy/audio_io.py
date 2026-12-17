from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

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
    if Path(path).suffix.lower() not in VIDEO_EXTENSIONS:
        try:
            return _load_audio_file(path)
        except sf.LibsndfileError:
            # Unsupported container/codec: fall through to the torchcodec decoder.
            pass
    return _load_video_audio(path)


def _load_audio_file(path: str) -> np.ndarray:
    """Decode an audio file with libsndfile and resample it to 16 kHz mono."""
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    mono = data.mean(axis=1, dtype=np.float32)
    if sr != SAMPLE_RATE:
        mono = soxr.resample(mono, sr, SAMPLE_RATE, quality="VHQ")
    return np.ascontiguousarray(mono, dtype=np.float32)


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
