from pathlib import Path

import librosa
import torch
from pyannote.audio import Pipeline
from transformers import WhisperForConditionalGeneration, WhisperProcessor, pipeline
from transformers.utils import logging as hf_logging

hf_logging.set_verbosity_error()  # turn off warnings
hf_logging.disable_progress_bar()

MODELS_DIR = Path(__file__).resolve().parents[2] / "models"
MODEL_DIR = MODELS_DIR / "whisper-base"
DIARIZATION_DIR = MODELS_DIR / "pyannote-speaker-diarization-community-1"
SAMPLE_RATE = 16000


def transcribe(source_path: str, device: torch.device) -> list[str]:
    sample = load_audio(source_path)
    transcript = raw_transcribe(sample, device)
    turns = diarize(sample, device)

    output: list[str] = []
    words = label_words(transcript["chunks"], turns, duration=len(sample) / SAMPLE_RATE)
    for speaker, start, end, text in group_by_speaker(words):
        output.append(f"[{start:6.2f} - {end:6.2f}] {speaker}: {text}")

    return output


def load_audio(path: str):

    y, _ = librosa.load(path, sr=SAMPLE_RATE, mono=True, duration=60.0)

    return y


def raw_transcribe(sample, device: torch.device):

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

    result = asr(
        {"raw": sample, "sampling_rate": SAMPLE_RATE},
        generate_kwargs={"language": "en", "task": "transcribe"},
        return_timestamps="word",
    )

    return result


def diarize(sample, device: torch.device) -> list[tuple[float, float, str]]:
    """Return speaker turns as (start, end, speaker) tuples."""

    diarizer = Pipeline.from_pretrained(str(DIARIZATION_DIR))
    diarizer.to(device)

    # pyannote takes in-memory audio as a (channels, time) tensor
    waveform = torch.from_numpy(sample).unsqueeze(0)
    output = diarizer({"waveform": waveform, "sample_rate": SAMPLE_RATE})

    # "exclusive" = one speaker at a time, which makes matching words easier
    annotation = output.exclusive_speaker_diarization

    return [
        (turn.start, turn.end, speaker)
        for turn, _, speaker in annotation.itertracks(yield_label=True)
    ]


def label_words(chunks, turns, duration: float):
    """Give every Whisper word the speaker whose turn overlaps it the most."""

    words = []
    for chunk in chunks:
        start, end = chunk["timestamp"]
        start = start if start is not None else 0.0
        end = end if end is not None else duration  # last word can lack an end time

        overlap_by_speaker: dict[str, float] = {}
        for turn_start, turn_end, speaker in turns:
            overlap = min(end, turn_end) - max(start, turn_start)
            if overlap > 0:
                overlap_by_speaker[speaker] = overlap_by_speaker.get(speaker, 0.0) + overlap

        speaker = (
            max(overlap_by_speaker, key=overlap_by_speaker.get) if overlap_by_speaker else "UNKNOWN"
        )
        words.append((speaker, start, end, chunk["text"].strip()))

    return words


def group_by_speaker(words):
    """Merge consecutive words from the same speaker into one line."""

    lines = []
    for speaker, start, end, text in words:
        if lines and lines[-1][0] == speaker:
            prev_speaker, prev_start, _, prev_text = lines[-1]
            lines[-1] = (prev_speaker, prev_start, end, f"{prev_text} {text}")
        else:
            lines.append((speaker, start, end, text))

    return lines
