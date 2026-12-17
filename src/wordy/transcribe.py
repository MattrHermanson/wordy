"""Whisper (word timestamps) + pyannote (speaker turns) -> speaker bubbles. Bubble: {"speaker", "start", "end", "text", "words", "edited"}; speakers maps pyannote id -> display name."""

import gc
from bisect import bisect_left

import torch
from pyannote.audio import Pipeline
from transformers import WhisperForConditionalGeneration, WhisperProcessor, pipeline
from transformers.pipelines.base import pad_collate_fn
from transformers.utils import logging as hf_logging

from wordy.config import DIARIZATION_DIR, MODEL_DIR, SAMPLE_RATE

hf_logging.set_verbosity_error()
hf_logging.disable_progress_bar()

CHUNK_S = 30
STRIDE_S = 5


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


def _to_list(value) -> list:
    if hasattr(value, "detach"):
        value = value.detach().cpu()
    if hasattr(value, "tolist"):
        return value.tolist()
    return list(value)


def _forward_batch(asr, items, forward_params, collate, sample_rate):
    batch_inputs = collate(items)
    batch_out = asr.forward(batch_inputs, **forward_params)
    tokens_batch = batch_out["tokens"]
    timestamps_batch = batch_out["token_timestamps"]
    stride_batch = batch_out.get("stride")

    windows = []
    for index in range(len(items)):
        tokens = _to_list(tokens_batch[index])
        timestamps = _to_list(timestamps_batch[index])
        # Whisper pads `tokens` to the longest item in the batch, while the pipeline builds
        # `token_timestamps` from each window's unpadded segments. Trim the padded tail so the
        # two lists describe the same tokens.
        if len(tokens) > len(timestamps):
            tokens = tokens[: len(timestamps)]
        elif len(tokens) < len(timestamps):
            raise ValueError("Whisper window tokens shorter than token_timestamps")
        stride = None
        if stride_batch is not None:
            stride = [float(value) / sample_rate for value in _to_list(stride_batch[index])]
        windows.append(
            {
                "tokens": tokens,
                "token_timestamps": timestamps,
                "stride": stride,
            }
        )
    return windows


def _decode_windows(asr, windows):
    outputs = []
    for window in windows:
        output = {
            "tokens": torch.tensor([window["tokens"]], dtype=torch.long),
            "token_timestamps": torch.tensor([window["token_timestamps"]], dtype=torch.float32),
        }
        stride = window.get("stride")
        if stride is not None:
            output["stride"] = tuple(float(value) for value in stride)
        outputs.append(output)
    if not outputs:
        return []
    time_precision = asr.feature_extractor.chunk_length / asr.model.config.max_source_positions
    _text, optional = asr.tokenizer._decode_asr(
        outputs,
        return_timestamps="word",
        return_language=None,
        time_precision=time_precision,
    )
    return optional.get("chunks", [])


def _normalize_words(chunks, duration: float) -> list[dict]:
    words = []
    for chunk in chunks:
        start, end = chunk["timestamp"]
        start = 0.0 if start is None else float(start)
        end = duration if end is None else float(end)
        text = chunk["text"].strip()
        if not text:
            continue
        words.append({"start": start, "end": end, "text": text})
    return words


def transcribe_words(
    sample,
    device,
    saved_windows: list[dict] | None = None,
    on_stage_status=None,
    on_progress=None,
    on_detail=None,
    on_checkpoint=None,
    batch_size: int = 4,
    num_beams: int = 5,
) -> tuple[list[dict], dict]:
    """Run Whisper only, resuming after saved_windows. Emits each completed batch via
    on_checkpoint(windows, metadata) and returns (transcript_words, metadata)."""

    def stage(name, status):
        if on_stage_status:
            on_stage_status(name, status)

    def report_progress(fraction):
        if on_progress:
            on_progress("transcribe", min(max(fraction, 0.0), 1.0))

    def report_detail(text):
        if on_detail:
            on_detail("transcribe", text)

    duration = len(sample) / SAMPLE_RATE
    total = _count_chunks(len(sample), CHUNK_S * SAMPLE_RATE, STRIDE_S * SAMPLE_RATE)
    saved = list(saved_windows or [])
    if len(saved) > total:
        raise ValueError("Saved transcription checkpoint does not match this audio")
    resume_index = len(saved)

    stage("transcribe", "active")
    report_progress(resume_index / total if total else 0.0)
    report_detail(f"{resume_index}/{total} chunks")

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
        batch_size=batch_size,
        device=device,
    )
    meta = {
        "chunk_length_s": CHUNK_S,
        "stride_length_s": STRIDE_S,
        "time_precision": float(
            asr.feature_extractor.chunk_length / asr.model.config.max_source_positions
        ),
    }

    all_windows = saved
    new_count = 0
    if resume_index < total:
        preprocess_params, forward_params, _ = asr._sanitize_parameters(
            generate_kwargs={"language": "en", "task": "transcribe", "num_beams": num_beams},
            return_timestamps="word",
        )
        preprocess_params = {**asr._preprocess_params, **preprocess_params}
        forward_params = {**asr._forward_params, **forward_params}
        collate = pad_collate_fn(asr.tokenizer, asr.feature_extractor)
        batch = []
        windows_iter = asr.preprocess(
            {"raw": sample, "sampling_rate": SAMPLE_RATE}, **preprocess_params
        )
        for index, item in enumerate(windows_iter):
            if index < resume_index:
                continue
            batch.append(item)
            if len(batch) >= batch_size or item["is_last"]:
                new_windows = _forward_batch(asr, batch, forward_params, collate, SAMPLE_RATE)
                all_windows.extend(new_windows)
                new_count += len(new_windows)
                if on_checkpoint and new_windows:
                    on_checkpoint(new_windows, meta)
                report_detail(f"{min(resume_index + new_count, total)}/{total} chunks")
                report_progress((resume_index + new_count) / total)
                batch = []
        if batch:
            new_windows = _forward_batch(asr, batch, forward_params, collate, SAMPLE_RATE)
            all_windows.extend(new_windows)
            new_count += len(new_windows)
            if on_checkpoint and new_windows:
                on_checkpoint(new_windows, meta)
            report_detail(f"{min(resume_index + new_count, total)}/{total} chunks")
            report_progress((resume_index + new_count) / total)

    # Decoding all windows into words can take a while with no fraction movement.
    report_detail("building transcript")
    chunks = _decode_windows(asr, all_windows)
    words = _normalize_words(chunks, duration)
    report_progress(1.0)
    del asr, model, processor
    _free_memory(device)
    stage("transcribe", "done")
    return words, meta


