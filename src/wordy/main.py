"""Wordy: transcribe and edit an audio file.

uv run main [--cpu]
"""

import argparse
import os


def main() -> None:
    parser = argparse.ArgumentParser(description="Wordy transcriber")
    parser.add_argument("--cpu", action="store_true", help="force CPU (skip CUDA/MPS)")
    parser.add_argument(
        "--reset-tips", action="store_true", help="clear first-run coach-mark state"
    )
    parser.add_argument(
        "--tour", action="store_true", help="show the coach-mark tour even if already completed"
    )
    parser.add_argument(
        "--open", dest="open_path", metavar="PATH", help="open an audio file on launch"
    )
    args = parser.parse_args()

    from wordy.app import App

    app = App(force_cpu=args.cpu, reset_tips=args.reset_tips, force_tour=args.tour)
    if args.open_path:
        path = os.path.abspath(os.path.expanduser(args.open_path))
        app.after(0, lambda: app.open_path(path))
    app.mainloop()


if __name__ == "__main__":
    main()
