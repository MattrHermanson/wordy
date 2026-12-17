# AGENTS.md

Local Tkinter/CustomTkinter transcription app for journalists: Whisper-base + PyAnnote run fully offline on bundled models in `models/`. Requires Python 3.15 (`.python-version`, `pyproject.toml`).

## Commands

- Install/sync deps: `uv sync`
- Run app: `uv run main` (`--cpu` forces CPU; script is named `main`, not `wordy`)
- Lint/format: `ruff check .` and `ruff format --check .` (line length 100, lint ignores, and `required-version = "0.17.2"` in `pyproject.toml`; ruff is a host tool, not a project dependency)
- Rule checks: `uv run python scripts/check_rules.py` (theme.py literals, `config.py` import cycle guard, lazy heavy imports, and steering-doc paths)
- Smoke tests: `uv run python -m unittest discover -s tests -q` (module imports, headless `App` boot, `SessionStore` validation/round-trip)
- Enable the pre-commit hook once per clone: `git config core.hooksPath .githooks` (runs lint/format, rule checks, and smoke tests)
- There is no CI. Verify UI/pipeline changes by running the app on `sample/` audio, and verify packaging changes against the built app.
- `.gitignore` ignores `sample/*`, `test/*`, `STYLE.md`, and `design.md`; force-add fixtures if you intend to commit them. `STYLE.md`/`design.md` are local-only design docs.

## Architecture

- `src/wordy/main.py` → `wordy.app:App` (`src/wordy/app/app.py`). UI modules live under `src/wordy/app/`: `app.py` widgets, `theme.py`, `scrolling.py` (shared touchpad scroll and pointer helpers), `animation.py`, `tip_popup.py`, `settings_window.py`, `help_tips.py`, and `assets/`. Shared `utils.py` holds icon loading, duration formatting, and atomic JSON writes.
- `App` owns the session and `PlaybackManager`; widgets live in `NoFileScreen` / `MainScreen` / `ChatView` / `Scrubber` / `StatusBar`, all in `app.py`.
- Committed text edits and speaker renames write to the session file on disk via a short debounced atomic save (`ChatView._schedule_session_save`, 400 ms); switching files and quitting still flush synchronously as the backstop. Speaker renames update bubble headers in place and only fall back to a full chat rebuild when the rename would change lane identity or merge adjacent groups.
- Bubbles share one set of `tkfont.Font` objects and cached `PhotoImage` icons (`utils.cached_photo_icon`); word clicks resolve arithmetically from per-bubble char offsets (`Bubble._span_offsets`), not per-word Tcl tags. Keep per-widget Tcl object creation out of `Bubble`.
- While the worker runs, `App._tick` grows a skeleton transcript in the chat: one faint empty bubble per `SKELETON_INTERVAL_S` (`ChatView.append_skeleton_bubble`), alternating lanes, sticky-bottom scroll that disengages when the user scrolls up. When the column fills the visible chat, it fades out and the cycle restarts with a single bubble (`ChatView._recycle_skeletons`). Skeletons are ephemeral UI (never in the session) and are cleared by `clear_bubbles` / `render_bubbles`.
- Tk main thread owns all widgets and session state. `app.py:_start_worker` decodes and transcribes on a daemon thread and communicates only via `queue.Queue` events (`stage`, `progress`, `detail`, `checkpoint`, `done`, `error`); `_poll` applies them on the Tk thread. Never touch widgets or session state from the worker.
- Pipeline lives in `transcribe.py`: Whisper word timestamps (`transformers`, `local_files_only=True`) → pyannote diarization → label each word by max turn overlap → merge consecutive same-speaker words into bubbles. Heavy torch/transformers imports are deliberately delayed until needed; keep it that way so the UI starts quickly (UI modules must import `transcribe` lazily inside the worker).
- `audio_io.py`: decode audio files with `soundfile` (libsndfile) + `soxr` resampling, falling back to torchcodec `AudioDecoder` (lazily imported on the worker) for video containers and formats libsndfile cannot read, to 16 kHz mono float32 NumPy. `playback.py`: in-memory `sounddevice` playback by slicing the array. `export.py`: transcript export in four formats (`.txt`, `.md`, `.srt`, `.vtt`) chosen in the export dialog (`src/wordy/app/export_dialog.py`, File → Export Transcript…); the chosen format and options persist via the `export_*` settings.
- `config.py` must import nothing from `wordy` (cycle guard). It resolves `models/` and `src/wordy/app/assets/` relative to the package, switching to `sys._MEIPASS` (`models/` and `wordy/app/assets/` inside the bundle) when frozen, and defines `pick_device()`.
- `SessionManager.save_final` clears `transcript_words`: the flat word list only exists to resume an unfinished pipeline, and the word timings live on in each bubble, so finished sessions store the words once (not twice).
- Session validation is strict on load and on new content. Saves skip re-validating the leading whisper windows already validated by an earlier save (`SessionManager` tracks the prefix by list identity, `SessionStore.save(trusted_windows=...)`); a replaced or shrunk windows list falls back to full validation.
- Default device is auto GPU (CUDA, then Apple MPS, then CPU); `--cpu` skips GPU. Models are loaded from `models/`, not downloaded at runtime.

