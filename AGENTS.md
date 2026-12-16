# AGENTS.md

Local Tkinter/CustomTkinter transcription app for journalists: Whisper-base + PyAnnote run fully offline on bundled models in `models/`. Requires Python 3.15 (`.python-version`, `pyproject.toml`).

## Commands

- Install/sync deps: `uv sync`
- Run app: `uv run main` (`--cpu` forces CPU; script is named `main`, not `wordy`)
- Lint: `ruff check .` (line length 100 configured in `pyproject.toml`; ruff is a host tool, not a project dependency)
- There is no test suite. CI (`.github/workflows/build.yml`) builds packaged artifacts on version tags and manual dispatch, but does not run tests. Verify UI/pipeline changes by running the app on `sample/` audio, and verify packaging changes against the built app.
- `.gitignore` ignores `sample/*` and `test/*`; force-add if you intend to commit new fixtures/tests.

## Architecture

- `src/wordy/main.py` → `wordy.app:App` (`src/wordy/app/app.py`). UI modules live under `src/wordy/app/`: `app.py` widgets, `theme.py`, `tooltip.py`, `tip_popup.py`, `settings_window.py`, `help_tips.py`, and `assets/`. Shared `utils.py` holds icon loading, duration formatting, and atomic JSON writes.
- `App` owns the session and `PlaybackManager`; widgets live in `NoFileScreen` / `MainScreen` / `ChatView` / `Scrubber` / `StatusBar`, all in `app.py`.
- Tk main thread owns all widgets and session state. `app.py:_start_worker` decodes and transcribes on a daemon thread and communicates only via `queue.Queue` events (`stage`, `progress`, `done`, `error`); `_poll` applies them on the Tk thread. Never touch widgets or session state from the worker.
- Pipeline lives in `transcribe.py`: Whisper word timestamps (`transformers`, `local_files_only=True`) → pyannote diarization → label each word by max turn overlap → merge consecutive same-speaker words into bubbles. Heavy torch/transformers imports are deliberately delayed until needed; keep it that way so the UI starts quickly.
- `audio_io.py`: decode any librosa-supported audio to 16 kHz mono float32 NumPy. `playback.py`: in-memory `sounddevice` playback by slicing the array. `export.py`: `.txt` export. `utils.py`: bundled icon loading, duration formatting, and atomic JSON writes.
- `config.py` must import nothing from `wordy` (cycle guard). It resolves `models/` and `src/wordy/app/assets/` relative to the package, switching to `sys._MEIPASS` (`models/` and `wordy/app/assets/` inside the bundle) when frozen, and defines `pick_device()`.
- Default device is auto GPU (CUDA, then Apple MPS, then CPU); `--cpu` skips GPU. Models are loaded from `models/`, not downloaded at runtime.

## Packaging

