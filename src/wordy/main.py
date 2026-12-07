"""Transcribe an audio file

    uv run main [source] [--cpu]

Files must be...
"""
# 7:13.77 CPU
# FIX: GPU hangs

import argparse

import customtkinter
import torch

from wordy.transcribe import transcribe

customtkinter.set_appearance_mode("system")
customtkinter.set_default_color_theme("blue")


def main() -> None:
    args = build_parser().parse_args()

    device = pick_device(force_cpu=args.cpu)
    print(f"using {device}")

    output = transcribe(args.source, device)

    for clip in output:
        print(clip)


def pick_device(force_cpu: bool) -> torch.device:
    """GPU by default (CUDA, then Apple MPS), CPU if forced or nothing else is available."""

    if force_cpu:
        return torch.device("cpu")
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")

    print("no GPU found, falling back to cpu")
    return torch.device("cpu")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("source", help="The file to transcribe")
    parser.add_argument("--cpu", action="store_true", help="Run on the CPU instead of the GPU")

    return parser


if __name__ == "__main__":
    main()
