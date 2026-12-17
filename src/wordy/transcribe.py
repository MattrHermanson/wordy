"""Whisper (word timestamps) + pyannote (speaker turns) -> speaker bubbles. Bubble: {"speaker", "start", "end", "text", "words", "edited"}; speakers maps pyannote id -> display name."""

import gc
import math
import os
from bisect import bisect_left

import numpy as np

from wordy.config import DIARIZATION_DIR, SAMPLE_RATE, whisper_model_path

CHUNK_S = 30


def _extract_segment_words(pw, ctx, i_segment: int) -> tuple[list[dict], float, float]:
    """Turn one whisper.cpp segment's DTW token data into word dicts (seconds)."""
    seg_t0 = pw.whisper_full_get_segment_t0(ctx, i_segment) / 100.0
    seg_t1 = pw.whisper_full_get_segment_t1(ctx, i_segment) / 100.0
    n_tokens = pw.whisper_full_n_tokens(ctx, i_segment)
    eot = pw.whisper_token_eot(ctx)
    words: list[dict] = []
    current: dict | None = None
    prev_end = seg_t0
    for j in range(n_tokens):
        td = pw.whisper_full_get_token_data(ctx, i_segment, j)
        # Skip special/timestamp tokens (>= eot); DTW leaves their t_dtw at -1.
        if td.id >= eot or td.t_dtw < 0:
            continue
        text = pw.whisper_full_get_token_text(ctx, i_segment, j)
        if not text:
            continue
        end = max(prev_end, td.t_dtw / 100.0)
        start = min(prev_end, end)
        if current is None or text.startswith(" "):
            if current is not None:
                words.append(current)
            current = {"start": start, "end": end, "text": text.strip()}
        else:
            current["text"] += text
            current["end"] = end
        prev_end = end
    if current is not None:
        words.append(current)
    for word in words:
        word["text"] = word["text"].strip()
    return [w for w in words if w["text"]], seg_t0, seg_t1


def transcribe_words(
    sample,
    force_cpu: bool = False,
    progress_seconds: float = 0.0,
    partial_words: list[dict] | None = None,
    on_stage_status=None,
    on_progress=None,
    on_detail=None,
    on_checkpoint=None,
    num_beams: int = 5,
) -> tuple[list[dict], dict]:
    """Run whisper.cpp only, resuming at progress_seconds with partial_words already
    transcribed. Emits each harvested segment via on_checkpoint(new_words, progress_seconds,
    metadata) and returns (transcript_words, metadata)."""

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
    total = max(1, math.ceil(duration / CHUNK_S))
    meta = {"engine": "whispercpp", "model": "ggml-base.bin", "language": "en"}
    words = list(partial_words or [])
    offset = min(max(float(progress_seconds), 0.0), duration)
    start_index = min(len(sample), round(offset * SAMPLE_RATE))
    sample_array = np.asarray(sample, dtype=np.float32)
    tail = sample_array[start_index:]  # view: no copy for contiguous float32 input
    if not tail.flags.c_contiguous:
        tail = np.ascontiguousarray(tail)
    tail_duration = len(tail) / SAMPLE_RATE

    stage("transcribe", "active")
    report_progress(offset / duration if duration > 0 else 1.0)
    initial_chunks = min(total, math.ceil(offset / CHUNK_S)) if offset > 0 else 0
    report_detail(f"{initial_chunks}/{total} chunks")

    if len(tail) == 0:
        report_progress(1.0)
        report_detail(f"{total}/{total} chunks")
        stage("transcribe", "done")
        return words, meta

    # Lazy imports: the native binding and whisper.cpp stay out of module import time.
    import _pywhispercpp as pw
    from pywhispercpp.model import Model

    use_gpu = not force_cpu
    beam_size = int(num_beams)

    model = Model(
        model=str(whisper_model_path()),
        params_sampling_strategy=1 if beam_size > 1 else 0,  # beam search / greedy
        context_params={
            "use_gpu": use_gpu,
            # DTW is incompatible with flash attention; whisper.cpp silently disables
            # DTW if flash_attn is left at its default (True).
            "flash_attn": False,
            "dtw_token_timestamps": True,
            "dtw_aheads_preset": pw.WHISPER_AHEADS_BASE,
        },
        n_threads=min(8, os.cpu_count() or 4),
        language="en",
        beam_search={"beam_size": beam_size, "patience": -1.0},
        token_timestamps=False,  # DTW supplies t_dtw; heuristic t0/t1 are not needed
        print_progress=True,  # REQUIRED: callback only fires when True
        print_realtime=False,
    )

    harvested = 0
    last_progress = -1

    def harvest() -> None:
        nonlocal harvested
        ctx = model._ctx
        if ctx is None:
            return
        n_segments = pw.whisper_full_n_segments(ctx)
        while harvested < n_segments:
            seg_words, seg_t0, seg_t1 = _extract_segment_words(pw, ctx, harvested)
            harvested += 1
            if offset:
                for word in seg_words:
                    word["start"] += offset
                    word["end"] += offset
                seg_t0 += offset
                seg_t1 += offset
            words.extend(seg_words)
            progress_s = min(duration, max(seg_t1, seg_words[-1]["end"] if seg_words else seg_t1))
            if on_checkpoint is not None:
                on_checkpoint(list(seg_words), progress_s, meta)

    def on_cpp_progress(progress: int) -> None:
        nonlocal last_progress
        harvest()  # segments from the completed window have their DTW data ready
        if progress != last_progress:
            last_progress = progress
            fraction = min(max(progress / 100.0, 0.0), 1.0)
            processed = offset + tail_duration * fraction
            report_progress(processed / duration if duration > 0 else 1.0)
            chunks_done = min(total, math.ceil(processed / CHUNK_S)) if processed > 0 else 0
            report_detail(f"{chunks_done}/{total} chunks")

    try:
        pw.assign_progress_callback(model._params, on_cpp_progress)
        # Do NOT pass new_segment_callback with DTW enabled: the bundled whisper.cpp 1.8.5
        # fires it with a bogus n_new in DTW mode.
        model.transcribe(tail, new_segment_callback=None)
        harvest()  # flush any tail segments
        report_progress(1.0)
        report_detail(f"{total}/{total} chunks")
    finally:
        # Release the binding's context deterministically (its __del__ would otherwise
        # double-free because it leaves _ctx set).
        pw.assign_progress_callback(model._params, None)
        ctx = model._ctx
        model._ctx = None
        if ctx is not None:
            pw.whisper_free(ctx)
        gc.collect()
        # No torch device exists in the transcription stage; nothing to clear there.
        _free_memory()

    stage("transcribe", "done")
    return words, meta


def _free_memory(device=None) -> None:
    gc.collect()
    device_type = getattr(device, "type", device)
    if device_type == "cuda":
        import torch

        torch.cuda.empty_cache()
    elif device_type == "mps":
        import torch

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
    import torch
    from pyannote.audio import Pipeline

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
