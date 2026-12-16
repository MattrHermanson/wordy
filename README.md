<a id="top"></a>

<div align="center">

<img src="src/wordy/app/assets/github-banner.png" width="100%" alt="Wordy — User-friendly transcription on any laptop">

<br>
<br>

<p>
  <img src="https://img.shields.io/badge/status-alpha-orange?style=flat-square" alt="Status: alpha">
  <img src="https://img.shields.io/badge/python-3.15-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.15">
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-lightgrey?style=flat-square" alt="Platforms: macOS, Windows, Linux">
  <img src="https://img.shields.io/badge/runs-100%25%20offline-2ea44f?style=flat-square" alt="Runs 100% offline">
</p>

<h3>Clean, editable transcripts without sending your audio to the cloud.</h3>

<p>
  Wordy runs fully offline on your own machine, splits conversations by speaker,<br>
  and keeps the editing tools close to the words so you can move from audio to draft quickly.
</p>

[Download Wordy v0.0.1-alpha (macOS)](https://github.com/MattrHermanson/wordy/releases/tag/v0.0.1-alpha)

<p>
  <a href="#why-wordy"><b>Why Wordy</b></a> ·
  <a href="#features"><b>Features</b></a> ·
  <a href="#install"><b>Install</b></a> ·
  <a href="#run-from-source"><b>Run from source</b></a> ·
  <a href="#build-a-desktop-app"><b>Build</b></a>
</p>

</div>

<!-- Add a screenshot or short GIF of the editor here, for example:
<p align="center">
  <img src="docs/demo.gif" width="85%" alt="Editing a transcript in Wordy">
</p>
-->

> [!NOTE]
> Wordy was not designed to be the best, error-free transcriber. It was made to be light and simple. Expect transcription mistakes, but fixing errors should be quick and easy.

## Why Wordy

- 🔒 **Private by design** — transcription and speaker diarization run locally. Your audio never leaves your computer.
- ✈️ **Works without a connection** — everything runs on your device, so you can keep working offline.
- 🗣️ **Built for interviews and conversations** — speaker labels, word-level timestamps, and readable transcript bubbles make long recordings easier to navigate.
- ✏️ **Editing without friction** — fix words and speaker names in place, jump around the audio, and export a plain-text transcript when you are done.

## Features

<table>
  <tr>
    <td width="50%" valign="top">
      <h3 align="center">🎙️ Offline Transcription</h3>
      <p align="center">Local speech-to-text powered by Whisper with word-level timestamps and PyAnnote speaker diarization.</p>
    </td>
    <td width="50%" valign="top">
      <h3 align="center">💬 Easy Editing</h3>
      <p align="center">Click into any transcript segment to fix text or rename speakers.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3 align="center">⏯️ Synced Playback</h3>
      <p align="center">Navigate audio effortlessly with a timeline scrubber tied to the transcript for easy transcription correction.</p>
    </td>
    <td width="50%" valign="top">
      <h3 align="center">💾 Auto-Save &amp; Export</h3>
      <p align="center">Autosave lets you resume anytime, with clean <code>.txt</code> export options when finished.</p>
    </td>
  </tr>
</table>

## Install

> [!IMPORTANT]
> macOS installation instructions are below. Windows and Linux instructions are coming soon. In the meantime, you can [run Wordy from source](#run-from-source).

<details>
<summary><b>🍎 macOS</b></summary>
<br>

Wordy for macOS is not signed or notarized by Apple, so macOS may block it the first time you open it.

### How-to

1. Download the .dmg [here](https://github.com/MattrHermanson/wordy/releases/tag/v0.0.1-alpha)
2. Drag Wordy to your apps folder
3. Try to open the app normally by double-clicking it.
4. When the security popup appears, click **Done** (or **OK** on older versions), not **Move to Trash**.
5. Open **System Settings** from the Apple menu in the top-left corner.
6. Click **Privacy & Security** in the left sidebar.
7. Scroll down to the **Security** section—you will see a message saying the app was blocked. The wording varies by macOS version: on Sequoia and later it says “Wordy” was blocked to protect your Mac, while older versions say it is not from an identified developer.
8. Click **Open Anyway**, enter your Mac password (or use Touch ID) when prompted, and confirm **Open** on the final prompt. If the app does not open right away, double-click it again and click **Open Anyway** in the dialog that appears.

> [!NOTE]
> The **Open Anyway** button is only available for about an hour after you try to open the app. If it is not there, double-click Wordy again and return to step 3.

</details>

<details>
<summary><b>🪟 Windows</b></summary>
<br>

_TODO: Add Windows installation instructions._

</details>

<details>
<summary><b>🐧 Linux</b></summary>
<br>

_TODO: Add Linux installation instructions._

</details>

## Run from source

**Requirements:** Python 3.15 and [uv](https://docs.astral.sh/uv/) for dependency management.

```bash
uv sync
uv run main
```

### Options

| Command | What it does |
| :--- | :--- |
| `uv run main --cpu` | Force CPU instead of CUDA/MPS |
| `uv run main --open path/to/audio.mp3` | Open a file on launch |
| `uv run main --reset-tips --tour` | Replay the first-run tips |

> [!TIP]
> GPU acceleration is used automatically when available (CUDA, then Apple MPS), with CPU as the fallback.

## Build a desktop app

Package Wordy as a standalone desktop bundle with PyInstaller:

```bash
uv sync --locked
uv run pyinstaller --clean --noconfirm Wordy.spec
```

| Platform | Output |
| :--- | :--- |
| macOS | `dist/Wordy.app` |
| Windows | `dist/Wordy/` |
| Linux | `dist/Wordy/` |

### macOS DMG installer

With `dist/Wordy.app` built, install [create-dmg](https://github.com/sindresorhus/create-dmg) (requires Node.js 20 or later) and create a disk image:

```bash
npm install --global create-dmg
create-dmg --overwrite --no-code-sign 'dist/Wordy.app' dist
```

The DMG is named after the app and its bundle version (for example, `dist/Wordy 0.1.0.dmg`). `--no-code-sign` skips signing the disk image; use it when you do not have an Apple Developer signing identity. The mounted image includes `Wordy.app` and an Applications shortcut, and its volume icon is composed from the app’s icon automatically. A DMG created this way is still unsigned and not notarized.

If npm blocks native install scripts, install with `npm install --global --allow-scripts=fs-xattr,macos-alias create-dmg`.

---
