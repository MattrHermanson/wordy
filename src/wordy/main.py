"""Wordy: transcribe and edit an audio file.

uv run main [--cpu]
"""

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(description="Wordy transcriber")
    parser.add_argument("--cpu", action="store_true", help="force CPU (skip CUDA/MPS)")
    args = parser.parse_args()

    from wordy.app import App

    App(force_cpu=args.cpu).mainloop()


if __name__ == "__main__":
    main()