def _free_memory(device: torch.device) -> None:
    gc.collect()
    if device.type == "cuda":
        torch.cuda.empty_cache()
    elif device.type == "mps":
        torch.mps.empty_cache()


def diarize_words(
    sample,
    device,
    transcript_words: list[dict],
    duration: float,
    on_stage_status=None,
    on_progress=None,
    on_detail=None,
) -> dict:
    """Run pyannote speaker diarization on an existing transcript."""

    def stage(name, status):
        if on_stage_status:
            on_stage_status(name, status)

    def progress(fraction):
        if on_progress:
            on_progress("diarize", min(max(fraction, 0.0), 1.0))

    def report_detail(text):
        if on_detail:
            on_detail("diarize", text)

    stage("diarize", "active")
    report_detail("detecting speech")
    turns = diarize(sample, device, progress, on_detail=report_detail)
    words = label_words(transcript_words, turns, duration)
    bubbles = group_by_speaker(words)
    _free_memory(device)
    stage("diarize", "done")
    return {"bubbles": bubbles, "speakers": default_speaker_names(bubbles), "duration": duration}


def diarize(sample, device, on_progress=None, on_detail=None):
    diarizer = Pipeline.from_pretrained(str(DIARIZATION_DIR))
    diarizer.to(device)
    waveform = torch.from_numpy(sample).unsqueeze(0)

    # Rough share of the overall diarization time; tune to taste.
    weights = {"segmentation": (0.0, 0.4), "embeddings": (0.4, 0.95)}

    def report_detail(text):
        # on_detail here is already stage-scoped by diarize_words; it takes just the text.
        if on_detail:
            on_detail(text)

    def hook(step_name, step_artifact, file=None, total=None, completed=None):
        if on_progress is not None and step_name in weights:
            lo, hi = weights[step_name]
            frac = 1.0 if not total else completed / total
            on_progress(lo + (hi - lo) * frac)
        if on_detail is None:
            return
        if step_name == "segmentation":
            report_detail("detecting speech")
        elif step_name == "embeddings":
            frac = 1.0 if not total else completed / total
            if frac >= 1.0:
                # The remaining diarization time is clustering, which reports nothing.
                report_detail("grouping turns")
            elif total:
                report_detail(f"matching voices {completed}/{total}")
            else:
                report_detail("matching voices")

    output = diarizer({"waveform": waveform, "sample_rate": SAMPLE_RATE}, hook=hook)
    annotation = output.exclusive_speaker_diarization
    return [(t.start, t.end, spk) for t, _, spk in annotation.itertracks(yield_label=True)]


def label_words(words: list[dict], turns, duration: float) -> list[dict]:
    """Give every Whisper word the speaker whose turns overlap it the most. Turns come sorted
    from pyannote and are mutually exclusive, so each word can overlap only the turns ending
    after it starts, immediately around it — scan those with a bisect, not every turn."""
    turn_starts = [t[0] for t in turns]
    labeled = []
    for chunk in words:
        start = chunk.get("start")
        end = chunk.get("end")
        start = 0.0 if start is None else float(start)
        end = duration if end is None else float(end)
        text = chunk.get("text", "").strip()
        if not text:
            continue

        # Turns are sorted by start and (being exclusive) by end too, so walking back from
        # the last turn that starts before the word ends visits exactly the overlapping
        # turns; the first turn that ends at or before the word starts ends the walk.
        overlap: dict[str, float] = {}
        k = bisect_left(turn_starts, end) - 1
        while k >= 0 and turns[k][1] > start:
            t_start, t_end, spk = turns[k]
            o = min(end, t_end) - max(start, t_start)
            if o > 0:
                overlap[spk] = overlap.get(spk, 0.0) + o
            k -= 1
        speaker = max(overlap, key=overlap.get) if overlap else "UNKNOWN"
        labeled.append({"speaker": speaker, "start": start, "end": end, "text": text})
    return labeled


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
    """Name speakers "A", "B", ... in order of first appearance."""
    names: dict[str, str] = {}
    for b in bubbles:
        if b["speaker"] not in names:
            names[b["speaker"]] = chr(ord("A") + len(names)) if len(names) < 26 else str(len(names))
    return names
