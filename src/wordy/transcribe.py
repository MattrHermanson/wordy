"""Whisper (word timestamps) + pyannote (speaker turns) -> speaker bubbles.

Bubble schema (shared with session.py, export.py, playback.py, app.py):
    {"speaker": str, "start": float, "end": float, "text": str, "words": [word], "edited": bool}
    word = {"start": float, "end": float, "text": str}
Speakers: {pyannote_id: display_name}
"""

import gc

import numpy as np
import torch
from pyannote.audio import Pipeline
from transformers import WhisperForConditionalGeneration, WhisperProcessor, pipeline
from transformers.utils import logging as hf_logging

from wordy.config import DIARIZATION_DIR, MODEL_DIR, SAMPLE_RATE

hf_logging.set_verbosity_error()
# hf_logging.disable_progress_bar()

CHUNK_S = 30
STRIDE_S = 5


def transcribe(sample, device, on_stage_status=None, on_progress=None) -> dict:
    """on_progress(stage, fraction): stage in {"transcribe", "diarize"}, fraction in 0..1."""

    def stage(name, status):
        if on_stage_status:
            on_stage_status(name, status)

    def progress(name):
        if on_progress is None:
            return None
        return lambda f: on_progress(name, min(max(f, 0.0), 1.0))

    duration = len(sample) / SAMPLE_RATE

    stage("transcribe", "active")
    chunks = raw_transcribe(sample, device, progress("transcribe"))["chunks"]
    _free_memory(device)
    stage("transcribe", "done")

    stage("diarize", "active")
    turns = diarize(sample, device, progress("diarize"))
    stage("diarize", "done")

    words = label_words(chunks, turns, duration)
    bubbles = group_by_speaker(words)
    return {"bubbles": bubbles, "speakers": default_speaker_names(bubbles), "duration": duration}


def _count_chunks(n_samples: int, chunk: int, stride: int) -> int:
    """Mirror the pipeline's chunk_iter so we know the total up front."""
    step = chunk - 2 * stride
    count = 0
    for start in range(0, n_samples, step):
        if min(chunk, n_samples - start) > stride:
            count += 1
        if start + chunk >= n_samples:
            break
    return max(count, 1)


def _report_chunk_progress(asr, n_samples: int, on_progress) -> None:
    total = _count_chunks(n_samples, CHUNK_S * SAMPLE_RATE, STRIDE_S * SAMPLE_RATE)
    done = 0
    original_forward = asr.forward

    def forward(model_inputs, **kwargs):
        nonlocal done
        out = original_forward(model_inputs, **kwargs)
        done += model_inputs["input_features"].shape[0]  # batch size
        on_progress(done / total)
        return out

    asr.forward = forward  # instance attribute, so only this pipeline is affected


def raw_transcribe(sample, device, on_progress=None) -> dict:
    processor = WhisperProcessor.from_pretrained(MODEL_DIR, local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(MODEL_DIR, local_files_only=True)
    model.eval()

    asr = pipeline(
        "automatic-speech-recognition",
        model=model,
        tokenizer=processor.tokenizer,
        feature_extractor=processor.feature_extractor,
        chunk_length_s=CHUNK_S,
        stride_length_s=STRIDE_S,
        batch_size=8,
        device=device,
    )
    if on_progress:
        on_progress(0.0)
        _report_chunk_progress(asr, len(sample), on_progress)

    return asr(
        {"raw": sample, "sampling_rate": SAMPLE_RATE},
        generate_kwargs={"language": "en", "task": "transcribe"},
        return_timestamps="word",
    )


def _free_memory(device: torch.device) -> None:
    gc.collect()
    if device.type == "cuda":
        torch.cuda.empty_cache()
    elif device.type == "mps":
        torch.mps.empty_cache()


def diarize(sample, device, on_progress=None):
    diarizer = Pipeline.from_pretrained(str(DIARIZATION_DIR))
    diarizer.to(device)
    waveform = torch.from_numpy(sample).unsqueeze(0)

    # Rough share of the total time each step takes; tune to taste.
    weights = {"segmentation": (0.0, 0.4), "embeddings": (0.4, 0.95)}

    def hook(step_name, step_artifact, file=None, total=None, completed=None):
        if on_progress is None or step_name not in weights:
            return
        lo, hi = weights[step_name]
        frac = 1.0 if not total else completed / total
        on_progress(lo + (hi - lo) * frac)

    output = diarizer({"waveform": waveform, "sample_rate": SAMPLE_RATE}, hook=hook)
    annotation = output.exclusive_speaker_diarization
    return [(t.start, t.end, spk) for t, _, spk in annotation.itertracks(yield_label=True)]


def label_words(chunks, turns, duration: float) -> list[dict]:
    """Give every Whisper word the speaker whose turns overlap it the most."""
    words = []
    for chunk in chunks:
        start, end = chunk["timestamp"]
        start = start if start is not None else 0.0
        end = end if end is not None else duration  # last word can lack an end time
        text = chunk["text"].strip()
        if not text:
            continue

        overlap: dict[str, float] = {}
        for t_start, t_end, spk in turns:
            o = min(end, t_end) - max(start, t_start)
            if o > 0:
                overlap[spk] = overlap.get(spk, 0.0) + o
        speaker = max(overlap, key=overlap.get) if overlap else "UNKNOWN"
        words.append({"speaker": speaker, "start": start, "end": end, "text": text})
    return words


def group_by_speaker(words: list[dict]) -> list[dict]:
    """Merge consecutive same-speaker words into bubbles, keeping the word timings."""
    bubbles: list[dict] = []
    for w in words:
        word = {"start": w["start"], "end": w["end"], "text": w["text"]}
        if bubbles and bubbles[-1]["speaker"] == w["speaker"]:
            b = bubbles[-1]
            b["end"] = w["end"]
            b["text"] += " " + w["text"]
            b["words"].append(word)
        else:
            bubbles.append(
                {
                    "speaker": w["speaker"],
                    "start": w["start"],
                    "end": w["end"],
                    "text": w["text"],
                    "words": [word],
                    "edited": False,
                }
            )
    return bubbles


def default_speaker_names(bubbles: list[dict]) -> dict[str, str]:
    """SPEAKER_01 -> "A", SPEAKER_00 -> "B"... by order of first appearance."""
    names: dict[str, str] = {}
    for b in bubbles:
        if b["speaker"] not in names:
            names[b["speaker"]] = chr(ord("A") + len(names)) if len(names) < 26 else str(len(names))
    return names