- PyInstaller is a dev dependency (`uv add --dev pyinstaller`); Pillow is already a regular dependency and is required by `CTkImage`. Build the onedir app with `uv sync --locked` then `uv run pyinstaller --clean --noconfirm Wordy.spec`. Output is `dist/Wordy.app` on macOS, `dist/Wordy/` on Windows/Linux. Builds take a couple of minutes and the macOS app is ~1.4 GB.
- `Wordy.spec` uses `src/wordy/main.py` as the entry point (`pathex=["src"]`), reads the version from `pyproject.toml`, sets bundle ID `com.mattrhermanson.wordy`, and selects `assets/icon.icns` / `assets/icon.ico` from `assets/` (packaging icons generated from the 1024×1024 `src/wordy/app/assets/app-icon-press-seal.png`; regenerate `.icns` with `sips` + `iconutil` and `.ico` with Pillow if the icon changes).
- The spec's `datas` copies `models/` → `models/` (bundled Whisper + pyannote models, ~313 MB) and `src/wordy/app/assets/` → `wordy/app/assets/`, plus non-Python data for `customtkinter`, `pyannote.audio` (`telemetry/config.yaml`), and `kernels` (`_internals/python_depends.json`). It collects `torchcodec` dynamic libraries and all `pyannote.audio` submodules via `collect_submodules` because pyannote imports model classes dynamically. Missing any of these produces runtime errors in the built app, not at build time—update the spec when dependencies add data files or dynamic imports.
- Audio models and runtime assets are found in the built app via `config.py` using `sys._MEIPASS`; user settings, sessions, and tip state remain in `platformdirs` locations outside the bundle. The bundle is read-only by design.
- `console=False` in the spec hides worker/startup tracebacks in the GUI's error dialog and in system logs. To debug the packaged pipeline, temporarily set `console=True` in `EXE(...)`, rebuild, run `dist/Wordy.app/Contents/MacOS/Wordy --open <sample>`, then revert before the final build. Verify packaging changes by opening an audio file in the built app and checking that transcription, diarization, and playback complete.
- `.github/workflows/build.yml` builds Windows, Apple Silicon macOS, and Ubuntu 22.04 artifacts on manual dispatch and `v*` tags; the Linux job installs `libportaudio2` for `sounddevice`. CI artifacts are not signed/notarized.

## Theme, Styling, and Assets

- `src/wordy/app/theme.py` is the single source of truth for visual customization: palette and semantic colour tokens, typography, asset/icon paths, radii, spacing, and component sizing. UI modules must consume it (`theme("...")`, `resolve("...")`, `font("...")`, `ICON_ASSETS`, `ICON_SIZES`, and the exported size constants) instead of hardcoding hex colours, font families/sizes, asset filenames, or shared component dimensions. Change the look in `theme.py`, not in individual widgets.
- Core palette values in `theme.py:LIGHT_PALETTE` mirror `STYLE.md`. Derived/semantic tokens (`rule_on_surface`, `selection_bg`, `progress`, `playhead`, `tip_border`, etc.) are built in `_tokens()`; add a semantic token there before using it. Dark mode currently mirrors light mode (`DARK_PALETTE = dict(LIGHT_PALETTE)`) because no dark palette has been designed. Never introduce pure white/black; the guide forbids them.
- Typography lives in three tables in `theme.py`: `_FONT_FILES` (bundled TTF registration), `_FONT_FAMILIES` (role → family/fallback/weight), and `FONT_SIZE_PRESETS` (role sizes for small/medium/large). `App.__init__` calls `theme.register_fonts()` **before** `super().__init__()` creates the Tk root, because Tk caches its font-family list on first query; registering afterward works in dev but can leave bundled fonts falling back to Georgia in the packaged app. `theme.init_fonts()` then creates the shared role fonts after Tk exists; `set_text_size()` reconfigures them in place so widgets update live. Use `font("body")`, `font("speaker")`, `font("meta")`, etc. When adding or changing a role, update all three tables and verify registration; the fallback is Georgia. Do not create standalone `CTkFont` objects in UI modules unless they are `tk.Text` fonts derived from a role (as in `Bubble`).
- Bundled assets live under `src/wordy/app/assets/` and are declared in `theme.py` (`ICON_ASSETS`, `WORDMARK_ASSET`, `APP_ICON_ASSET`). Mono icons are recoloured from their alpha channel by `utils.load_icon` / `utils.load_photo_icon`; full-colour art (the wordmark) uses `utils.load_image`. When adding or swapping an icon, add/move its file under `assets/` and register it in `theme.py`—do not hardcode paths or sizes in widgets. Used brand SVGs and their PNG renders live together; unused concept SVGs remain under the ignored `brand/` directory (see `STYLE.md` §8).
- Reusable visual tunables belong in `theme.py` (for example `TIP_WIDTH`, `TIP_PADDING`, `TIP_MARGIN`, `COPY_BUTTON_SIZE`, `COPY_BUTTON_INSET`, `COPY_HEADER_RESERVE`, `SCRUBBER_*`, `TRANSPORT_BUTTON_SIZE`). Avoid reintroducing local styled constants such as old `TipPopup.WIDTH`/`PADDING`/`DISMISS_ICON` or `Scrubber.BUTTON_SIZE`.
- `STYLE.md` is the design authority for brand voice, palette ratios, typography rules, iconography, and tactile paper styling. After style-related changes, verify the landing screen, bubbles, scrubber/status bar, settings, and tips at each text-size preset.