## Packaging

- PyInstaller is a dev dependency (`uv add --dev pyinstaller`); Pillow is already a regular dependency and is required by `CTkImage`. Build the onedir app with `uv sync --locked` then `uv run pyinstaller --clean --noconfirm Wordy.spec`. Output is `dist/Wordy.app` on macOS, `dist/Wordy/` on Windows/Linux. Builds take a couple of minutes and the macOS app is ~1.4 GB.
- `Wordy.spec` uses `src/wordy/main.py` as the entry point (`pathex=["src"]`), reads the version from `pyproject.toml`, sets bundle ID `com.mattrhermanson.wordy`, and selects `assets/icon.icns` / `assets/icon.ico` from `assets/` (packaging icons generated from the 1024×1024 `src/wordy/app/assets/app-icon-press-seal.png`; regenerate via `sips` + `iconutil` and Pillow if the icon changes).
- The spec's `datas` copies `models/` → `models/` (bundled Whisper + pyannote models, ~313 MB) and `src/wordy/app/assets/` → `wordy/app/assets/`, plus non-Python data for `customtkinter`, `pyannote.audio` (its telemetry config), and `kernels` (its python_depends JSON). It collects `torchcodec` dynamic libraries and all `pyannote.audio` submodules via `collect_submodules` because pyannote imports model classes dynamically. Missing any of these produces runtime errors in the built app, not at build time—update the spec when dependencies add data files or dynamic imports.
- macOS DMG installer: install [create-dmg](https://github.com/sindresorhus/create-dmg) globally (`npm install --global create-dmg`; with npm 12 allow install scripts via `npm install --global --allow-scripts=fs-xattr,macos-alias create-dmg`), then run `create-dmg --overwrite --no-code-sign 'dist/Wordy.app' dist`. `--no-code-sign` is required when no Apple Developer signing identity exists. Output is `<App Name> <CFBundleShortVersionString>.dmg` (for example `dist/Wordy 0.1.0.dmg`); `create-dmg` composes the mounted volume icon from the app's `.icns` automatically and adds the Applications shortcut. Pass a version folder (such as `dist/v0.0.1-alpha`) as the destination when staging a release.
- Audio models and runtime assets are found in the built app via `config.py` using `sys._MEIPASS`; user settings, sessions, and tip state remain in `platformdirs` locations outside the bundle. The bundle is read-only by design.
- `console=False` in the spec hides worker/startup tracebacks in the GUI's error dialog and in system logs. To debug the packaged pipeline, temporarily set `console=True` in `EXE(...)`, rebuild, run `dist/Wordy.app/Contents/MacOS/Wordy --open <sample>`, then revert before the final build. Verify packaging changes by opening an audio file in the built app and checking that transcription, diarization, and playback complete.

## Styling and Help Tips

- All visual styling lives in `theme.py`; read `docs/styling.md` before changing theme, fonts, assets, or layout tunables.
- The first-run coach-mark tour is data-driven from `help_tips.py`; read `docs/help-tips.md` before adding, editing, or retuning a tip.

## Gotchas

- `design.md` (local-only, gitignored) is the original design and is stale—trust the code: sessions store one JSON per absolute audio path under `platformdirs.user_data_dir("Wordy")/sessions/` via `session_store.py` / `session.py:SessionManager`; default speaker names are first-appearance letters (`A`, `B`, ...); the `.txt` export prepends `Speaker ` with the bubble's `end` time in `MM:SS`, while `.srt`/`.vtt` cues always carry turn start/end times (so the timestamp option only applies to `.txt`/`.md`); there are no separate diarization/alignment modules (those steps are functions in `transcribe.py`); GPU is the default when available.
- Session JSON schema (strictly validated by `session_store.py`): `schema_version`, `source`, `sample_rate`, `duration`, `stages`, `whisper`, `transcript_words`, `speakers`, `bubbles`.
- Edits are committed and written to disk through the debounced session save; a synchronous flush on file switch and quit remains the backstop, so an edit is never lost in either flow — preserve that when changing UI flows.
