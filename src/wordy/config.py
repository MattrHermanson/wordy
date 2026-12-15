"""Shared constants. Imports nothing from the rest of wordy, so it can never be part of an import cycle."""

from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parents[2] / "models"
MODEL_DIR = MODELS_DIR / "whisper-base"
DIARIZATION_DIR = MODELS_DIR / "pyannote-speaker-diarization-community-1"
SAMPLE_RATE = 16000

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "app" / "assets"

ICON_SIZE = (16, 16)


def asset(name: str) -> Path:
    return ASSETS_DIR / name


def pick_device(force_cpu: bool):
    """GPU by default (CUDA, then Apple MPS), CPU if forced or nothing else is available."""
    import torch  # imported here so the UI starts without waiting for torch

    if force_cpu:
        return torch.device("cpu")
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    print("no GPU found, falling back to cpu")
    return torch.device("cpu")
