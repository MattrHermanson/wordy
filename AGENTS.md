# AGENTS.md

Local Tkinter/CustomTkinter transcription app for journalists: Whisper-base + PyAnnote run fully offline on bundled models in `models/`. Requires Python 3.15 (`.python-version`, `pyproject.toml`).

## Commands

- Install/sync deps: `uv sync`
- Run app: `uv run main` (`--cpu` forces CPU; script is named `main`, not `wordy`)
- Lint: `ruff check .` (line length 100 configured in `pyproject.toml`; ruff is a host tool, not a project dependency)
- There is no test suite or CI. Verify UI/pipeline changes by running the app on `sample/` audio.
- `.gitignore` ignores `sample/*` and `test/*`; force-add if you intend to commit new fixtures/tests.

## Architecture

- `src/wordy/main.py` → `app.py:App`. `App` owns the session and `PlaybackManager`; widgets live in `NoFileScreen` / `MainScreen` / `ChatView` / `Scrubber` / `StatusBar`, all in `app.py`.
- Tk main thread owns all widgets and session state. `app.py:_start_worker` decodes and transcribes on a daemon thread and communicates only via `queue.Queue` events (`stage`, `progress`, `done`, `error`); `_poll` applies them on the Tk thread. Never touch widgets or session state from the worker.
- Pipeline lives in `transcribe.py`: Whisper word timestamps (`transformers`, `local_files_only=True`) → pyannote diarization → label each word by max turn overlap → merge consecutive same-speaker words into bubbles. Heavy torch/transformers imports are deliberately delayed until needed; keep it that way so the UI starts quickly.
- `audio_io.py`: decode any librosa-supported audio to 16 kHz mono float32 NumPy. `playback.py`: in-memory `sounddevice` playback by slicing the array. `export.py`: `.txt` export. `utils.py`: bundled icon loading.
- `config.py` must import nothing from `wordy` (cycle guard). It resolves `models/` and `assets/` relative to the package and defines `pick_device()`.
- Default device is auto GPU (CUDA, then Apple MPS, then CPU); `--cpu` skips GPU. Models are loaded from `models/`, not downloaded at runtime.

## Implementation vs. design.md

`design.md` is the original design and is stale in several places—trust the code:

- Sessions are not sidecar `<file>.wordy.json` files. `session_store.py` stores one JSON per absolute audio path at `platformdirs.user_data_dir("Wordy")/sessions/<sha1>.json`, with atomic writes and debounced/flushed saves. `session.py:SessionManager` wraps `SessionStore`.
- Default speaker names are first-appearance letters (`A`, `B`, ...), not `Speaker00`; export prepends `Speaker ` and uses the bubble's `end` time in `MM:SS`.
- There are no `diarize.py`/`align.py` files; those steps are functions in `transcribe.py`.
- GPU is the default when available (design says CPU default).

## Gotchas

- `config.asset()` is the way to resolve bundled assets (`src/wordy/assets/`). Fonts are currently stubbed to system `Arial` in `app.py:init_fonts`; bundled font files remain under `assets/fonts/` for future custom font loading.
- Session JSON shape: `source`, `sample_rate`, `duration`, `speakers` (`pyannote_id -> display_name`), `bubbles` (`speaker`, `start`, `end`, `text`, `words`, `edited`).
- Edits are committed and dirty sessions flushed on file switch and quit; preserve that when changing UI flows.

## UI Style Guide

**Color Palette:**

- primary: #95271D
- secondary: #60241E
- accent: #E77B49
- background: #F8EADC
- surface: #F3D2AF
- text: #1A0A08
