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

## First-Run Help Tips (Coach Marks)

The tour is data-driven. `src/wordy/help_tips.py` owns tip content (`TIPS`), anchor resolution (`ANCHORS`), trigger names (`TRIGGERS`), dismissed-tip persistence, and `TipManager`; `src/wordy/tip_popup.py:TipPopup` renders the floating card. `App.__init__` creates `self.tips`; all tip code runs on the Tk thread.

### Add or edit a tip

- Add or edit a `TipSpec` in `TIPS` (`src/wordy/help_tips.py`). No changes to `tip_popup.py` or `app.py` are needed for copy or placement tweaks.
- Fields: `id` (unique, stable identifier), `trigger`, `anchor`, `title`, `body`, `side` (`below` / `above` / `left` / `right`; placement is clamped to the window, not auto-flipped), `dx` / `dy` (pixel offsets from the preferred side's gap), and `order` (ascending within a trigger).
- Keep an existing `id` when editing copy or placement so it stays marked as seen; changing `id` makes it a new tip that will show again. Removing an entry leaves an ignored id in `help_tips.json`.
- Use a trigger from `TRIGGERS` and an anchor from `ANCHORS`. `_validate_tips()` runs at import and raises `ValueError` for duplicate ids or unknown trigger/anchor/side values.

```python
TipSpec(
    id="scrubber",
    trigger="transcript_ready",
    anchor="scrubber.controls",
    title="Playback controls",
    body="Use the play button or drag the timeline to move around the recording.",
    side="above",
    dy=8,
    order=1,
)
```

### Anchors

- `ANCHORS` maps each anchor key to a callable taking `App` and returning a Tk widget. It is resolved lazily at show time, so it can follow widgets that are rebuilt (for example chat bubbles).
- Existing anchors: `nofile.open` (`NoFileScreen.landing_button`), `chat.top` (`ChatView.first_tip_anchor()`, the first bubble's speaker label, falling back to the chat frame), `scrubber.controls` (`Scrubber.play_button`).
- For a new target, expose a public attribute or helper on the widget in `app.py` (do not add new dependencies on private `_widget` names) and add a lambda to `ANCHORS`.
- If the anchor returns `None`, no longer exists, or is not mapped, that tip is skipped without being marked seen and the next queued tip is tried.

### Triggers and lifecycle

- Existing triggers: `launch` fires from `App.__init__` after 300 ms; `transcript_ready` fires at the end of `App._finish()` after `busy` is cleared. To add a trigger, add its name to `TRIGGERS` and call `self.tips.notify("<trigger>")` from the Tk thread at the right moment.
- `notify()` is a no-op while `app.busy`, deduplicates tips already showing or queued, and waits 250 ms before showing so anchors can finish mapping.
- The “Got it” button marks the tip seen and shows the next queued tip. Choosing a file calls `tips.cancel(mark_current=True)`, marking the visible landing tip seen while dropping queued tips unmarked. Worker errors call `tips.cancel()`, and `on_quit` calls `tips.close()`; neither marks a visible tip seen, so it returns next launch.
- State lives at `platformdirs.user_config_dir("Wordy")/help_tips.json` (on macOS, `~/Library/Application Support/Wordy/help_tips.json`), shaped `{"version": 1, "seen": {"<tip id>": true}}`. It is written atomically on dismissal. Missing, corrupt, or malformed state is treated as “nothing seen”.

### Reset, replay, and tune

- `uv run main --reset-tips --tour` — delete saved state and force the whole tour to replay.
- `uv run main --tour` — ignore saved state for this run; each trigger replays its tips (including transcript tips each time another file finishes). Dismissing still marks tips seen.
- `uv run main --reset-tips --tour --open sample/call-audio.mp3` — skip the file dialog to iterate on `transcript_ready` tips. With `--open`, the `launch` tip may be skipped because the app is already busy by the time it fires.
- Manual reset: delete `help_tips.json`, or remove a single tip's id from `"seen"` to replay just that tip. There is no in-app reset UI.
- Visual tuning: `TipPopup.WIDTH`, `PADDING`, and `MARGIN` in `tip_popup.py` control the card; colors come from `theme.py`, and fonts come from `FONT_BODY` / `FONT_STATUS` (so text-size settings apply live). `SHOW_DELAY_MS` in `TipManager` controls the show delay.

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