## First-Run Help Tips (Coach Marks)

The tour is data-driven. `src/wordy/app/help_tips.py` owns tip content (`TIPS`), anchor resolution (`ANCHORS`), trigger names (`TRIGGERS`), completion actions (`ACTIONS`), dismissed-tip persistence, and `TipManager`; `src/wordy/app/tip_popup.py:TipPopup` renders the floating card. `App.__init__` creates `self.tips` before building the screens; all tip code runs on the Tk thread.

### Add or edit a tip

- Add or edit a `TipSpec` in `TIPS` (`src/wordy/app/help_tips.py`). No changes to `tip_popup.py` or `app.py` are needed for copy or placement tweaks; rerouting completion to a new action needs an event hook (see Completion actions).
- Fields: `id` (unique, stable identifier), `trigger`, `anchor`, `title`, `body`, `side` (`below` / `above` / `left` / `right`; placement is clamped to the window, not auto-flipped), `dx` / `dy` (pixel offsets from the preferred side's gap), `order` (ascending within a trigger), and `complete_on` (non-empty tuple of action names from `ACTIONS` that finish the tip when performed).
- Keep an existing `id` when editing copy or placement so it stays marked as seen; changing `id` makes it a new tip that will show again. Removing an entry leaves an ignored id in `help_tips.json`.
- Use a trigger from `TRIGGERS`, an anchor from `ANCHORS`, and actions from `ACTIONS`. `_validate_tips()` runs at import and raises `ValueError` for duplicate ids or unknown trigger/anchor/side/action values, or a tip with no `complete_on`.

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
    complete_on=("playback_started", "timeline_seeked"),
)
```

### Anchors

- `ANCHORS` maps each anchor key to a callable taking `App` and returning a Tk widget. It is resolved lazily at show time, so it can follow widgets that are rebuilt (for example chat bubbles).
- Existing anchors: `nofile.open` (`NoFileScreen.landing_button`), `chat.top` (`ChatView.first_tip_anchor()`, the first bubble's speaker label, falling back to the chat frame), `scrubber.controls` (`Scrubber.play_button`).
- For a new target, expose a public attribute or helper on the widget in `app.py` (do not add new dependencies on private `_widget` names) and add a lambda to `ANCHORS`.
- If the anchor returns `None`, no longer exists, or is not mapped, that tip is skipped without being marked seen and the next queued tip is tried.

### Completion actions

- A tip normally disappears when the user performs one of its `complete_on` actions. `TipManager.performed(action)` marks every tip listing that action as seen, removes matching queued tips, and closes/advances if the visible tip matches. An action performed for a queued tip suppresses that tip. Unknown action names raise `ValueError` at the call site.
- Existing actions and hooks: `file_opened` → `App.open_path()` after a file is chosen (cancelling the dialog does nothing); `word_edit_started` → `ChatView.enter_edit_mode()`; `speaker_edit_started` → `ChatView.enter_speaker_edit()`; `playback_started` → `App.on_play()`; `timeline_seeked` → `App.on_scrubber_seek()`.
- To add an action: add its name to `ACTIONS`, list it in the tip's `complete_on`, and call `self.tips.performed("<action>")` from the relevant Tk-thread event. `ChatView` receives `app.tips.performed` as `on_tip_action` and calls it through `_notify_tip_action()`.
- The icon button in the card's top-right corner is an explicit dismiss/skip fallback: it marks the visible tip seen and advances to the next queued tip without performing the action.

### Triggers and lifecycle

- Existing triggers: `launch` fires from `App.__init__` after 300 ms; `transcript_ready` fires at the end of `App._finish()` after `busy` is cleared. To add a trigger, add its name to `TRIGGERS` and call `self.tips.notify("<trigger>")` from the Tk thread at the right moment.
- `notify()` is a no-op while `app.busy`, deduplicates tips already showing or queued, and waits 250 ms before showing so anchors can finish mapping.
- Choosing a file calls `tips.cancel()` and then `tips.performed("file_opened")`, marking the landing tip seen while dropping other queued tips unmarked. Worker errors call `tips.cancel()`, and `on_quit` calls `tips.close()`; neither marks a visible tip seen, so it returns next launch.
- State lives at `platformdirs.user_config_dir("Wordy")/help_tips.json` (on macOS, `~/Library/Application Support/Wordy/help_tips.json`), shaped `{"version": 1, "seen": {"<tip id>": true}}`. It is written atomically when a tip is dismissed or completed by an action. Missing, corrupt, or malformed state is treated as “nothing seen”.

### Reset, replay, and tune

- `uv run main --reset-tips --tour` — delete saved state and force the whole tour to replay.
- `uv run main --tour` — ignore saved state for this run; each trigger replays its tips (including transcript tips each time another file finishes). Dismissing still marks tips seen.
- `uv run main --reset-tips --tour --open sample/call-audio.mp3` — skip the file dialog to iterate on `transcript_ready` tips. With `--open`, the `launch` tip may be skipped because the app is already busy by the time it fires.
- Manual reset: delete `help_tips.json`, or remove a single tip's id from `"seen"` to replay just that tip. There is no in-app reset UI.
- Visual tuning: card width, padding, margin, and gaps come from `TIP_WIDTH`, `TIP_PADDING`, `TIP_MARGIN`, `TIP_TITLE_GAP`, and `TIP_ICON_GAP` in `theme.py`; colors come from `theme.py`; title/body fonts are `font("ui_strong")` / `font("body")` (so text-size settings apply live). `SHOW_DELAY_MS` in `TipManager` controls the show delay.
- The dismiss control uses `ICON_ASSETS["dismiss"]` at `ICON_SIZES["compact"]` (16×16 px), loaded via `utils.load_photo_icon`. It is a plain `tk.Label` acting as a button because `CTkButton` enforces a larger minimum size; keep the exact 16×16 footprint if you swap the icon.

## Implementation vs. design.md

`design.md` is the original design and is stale in several places—trust the code:

- Sessions are not sidecar `<file>.wordy.json` files. `session_store.py` stores one JSON per absolute audio path at `platformdirs.user_data_dir("Wordy")/sessions/<sha1>.json`, with atomic writes and debounced/flushed saves. `session.py:SessionManager` wraps `SessionStore`.
- Default speaker names are first-appearance letters (`A`, `B`, ...), not `Speaker00`; export prepends `Speaker ` and uses the bubble's `end` time in `MM:SS`.
- There are no `diarize.py`/`align.py` files; those steps are functions in `transcribe.py`.
- GPU is the default when available (design says CPU default).

## Gotchas

- `config.asset()` is the way to resolve bundled assets (`src/wordy/app/assets/`). Bundled fonts are registered from `src/wordy/app/assets/fonts/` by `theme.py`; only if native registration is unavailable does typography fall back to Georgia. Do not reintroduce Arial or add font paths outside `theme.py`.
- Session JSON shape: `source`, `sample_rate`, `duration`, `speakers` (`pyannote_id -> display_name`), `bubbles` (`speaker`, `start`, `end`, `text`, `words`, `edited`).
- Edits are committed and dirty sessions flushed on file switch and quit; preserve that when changing UI flows.

## UI Style Guide

**Color Palette:**

- primary: #95271D
- secondary: #60241E
- accent: #E77B49
- background: #F8EADC
- surface: #D7BC9C
- text: #1A0A08
