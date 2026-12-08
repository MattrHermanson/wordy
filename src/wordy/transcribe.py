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
hf_logging.disable_progress_bar()


def transcribe(sample: np.ndarray, device: torch.device, on_stage_status=None) -> dict:
    """Return {"bubbles", "speakers", "duration"}.

    on_stage_status(stage, status): stage in {"transcribe", "diarize"}, status in {"active", "done"}.
    """

    def stage(name: str, status: str) -> None:
        if on_stage_status:
            on_stage_status(name, status)

    duration = len(sample) / SAMPLE_RATE

    stage("transcribe", "active")
    chunks = raw_transcribe(sample, device)["chunks"]
    _free_memory(device)
    stage("transcribe", "done")

    stage("diarize", "active")
    turns = diarize(sample, device)
    stage("diarize", "done")

    words = label_words(chunks, turns, duration)
    bubbles = group_by_speaker(words)
    return {"bubbles": bubbles, "speakers": default_speaker_names(bubbles), "duration": duration}


def raw_transcribe(sample: np.ndarray, device: torch.device) -> dict:
    """Whisper with word-level timestamps. Returns the pipeline result ({"chunks": [...]})."""
    processor = WhisperProcessor.from_pretrained(MODEL_DIR, local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(MODEL_DIR, local_files_only=True)
    model.eval()

    asr = pipeline(
        "automatic-speech-recognition",
        model=model,
        tokenizer=processor.tokenizer,
        feature_extractor=processor.feature_extractor,
        chunk_length_s=30,
        stride_length_s=5,
        batch_size=8,
        device=device,
    )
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


def diarize(sample: np.ndarray, device: torch.device) -> list[tuple[float, float, str]]:
    """Return speaker turns as (start, end, speaker)."""
    diarizer = Pipeline.from_pretrained(str(DIARIZATION_DIR))
    diarizer.to(device)
    waveform = torch.from_numpy(sample).unsqueeze(0)  # (channels, time)
    output = diarizer({"waveform": waveform, "sample_rate": SAMPLE_RATE})
    annotation = output.exclusive_speaker_diarization  # one speaker at a time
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
