<p align="center">
  <img src="src/wordy/app/assets/github-banner.png" width="100%" alt="Wordy — User-friendly transcription on any laptop">
</p>

Wordy turns recordings into clean, editable transcripts without sending your audio to the cloud. It runs fully offline on your own machine, splits conversations by speaker, and keeps the editing tools close to the words so you can move from audio to draft quickly.

## Why Wordy

- **Private by design** — transcription and speaker diarization run locally. Your audio never leaves your computer.
- **Works without a connection** — Whisper and PyAnnote models are bundled with the app, so there is nothing to download at runtime.
- **Built for interviews and conversations** — speaker labels, word-level timestamps, and readable transcript bubbles make long recordings easier to navigate.
- **Editing without friction** — fix words and speaker names in place, jump around the audio, and export a plain-text transcript when you are done.
- **Fits your screen and your preferences** — light and dark appearances, adjustable text sizes, and first-run tips for the main controls.

## Features

<table>
  <tr>
    <td width="50%">
      <h3>🎙️ Offline Transcription</h3>
      Local speech-to-text powered by Whisper with word-level timestamps and PyAnnote speaker diarization.
    </td>
    <td width="50%">
      <h3>💬 Editable Bubbles</h3>
      Click into any transcript segment to fix text, rename speakers, or adjust timestamps.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <h3>⏯️ Synced Playback</h3>
      Navigate audio effortlessly with a timeline scrubber tied to the transcript and selectable output devices.
    </td>
    <td width="50%">
      <h3>💾 Auto-Save & Export</h3>
      Automatic session persistence lets you resume anytime, with clean <code>.txt</code> export options when finished.
    </td>
  </tr>
  <tr>
    <td colspan="2">
      <h3>🎨 Warm, Low-Distraction Interface</h3>
      Built with accessible type sizes and a calm color palette to reduce eye strain during long editing sessions.
    </td>
  </tr>
</table>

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
