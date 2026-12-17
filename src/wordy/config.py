"""Shared constants. Imports nothing from the rest of wordy, so it can never be part of an import cycle."""

import sys
from pathlib import Path

_FROZEN = getattr(sys, "frozen", False)
if _FROZEN:
    _RUNTIME_ROOT = Path(sys._MEIPASS)  # type: ignore[attr-defined]
else:
    _RUNTIME_ROOT = Path(__file__).resolve().parents[2]

MODELS_DIR = _RUNTIME_ROOT / "models"
MODEL_DIR = MODELS_DIR / "whisper-base"
DIARIZATION_DIR = MODELS_DIR / "pyannote-speaker-diarization-community-1"
SAMPLE_RATE = 16000

if _FROZEN:
    ASSETS_DIR = _RUNTIME_ROOT / "wordy" / "app" / "assets"
else:
    ASSETS_DIR = Path(__file__).resolve().parent / "app" / "assets"


def asset(name: str) -> Path:
    return ASSETS_DIR / name


def whisper_model_path() -> Path:
    return MODELS_DIR / "whisper-base" / "ggml-base.bin"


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
