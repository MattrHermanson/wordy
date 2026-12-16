<p align="center">
  <img src="assets/icon.png" width="128" alt="Wordy app icon">
</p>

<p align="center">
  <img src="src/wordy/app/assets/wordmark-record-period.png" width="360" alt="Wordy">
</p>

<p align="center">
  <strong>A free transcription app that runs on any laptop.</strong><br>
  A reliable tool so you can get back to writing.
</p>

Wordy turns recordings into clean, editable transcripts without sending your audio to the cloud. It runs fully offline on your own machine, splits conversations by speaker, and keeps the editing tools close to the words so you can move from audio to draft quickly.

## Why Wordy

- **Private by design** — transcription and speaker diarization run locally. Your audio never leaves your computer.
- **Works without a connection** — Whisper and PyAnnote models are bundled with the app, so there is nothing to download at runtime.
- **Built for interviews and conversations** — speaker labels, word-level timestamps, and readable transcript bubbles make long recordings easier to navigate.
- **Editing without friction** — fix words and speaker names in place, jump around the audio, and export a plain-text transcript when you are done.
- **Fits your screen and your preferences** — light and dark appearances, adjustable text sizes, and first-run tips for the main controls.

## Features

- Offline speech-to-text with Whisper word timestamps
- Speaker diarization with PyAnnote
- Editable transcript bubbles with speaker names and timestamps
- Playback controls and a scrubber tied to the transcript
- Automatic session saving so work can be resumed later
- `.txt` export with optional speaker labels and timestamps
- Local audio playback with configurable output device
- Accessible type sizes and a warm, low-distraction interface

## Install

Installation instructions for macOS, Windows, and Linux are coming soon. This section will be filled in before the alpha is distributed.

### macOS

_TODO: Add macOS installation instructions._

### Windows

_TODO: Add Windows installation instructions._

### Linux

_TODO: Add Linux installation instructions._

## Run from source

Wordy requires Python 3.15 and uses [uv](https://docs.astral.sh/uv/) for dependency management.

```bash
uv sync
uv run main
```

Useful options:

```bash
uv run main --cpu                    # force CPU instead of CUDA/MPS
uv run main --open path/to/audio.mp3 # open a file on launch
uv run main --reset-tips --tour      # replay the first-run tips
```

GPU acceleration is used automatically when available (CUDA, then Apple MPS), with CPU as the fallback.

## Build a desktop app

The app can be packaged as a standalone desktop bundle with PyInstaller:

```bash
uv sync --locked
uv run pyinstaller --clean --noconfirm Wordy.spec
```

Builds are created in `dist/`: `Wordy.app` on macOS, and `dist/Wordy/` on Windows and Linux. CI workflows in `.github/workflows/build.yml` produce platform artifacts on version tags and manual dispatch.

## Under the hood

- **UI:** Tkinter and CustomTkinter
- **Transcription:** Whisper via `transformers`
- **Diarization:** `pyannote.audio`
- **Audio:** `librosa`, `soundfile`, and `sounddevice`
- **Packaging:** PyInstaller, with bundled models and fonts

Bundled typefaces are DM Sans, DM Serif Display, and Newsreader. See [STYLE.md](STYLE.md) for the visual system behind Wordy.
