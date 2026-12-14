"""Wordy: transcript editor and audio playback UI.

The Tk main thread owns widgets and session state. Audio decoding and transcription run
in a worker thread and communicate with the UI through a queue. Playback position is
read from PlaybackManager and mirrored into the Scrubber.
"""

# ------------------------ TODO List ------------------------------
# 1. (done) Progress bar is connected
# 2. Chat bubbles not on left or right
# 3. Clicking on speaker names is clunky and shouldn't play audio
# 4. Clean code of comments and BS
# 5. Scrubber bar ui is ugly
# 6. UI style needs reword
# 7. BUG: can't seek when paused
# 8. What is progress time for, pretty useless rn.
# 9. Better progress bar interpolation

import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from tkinter import filedialog, messagebox, simpledialog

import customtkinter as ctk

from wordy.audio_io import load_audio
from wordy.config import ICON_SIZE, SAMPLE_RATE, pick_device
from wordy.export import ExportManager
from wordy.playback import PlaybackManager
from wordy.session import SessionManager
from wordy.utils import load_icon

STAGES = ["decode", "transcribe", "diarize", "ready"]

# Queue event types
QUEUE_PROGRESS = "progress"
QUEUE_ERROR = "error"
QUEUE_COMPLETE = "complete"

# ETA thresholds
ETA_CALC_THRESHOLD = 2.5  # Don't calculate ETA until >= 2.5% progress
ETA_DONE_THRESHOLD = 98  # Show "done" at >= 98% progress

# Stage count for indicator
TOTAL_STAGES = 3  # decode, transcribe, diarize (ready not counted)

# Share of overall progress each stage represents (sums to 1.0). Tune from a real run.
STAGE_WEIGHTS = {"decode": 0.05, "transcribe": 0.65, "diarize": 0.30}

FONT_BUTTON: ctk.CTkFont
FONT_STATUS: ctk.CTkFont
FONT_BODY: ctk.CTkFont
FONT_SPEAKER: ctk.CTkFont


def init_fonts() -> None:
    # TODO: load bundled custom fonts here in the future.
    family = "Arial"

    global FONT_BUTTON, FONT_STATUS, FONT_BODY, FONT_SPEAKER
    FONT_BUTTON = ctk.CTkFont(family=family, size=18)
    FONT_STATUS = ctk.CTkFont(family=family, size=13)
    FONT_BODY = ctk.CTkFont(family=family, size=16)
    FONT_SPEAKER = ctk.CTkFont(family=family, size=12, weight="bold")


def fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


class App(tk.Tk):
    """Application coordinator.

    App owns the session and the real PlaybackManager. UI components receive callbacks
    rather than reaching into App or constructing their own playback objects.
    """

    def __init__(self, force_cpu: bool = False) -> None:
        super().__init__()
        init_fonts()
        self.title("Wordy")
        self.geometry("800x600")
        self.minsize(640, 420)

        self.force_cpu = force_cpu
        self.session: SessionManager | None = None
        self.playback: PlaybackManager | None = None
        self.busy = False
        self._closing = False
        self._q = queue.Queue()
        self._poll_job: str | None = None
        self._tick_job: str | None = None
        self._stage_status = {stage: "queued" for stage in STAGES}
        self._stage_fraction: dict[str, float] = {}  # 0..1 within the active stage
        self._last_export_dir: str | None = None
        self._time_start: float | None = None

        self._build_menu()

        self.no_file_screen = NoFileScreen(self, self.on_open)
        self.main_screen = MainScreen(self, self)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.no_file_screen.grid(row=0, column=0, sticky="nsew")
        self.main_screen.grid(row=0, column=0, sticky="nsew")
        self.main_screen.grid_remove()
        self.current = "nofile"

        self._render_stages()
        self.protocol("WM_DELETE_WINDOW", self.on_quit)
        self._tick_job = self.after(100, self._tick)

    # ---------- screen management ----------

    def _show_main_screen(self) -> None:
        self.no_file_screen.grid_remove()
        self.main_screen.grid()
        self.current = "main"

    def _show_no_file_screen(self) -> None:
        self.main_screen.grid_remove()
        self.no_file_screen.grid()
        self.current = "nofile"

    def toggle_screen(self) -> None:
        """Compatibility helper: show the screen appropriate to the current session."""
        if self.session is None:
            self._show_no_file_screen()
        else:
            self._show_main_screen()

    # ---------- menu ----------

    def _build_menu(self) -> None:
        mod = "Command" if sys.platform == "darwin" else "Control"
        accel = "Cmd" if sys.platform == "darwin" else "Ctrl"
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Open File", accelerator=f"{accel}+O", command=self.on_open)
        file_menu.add_command(label="Export .txt", accelerator=f"{accel}+E", command=self.on_export)
        file_menu.add_separator()
        file_menu.add_command(label="Quit", accelerator=f"{accel}+Q", command=self.on_quit)
        menubar.add_cascade(label="File", menu=file_menu)
        self.config(menu=menubar)
        self.bind(f"<{mod}-o>", lambda _event: self.on_open())
        self.bind(f"<{mod}-e>", lambda _event: self.on_export())
        self.bind(f"<{mod}-q>", lambda _event: self.on_quit())

    # ---------- opening and processing audio ----------

    def on_open(self) -> None:
        if self.busy:
            return

        path = filedialog.askopenfilename(
            title="Open Audio File",
            filetypes=[("Audio files", "*.wav *.mp3 *.ogg *.flac")],
        )
        if not path:
            return

        self._commit_all_edits()
        # Switching files must not discard edits from the previously loaded session.
        if self.session is not None and self.session.is_dirty():
            self.session.flush()
        if self.playback is not None:
            self.playback.stop()
        self.playback = None

        self.main_screen.chat.attach_empty()
        self.main_screen.scrubber.reset()

        try:
            self.session = SessionManager(path, {"sample_rate": SAMPLE_RATE, "duration": 0.0})
            has_saved_session = self.session.load()
        except Exception as exc:
            self.session = None
            self._show_no_file_screen()
            messagebox.showerror("Could not open file", str(exc))
            return

        self._stage_status = {stage: "queued" for stage in STAGES}
        self._stage_fraction = {}
        if has_saved_session:
            self._stage_status.update(transcribe="done", diarize="done")

        self.busy = True
        self._time_start = time.monotonic()
        self.main_screen.status.reset()
        self.main_screen.status.update_status(
            file=path,
            progress=self._stage_progress(),
            step="decode",
        )
        self._render_stages()
        self._show_main_screen()

        self._start_worker(path, need_transcribe=not has_saved_session)
        self._schedule_poll()

    def _start_worker(self, path: str, need_transcribe: bool) -> None:
        """Decode and optionally transcribe off the UI thread.

        The worker only puts messages on the queue. All session and widget changes
        happen later on the Tk main thread.
        """
        event_queue = self._q
        force_cpu = self.force_cpu

        def work() -> None:
            try:
                event_queue.put(("stage", "decode", "active"))
                audio = load_audio(path)
                event_queue.put(("stage", "decode", "done"))

                result = None
                if need_transcribe:
                    # Heavy imports are delayed until a transcription is actually needed.
                    from wordy.transcribe import transcribe

                    device = pick_device(force_cpu)
                    result = transcribe(
                        audio,
                        device,
                        on_stage_status=lambda stage, status: event_queue.put(
                            ("stage", stage, status)
                        ),
                        on_progress=lambda stage, fraction: event_queue.put(
                            ("progress", stage, fraction)
                        ),
                    )

                event_queue.put(("done", audio, result))
            except Exception:
                event_queue.put(("error", traceback.format_exc()))

        threading.Thread(target=work, daemon=True, name="wordy-audio-worker").start()

    def _schedule_poll(self) -> None:
        if self._poll_job is None and not self._closing:
            self._poll_job = self.after(100, self._poll)

    def _poll(self) -> None:
        """Consume worker messages on the Tk thread."""
        self._poll_job = None
        while True:
            try:
                message = self._q.get_nowait()
            except queue.Empty:
                break

            kind = message[0]
            if kind == "stage":
                stage, status = message[1], message[2]
                if stage in self._stage_status:
                    self._stage_status[stage] = status
                self._render_stages()
                self.main_screen.status.update_status(
                    progress=self._stage_progress(),
                    step=stage,
                )
            elif kind == "progress":
                stage, fraction = message[1], message[2]
                self._stage_fraction[stage] = fraction
                self.main_screen.status.update_status(progress=self._stage_progress())
            elif kind == "done":
                self._finish(message[1], message[2])
                return
            elif kind == "error":
                self._handle_worker_error(message[1])
                return

        if self.busy:
            self._schedule_poll()

    def _stage_progress(self) -> int:
        """Overall 0-100 progress: finished stages plus the active stage's fraction."""
        total = 0.0
        for stage, weight in STAGE_WEIGHTS.items():
            status = self._stage_status.get(stage)
            if status == "done":
                total += weight
            elif status == "active":
                total += weight * self._stage_fraction.get(stage, 0.0)
        return max(0, min(100, round(100 * total)))

    def _finish(self, audio, result) -> None:
        """Create the audio player and bind the completed session to the UI."""
        if self.session is None:
            return

        session = self.session
        try:
            self.playback = PlaybackManager(audio, SAMPLE_RATE)
            if result is not None:
                session.bubbles = result["bubbles"]
                session.speakers = result["speakers"]

            session.duration = self.playback.duration
            session.save()

            self.main_screen.chat.attach(session, self.playback)
            self.main_screen.scrubber.set_total_duration(self.playback.duration)
            self.main_screen.scrubber.update_position(0.0)
            self.main_screen.scrubber.set_playing(False)

            self._stage_status["ready"] = "done"
            self._render_stages()
            self.main_screen.status.set_complete()
            self.main_screen.status.update_status(file=session.source_path)
            self.busy = False
        except Exception:
            self._handle_worker_error(traceback.format_exc())

    def _handle_worker_error(self, error_text: str) -> None:
        self.busy = False
        if self.playback is not None:
            try:
                self.playback.stop()
            except Exception:
                pass  # FIX: added error logging

        self.main_screen.chat._commit_active()
        self.main_screen.chat.attach_empty()
        self.playback = None
        self.session = None
        self.main_screen.scrubber.reset()
        self.main_screen.status.set_error(error_text)
        self._show_no_file_screen()
        messagebox.showerror("Processing failed", error_text)

    def _render_stages(self) -> None:
        stage_text = "   ".join(f"{stage}: {self._stage_status[stage]}" for stage in STAGES)
        self.main_screen.status.update_status(step=stage_text)

    # ---------- playback coordination ----------

    def on_play(self) -> None:
        """Start or resume playback from the scrubber's selected position."""
        if self.playback is None:
            return

        start = self.main_screen.scrubber.get_position()
        duration = float(self.playback.duration)
        if start >= duration - 0.05:
            start = 0.0

        self.playback.play(start)
        self.main_screen.scrubber.set_playing(True)

    def on_pause(self) -> None:
        """Pause audio; PlaybackManager.stop() retains its current position."""
        if self.playback is None:
            return

        self.playback.stop()
        position = self.playback.position()
        self.main_screen.scrubber.set_playing(False)
        self.main_screen.scrubber.update_position(position)

    def on_stop(self) -> None:
        """Stop audio and reset the selected position to the beginning."""
        if self.playback is not None:
            self.playback.stop()
        self.main_screen.scrubber.set_playing(False)
        self.main_screen.scrubber.update_position(0.0)

    def on_scrubber_seek(self, seconds: float) -> None:
        """Commit a scrubber seek only when audio was already playing.

        The Scrubber calls this once on mouse release, not on every drag motion.
        When paused, it merely remembers the selected position; Play uses that position.
        """
        if self.playback is not None and self.playback.is_playing:
            self.playback.play(seconds)

    def on_chat_playback(self, start: float) -> None:
        """Synchronize the scrubber immediately when a transcript segment is played."""
        self.main_screen.scrubber.update_position(start)
        self.main_screen.scrubber.set_playing(True)

    def _tick(self) -> None:
        """Mirror PlaybackManager's real position into the scrubber display."""
        self._tick_job = None
        if self._closing:
            return

        if self.playback is not None:
            try:
                position = self.playback.position()
                is_playing = bool(self.playback.is_playing)
                self.main_screen.scrubber.update_position(position)
                self.main_screen.scrubber.set_playing(is_playing)
            except Exception:
                # Do not let a transient player error kill the Tk refresh loop.
                traceback.print_exc()

        self._tick_job = self.after(100, self._tick)

    # ---------- editing, export, and shutdown ----------

    def _commit_all_edits(self) -> None:
        if hasattr(self, "main_screen") and self.main_screen.chat is not None:
            self.main_screen.chat._commit_active()

    def on_export(self) -> None:
        if not self.session or not self.session.bubbles:
            messagebox.showerror("Export failed", "Nothing to export yet.")
            return

        self._commit_all_edits()
        stem = os.path.splitext(os.path.basename(self.session.source_path))[0]
        default_name = f"{stem}.txt"
        export_path = filedialog.asksaveasfilename(
            title="Export to .txt",
            initialdir=self._last_export_dir or ".",
            initialfile=default_name,
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not export_path:
            return

        exporter = ExportManager(self.session, export_path)
        if exporter.export_to_text():
            self._last_export_dir = os.path.dirname(export_path) or "."
            messagebox.showinfo("Exported", f"Wrote {export_path}")
        else:
            messagebox.showerror("Export failed", "Could not write the .txt file.")

    def on_quit(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._commit_all_edits()

        for job in (self._poll_job, self._tick_job):
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass

        if self.playback is not None:
            try:
                self.playback.stop()
            except Exception:
                pass
        if self.session is not None and self.session.is_dirty():
            self.session.flush()
        self.destroy()


class NoFileScreen(tk.Frame):
    """Landing screen displayed before an audio file is selected."""

    def __init__(self, parent, open_callback) -> None:
        super().__init__(parent)
        self.landing_button = tk.Button(
            self,
            text="Open File",
            command=open_callback,
            font=FONT_BUTTON,
            padx=40,
            pady=20,
        )
        self.landing_button.pack(expand=True)


class MainScreen(tk.Frame):
    """Main application screen: status, transcript, and playback controls."""

    def __init__(self, parent, app: App) -> None:
        super().__init__(parent)
        self.status = StatusBar(self)
        self.chat = ChatView(self, on_playback_started=app.on_chat_playback)
        self.scrubber = Scrubber(
            self,
            on_seek=app.on_scrubber_seek,
            on_play=app.on_play,
            on_pause=app.on_pause,
            on_stop=app.on_stop,
        )

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.status.grid(row=0, column=0, sticky="ew")
        self.chat.grid(row=1, column=0, sticky="nsew")
        self.scrubber.grid(row=2, column=0, sticky="ew")


class StatusBar(ctk.CTkFrame):
    """Status bar component with three-column layout.

    API:
        update(file=..., progress=..., eta=..., step=..., error=...)
            Batch update. Only the provided fields change; all are optional.
        set_error(message) / set_complete()
        handle_event((kind, payload))   dispatch a worker-queue event
        show() / hide() / reset()
        error_message                   full (untruncated) error text, or None

    Data Contracts:
        - percent: int, 0-100
        - eta: int seconds, 0 if progress < 2.5% or progress >= 98%
        - step: str, lowercase verb form ("decoding", "transcribing", "diarizing")
        - file: str, full path (truncated by the status bar)
        - error: str, exception message
    """

    # Constants for ETA clamping
    ETA_CALC_THRESHOLD = 2.5
    ETA_DONE_THRESHOLD = 98

    # Constants for step indicator
    TOTAL_STAGES = 3  # decode, transcribe, diarize

    # Cell widths in logical px (customtkinter applies DPI scaling itself)
    FILE_COL_WIDTH = 200
    STEP_COL_WIDTH = 150
    STAGE_COL_WIDTH = 44
    PERCENT_WIDTH = 44
    ETA_WIDTH = 100
    TEXT_PAD = 6  # slack so truncated text never touches the cell edge

    PROGRESS_COLOR = "white"
    ERROR_COLOR = "#e5484d"
    TRACK_COLOR = ("gray75", "gray30")  # (light mode, dark mode)

    _STAGE_INDEX = {
        "decode": 0,
        "decoding": 0,
        "transcribe": 1,
        "transcribing": 1,
        "diarize": 2,
        "diarizing": 2,
    }

    _current_file: str | None
    _current_progress: float
    _current_eta: int
    _current_step: str
    _current_stage_index: int
    _is_error: bool
    _error_message: str | None
    _started_at: float | None

    def __init__(self, parent):
        super().__init__(parent, corner_radius=0)
        self._reset_state()
        self._create_widgets()
        self._refresh()

    def _reset_state(self) -> None:
        self._current_file = None
        self._current_progress = 0
        self._current_eta = 0
        self._current_step = ""
        self._current_stage_index = 0
        self._is_error = False
        self._error_message = None
        self._started_at = None

        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.columnconfigure(2, weight=0)

    def _create_widgets(self) -> None:
        # Left: file path
        self._file_label = ctk.CTkLabel(
            self, text="", width=self.FILE_COL_WIDTH, anchor="w", font=FONT_STATUS
        )
        self._file_label.grid(row=0, column=0, sticky="w", padx=(12, 8), pady=6)

        # Middle: [progress bar ......] 34%  02:00
        middle = ctk.CTkFrame(self, fg_color="transparent")
        middle.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        middle.columnconfigure(0, weight=1)
        self._bar = ctk.CTkProgressBar(
            middle, height=10, progress_color=self.PROGRESS_COLOR, fg_color=self.TRACK_COLOR
        )
        self._bar.grid(row=0, column=0, sticky="ew")
        self._percent_label = ctk.CTkLabel(
            middle, text="", width=self.PERCENT_WIDTH, anchor="e", font=FONT_STATUS
        )
        self._percent_label.grid(row=0, column=1, padx=(8, 0))
        self._eta_label = ctk.CTkLabel(
            middle, text="", width=self.ETA_WIDTH, anchor="w", font=FONT_STATUS
        )
        self._eta_label.grid(row=0, column=2, padx=(4, 0))

        # Right: step text + (N/3)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=2, sticky="e", padx=(8, 12), pady=6)
        self._step_label = ctk.CTkLabel(
            right, text="", width=self.STEP_COL_WIDTH, anchor="e", font=FONT_STATUS
        )
        self._step_label.grid(row=0, column=0)
        self._stage_label = ctk.CTkLabel(
            right, text="", width=self.STAGE_COL_WIDTH, anchor="w", font=FONT_STATUS
        )
        self._stage_label.grid(row=0, column=1, padx=(4, 0))
        self._default_text_color = self._step_label.cget("text_color")

    @property
    def error_message(self) -> str | None:
        """Full error text (the label only shows a truncated version)."""
        return self._error_message

    def update_status(self, *, file=None, progress=None, eta=None, step=None, error=None):
        """Batch update; only the provided fields change.

        If progress is given without eta, the ETA is estimated from the time since
        the first update() call.
        """
        if self._started_at is None:
            self._started_at = time.monotonic()

        if file is not None:
            self._current_file = file

        if step is not None:
            self._current_step = step
            self._current_stage_index = self._get_stage_index(step)

        if progress is not None:
            self._current_progress = max(0, min(100, progress))

        if eta is not None:
            self._current_eta = int(eta)
        elif progress is not None:
            elapsed = time.monotonic() - self._started_at
            self._current_eta = self._calculate_eta(self._current_progress, elapsed)

        if error is not None:
            self._is_error = True
            self._error_message = error

        self._refresh()

    def set_error(self, message: str) -> None:
        self.update_status(error=message)

    def set_complete(self) -> None:
        self._current_step = "complete"
        self._current_progress = 100
        self._current_eta = 0
        self._current_stage_index = self.TOTAL_STAGES - 1
        self._refresh()

    def handle_event(self, event: tuple) -> None:
        """Dispatch a worker-queue event: ("progress" | "error" | "complete", payload)."""
        kind, payload = event
        if kind == QUEUE_PROGRESS:
            self._handle_progress_event(payload)
        elif kind == QUEUE_ERROR:
            self._handle_error_event(payload)
        elif kind == QUEUE_COMPLETE:
            self._handle_complete_event(payload)

    def reset(self) -> None:
        """Clear all state (new file, or file unloaded)."""
        self._reset_state()
        self._refresh()

    def hide(self) -> None:
        """Hide the bar (NoFileScreen shown) and clear its state.

        grid_remove() rather than grid_forget(): it remembers the row/column/sticky
        that MainScreen gave us, so show() can restore them with a bare grid().
        """
        self.reset()
        self.grid_remove()

    def show(self) -> None:
        self.grid()

    # ---------- event handlers ----------

    def _handle_progress_event(self, payload: dict) -> None:
        self.update_status(
            progress=payload.get("percent"),
            eta=payload.get("eta"),
            step=payload.get("step"),
        )

    def _handle_error_event(self, payload: dict) -> None:
        self.set_error(payload.get("message", "unknown error"))

    def _handle_complete_event(self, payload: dict) -> None:
        self.set_complete()

    # ---------- pure helpers ----------

    def _get_stage_index(self, step: str) -> int:
        """Map a step name to 0/1/2. Accepts "decode" or "decoding" forms.

        Unknown names (e.g. "ready") keep the current index.
        """
        return self._STAGE_INDEX.get(step.lower(), self._current_stage_index)

    def _calculate_eta(self, progress: float, time_elapsed: float) -> int:
        if progress < self.ETA_CALC_THRESHOLD or progress >= self.ETA_DONE_THRESHOLD:
            return 0
        return int(round(time_elapsed * (100 - progress) / progress))

    def _format_eta_display(self, eta: int) -> str:
        if eta == 0 and self._current_progress < self.ETA_CALC_THRESHOLD:
            return "calculating..."
        if eta == 0 and self._current_progress >= self.ETA_DONE_THRESHOLD:
            return "done"
        return fmt(eta)

    def _truncate_path(self, path: str) -> str:
        """Fit path into the file cell by cutting the middle; the extension survives."""
        if not path:
            return ""
        max_px = self.FILE_COL_WIDTH - self.TEXT_PAD
        if FONT_STATUS.measure(path) <= max_px:
            return path
        stem, ext = os.path.splitext(path)
        for keep in range(len(stem) - 1, -1, -1):  # how many stem chars to keep
            head = (keep + 1) // 2
            tail = keep - head
            candidate = stem[:head] + "..." + (stem[-tail:] if tail else "") + ext
            if FONT_STATUS.measure(candidate) <= max_px:
                return candidate
        return "..." + ext

    def _truncate_end(self, text: str, max_px: int) -> str:
        if FONT_STATUS.measure(text) <= max_px:
            return text
        for n in range(len(text) - 1, -1, -1):
            candidate = text[:n].rstrip() + "..."
            if FONT_STATUS.measure(candidate) <= max_px:
                return candidate
        return "..."

    # ---------- widget updates ----------

    def _refresh(self) -> None:
        self._update_file_display()
        self._update_progress_display()
        self._update_progress_bar_color()
        self._update_eta_display()
        self._update_step_display()

    def _update_file_display(self) -> None:
        self._file_label.configure(text=self._truncate_path(self._current_file or ""))

    def _update_progress_display(self) -> None:
        self._bar.set(self._current_progress / 100)
        self._percent_label.configure(text=f"{int(self._current_progress)}%")

    def _update_progress_bar_color(self) -> None:
        color = self.ERROR_COLOR if self._is_error else self.PROGRESS_COLOR
        self._bar.configure(progress_color=color)

    def _update_eta_display(self) -> None:
        self._eta_label.configure(text=self._format_eta_display(self._current_eta))

    def _update_step_display(self) -> None:
        if self._is_error:
            text = self._truncate_end(
                f"error: {self._error_message}", self.STEP_COL_WIDTH - self.TEXT_PAD
            )
            color = self.ERROR_COLOR
        else:
            text = self._current_step
            color = self._default_text_color
        self._step_label.configure(text=text, text_color=color)

        if self._current_step:
            indicator = f"({self._current_stage_index + 1}/{self.TOTAL_STAGES})"
        else:
            indicator = ""
        self._stage_label.configure(text=indicator)


# Right-click is <Button-3> on Windows/Linux but <Button-2> (or Ctrl+click) on macOS.
if sys.platform == "darwin":
    RIGHT_CLICK_EVENTS = ("<Button-2>", "<Control-Button-1>")
else:
    RIGHT_CLICK_EVENTS = ("<Button-3>",)

WORD_RE = re.compile(r"\S+")  # one match == one word of a bubble's text
WORD_TAG_RE = re.compile(r"^b(\d+)_w(\d+)$")  # tag name: b<bubble index>_w<word index>
PLAY_PADDING = 0.5  # seconds of context added by right-click playback

# Speaker accent colours, picked by the speaker's position in session.speakers so a rename
# never changes a speaker's colour.
SPEAKER_COLORS = ["#3b82f6", "#e5484d", "#16a34a", "#d97706", "#9333ea", "#0891b2"]


class Bubble(ctk.CTkFrame):
    """One speaker turn: a header plus the text of one or more merged transcript bubbles.

    Structure:
        Bubble (CTkFrame)
            speaker_label (CTkLabel)     left-click plays, double-click renames
            text_container (CTkFrame)
                tk.Text                  read mode: word tags, click to edit
                or [tk.Text] CTkEntry [tk.Text]
                                         edit mode: the entry replaces the edited bubble's
                                         text; the other merged bubbles stay visible around it

    """

    BODY_FG = ("gray10", "gray90")  # (light mode, dark mode)
    BODY_BG = ("white", "gray20")

    def __init__(self, parent, chat: ChatView, indices: list[int], speaker_name: str, accent: str):
        super().__init__(parent, corner_radius=10, fg_color=self.BODY_BG)
        self.chat = chat
        self.indices = list(indices)
        self.speaker_name = speaker_name
        self.key = (tuple(self.indices), speaker_name)  # lets ChatView reuse unchanged widgets
        self.entry: ctk.CTkEntry | None = None  # set while one of our bubbles is being edited
        self._segments: list[tk.Widget] = []  # widgets currently inside text_container
        self._text_sig: tuple | None = None  # texts last rendered; None forces a rebuild
        # tk.Text does no DPI scaling of its own, so scale its font to match the CTk widgets.
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        self._text_font = tkfont.Font(
            family=FONT_BODY.cget("family"), size=-round(FONT_BODY.cget("size") * scale)
        )

        self.columnconfigure(0, weight=1)
        self.speaker_label = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            text_color=accent,
            font=FONT_SPEAKER,
        )
        self.speaker_label.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 0))
        self.speaker_label.bind("<Button-1>", lambda e: chat.play_group(self.indices))
        self.speaker_label.bind("<Double-Button-1>", lambda e: chat.rename_speaker_of(self.indices))
        for seq in RIGHT_CLICK_EVENTS:
            self.speaker_label.bind(seq, lambda e: chat.play_group(self.indices, PLAY_PADDING))

        self.text_container = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.text_container.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 10))
        self.text_container.columnconfigure(0, weight=1)

        self.refresh()

    # ---------- content ----------

    def refresh(self) -> None:
        """Sync header and text with the session data (skips the text if it is unchanged)."""
        first = self.chat.get_bubble(self.indices[0])
        last = self.chat.get_bubble(self.indices[-1])
        self.speaker_label.configure(
            text=f"{self.speaker_name}   {fmt(first['start'])} - {fmt(last['end'])}"
        )
        if self._text_sig != self._current_sig():
            self.show_text()

    def _current_sig(self) -> tuple:
        return tuple(self.chat.bubble_text(i) for i in self.indices)

    def show_text(self) -> None:
        """(Re)build read mode: one tk.Text with every word tagged. Leaves edit mode."""
        self._clear_segments()
        tb = self._make_text(self.indices, interactive=True)
        tb.grid(row=0, column=0, sticky="ew")
        self._segments = [tb]
        self._text_sig = self._current_sig()

    def focus_text(self) -> None:
        if self._segments and isinstance(self._segments[0], tk.Text):
            self._segments[0].focus_set()

    def _clear_segments(self) -> None:
        for seg in self._segments:
            seg.destroy()
        self._segments = []
        self.entry = None

    def _make_text(self, indices: list[int], interactive: bool) -> tk.Text:
        fg, bg = self._body_colors()
        tw = tk.Text(
            self.text_container,
            height=1,  # corrected by _fit() as soon as the widget has a width
            wrap="word",
            font=self._text_font,
            fg=fg,
            bg=bg,
            borderwidth=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            cursor="xterm",
            insertwidth=0,
        )
        self._fill(tw, indices)
        tw.tag_configure("hover", underline=True)
        tw._wordy_hover = None
        tw._wordy_fit_width = None
        tw.bind("<Configure>", lambda e: self._fit(tw, e.width), add="+")
        self.chat.bind_wheel(tw)
        if interactive:
            tw.bind("<Button-1>", lambda e: self._on_text_click(tw, e))
            tw.bind("<B1-Motion>", lambda e: "break")  # no drag-selection
            for seq in RIGHT_CLICK_EVENTS:
                tw.bind(seq, lambda e: self._on_text_right_click(tw, e))
            tw.bind("<Motion>", lambda e: self._on_motion(tw, e))
            tw.bind("<Leave>", lambda e: self._set_hover(tw, None))
        return tw

    def _body_colors(self) -> tuple[str, str]:
        """(text, background) for the current light/dark mode; tk.Text can't take a pair."""
        i = 1 if ctk.get_appearance_mode() == "Dark" else 0
        return self.BODY_FG[i], self.BODY_BG[i]

    def _set_appearance_mode(self, mode_string: str) -> None:
        """customtkinter calls this when light/dark changes; recolour the plain tk.Text parts."""
        super()._set_appearance_mode(mode_string)
        fg, bg = self._body_colors()
        for seg in getattr(self, "_segments", []):
            if isinstance(seg, tk.Text):
                seg.configure(fg=fg, bg=bg)

    def _fill(self, tw: tk.Text, indices: list[int]) -> None:
        """Insert the text of the given bubbles, tagging every word with its bubble/word index.

        Whitespace is preserved exactly. Words are matched to bubble.words by position.
        """
        # One insert call with alternating (text, tags) arguments: a Tcl call per word is slow.
        parts: list = []
        for n, bi in enumerate(indices):
            if n:
                parts += [" ", ""]  # separator between merged bubbles
            text = self.chat.bubble_text(bi)
            pos = 0
            for k, m in enumerate(WORD_RE.finditer(text)):
                if m.start() > pos:
                    parts += [text[pos : m.start()], ""]
                parts += [m.group(), f"b{bi}_w{k}"]
                pos = m.end()
        tw.configure(state="normal")
        tw.delete("1.0", "end")
        if parts:
            tw.insert("end", *parts)
        tw.configure(state="disabled")

    def _fit(self, tw: tk.Text, width: int) -> None:
        """Set the height to exactly the number of wrapped lines (no inner scrolling).

        Wrapping depends only on the width, so this runs when the width changes. <Configure>
        also fires when a box merely moves (a bubble above it grew), and re-measuring on those
        made rendering N bubbles cost O(N^2) measurements.
        """
        if width == tw._wordy_fit_width:
            return
        tw._wordy_fit_width = width
        try:
            # "update" makes Tk finish its (otherwise lazy) line measurement first; without it
            # a resize event can see a stale count.
            res = tw.count("1.0", "end", "update", "displaylines")
        except tk.TclError:
            return
        lines = res[0] if isinstance(res, (tuple, list)) else res
        if lines and lines != int(tw.cget("height")):
            tw.configure(height=lines)

    # ---------- hit testing / hover ----------

    @staticmethod
    def _word_at(tw: tk.Text, event) -> tuple[int, int] | None:
        """(bubble index, word index) of the word under the pointer, else the nearest neighbour."""
        idx = tw.index(f"@{event.x},{event.y}")
        for probe in (idx, f"{idx}-1c", f"{idx}+1c"):
            for tag in tw.tag_names(probe):
                m = WORD_TAG_RE.match(tag)
                if m:
                    return int(m.group(1)), int(m.group(2))
        return None

    def _set_hover(self, tw: tk.Text, hit: tuple[int, int] | None) -> None:
        if hit == tw._wordy_hover:
            return
        tw._wordy_hover = hit
        tw.tag_remove("hover", "1.0", "end")
        if hit:
            ranges = tw.tag_ranges(f"b{hit[0]}_w{hit[1]}")
            if ranges:
                tw.tag_add("hover", ranges[0], ranges[1])
        tw.configure(cursor="hand2" if hit else "xterm")

    def _on_motion(self, tw: tk.Text, event) -> None:
        self._set_hover(tw, self._word_at(tw, event))

    # ---------- mouse handlers ----------

    def _on_text_click(self, tw: tk.Text, event) -> str:
        hit = self._word_at(tw, event)
        if hit:
            # Deferred: entering edit mode replaces this very textbox, so don't do it from
            # inside its own event handler.
            self.chat.after_idle(self.chat.enter_edit_mode, hit[0], hit[1])
        return "break"  # keep Tk's default text selection / focus handling out of it

    def _on_text_right_click(self, tw: tk.Text, event) -> str:
        hit = self._word_at(tw, event)
        if hit:
            self.chat.on_word_play(hit[0], hit[1])
        else:
            self.chat.play_group(self.indices, PLAY_PADDING)
        return "break"

    # ---------- edit mode ----------

    def enter_edit(self, index: int, text: str, offset: int) -> None:
        """Replace the text of bubble `index` with an entry, keeping the rest of the group visible."""
        self._clear_segments()
        pos = self.indices.index(index)
        before, after = self.indices[:pos], self.indices[pos + 1 :]
        row = 0
        if before:
            seg = self._make_text(before, interactive=False)
            seg.grid(row=row, column=0, sticky="ew")
            self._segments.append(seg)
            row += 1

        entry = ctk.CTkEntry(self.text_container, font=FONT_BODY)
        entry.insert(0, text)
        entry.grid(row=row, column=0, sticky="ew", pady=1)
        self._segments.append(entry)
        self.entry = entry
        row += 1

        if after:
            seg = self._make_text(after, interactive=False)
            seg.grid(row=row, column=0, sticky="ew")
            self._segments.append(seg)

        entry.bind("<Return>", lambda e: self.chat.request_commit(index))
        entry.bind("<Escape>", lambda e: self.chat.request_cancel(index))
        entry.bind("<FocusOut>", lambda e: self.chat.request_commit(index))
        entry.focus_set()
        entry.icursor(offset)
        entry.select_clear()
        self._text_sig = None  # the next refresh() must rebuild read mode


class ChatView(tk.Frame):
    """Viewer of transcription bubbles.

    Mouse map:
        speaker header   left-click  play the turn                 double-click  rename
                         right-click play the turn +/- 0.5 s
        word             left-click  edit that bubble, cursor at the word
                         right-click play the word +/- 0.5 s (clamped to the bubble end)
        other text       right-click play the turn +/- 0.5 s

    Word tags: "b<bubble index>_w<word index>", e.g. "b12_w3". Tag N maps to the N-th
    whitespace-separated token of the bubble text and to bubble["words"][N].

    Data contracts (as used from SessionManager):
        bubble:  {"speaker": pyannote id, "start": float, "end": float, "text": str,
                  "words": [{"start", "end", "text"}], "edited": bool}
        speakers: {pyannote id: display name}
    """

    def __init__(
        self,
        parent,
        session_manager: SessionManager | None = None,
        playback_manager: PlaybackManager | None = None,
        on_playback_started=None,
    ):
        """Create the scrollable view. With a session, render it straight away; otherwise the
        view stays empty until attach() is called (MainScreen builds it before a file is open)."""
        super().__init__(parent)
        self.session = session_manager
        self.playback = playback_manager
        self._on_playback_started = on_playback_started
        self._speakers: dict[str, str] = {}
        self._bubble_data: list[dict] = []
        self._bubbles: list[Bubble] = []  # Bubble widgets, top to bottom
        self._bubble_for: dict[int, Bubble] = {}  # transcript bubble index -> widget showing it
        self._edit_mode_index: int | None = None  # transcript bubble being edited
        self._wheel_accum = 0.0

        self._canvas = tk.Canvas(
            self,
            highlightthickness=0,
            width=800,
            height=400,
            bg=self.cget("bg"),
            yscrollincrement=24,
        )
        self._vbar = tk.Scrollbar(self, command=self._canvas.yview)
        self._chat = tk.Frame(self._canvas, bg=self.cget("bg"))
        self._configure_grid()

        # Wheel scrolling and click-outside-commits are window-wide bindings; both check
        # where the pointer is before acting.
        self.bind_all("<MouseWheel>", self._on_wheel, add="+")
        self.bind_all("<Button-4>", self._on_wheel, add="+")
        self.bind_all("<Button-5>", self._on_wheel, add="+")
        self.winfo_toplevel().bind("<Button-1>", self._on_global_click, add="+")
        self._bind_touchpad()

        if self.session is not None:
            self.render_bubbles(self.session.bubbles, self.session.speakers)

    def _configure_grid(self) -> None:
        """Canvas + vertical scrollbar; the bubble column lives in a frame inside the canvas."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._canvas.configure(yscrollcommand=self._vbar.set)
        self._canvas.grid(row=0, column=0, sticky="nsew")
        self._vbar.grid(row=0, column=1, sticky="ns")
        self._chat.columnconfigure(0, weight=1)
        self._window = self._canvas.create_window((0, 0), window=self._chat, anchor="nw")
        self._canvas.bind(
            "<Configure>", lambda e: self._canvas.itemconfigure(self._window, width=e.width)
        )
        self._chat.bind(
            "<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        )

    # ---------- public API ----------

    def attach(self, session_manager: SessionManager, playback_manager: PlaybackManager) -> None:
        """Bind to a loaded session and show it (call again after loading another file)."""
        self.session = session_manager
        self.playback = playback_manager
        self.render_bubbles(self.session.bubbles, self.session.speakers)

    def attach_empty(self) -> None:
        """Clear the current transcript before detaching its session and player."""
        self.clear_bubbles()
        self.session = None
        self.playback = None

    def render_bubbles(self, bubbles: list[dict], speakers: dict[str, str]) -> None:
        """Render bubbles grouped by speaker name.

        Contiguous bubbles whose speaker display name matches form one group, shown as one
        Bubble widget. Widgets whose group and text are unchanged are reused, so a speaker
        rename only rebuilds the groups it touches. Any edit in progress is committed first.
        """
        self._commit_active()
        self._bubble_data = bubbles
        self._speakers = speakers

        groups: list[tuple[str, list[int]]] = []
        for i, b in enumerate(bubbles):
            name = speakers.get(b.get("speaker", ""), b.get("speaker", ""))
            if groups and groups[-1][0] == name:
                groups[-1][1].append(i)
            else:
                groups.append((name, [i]))

        speaker_ids = list(speakers)
        old = {w.key: w for w in self._bubbles}
        self._bubbles = []
        self._bubble_for = {}
        for row, (name, indices) in enumerate(groups):
            widget = old.pop((tuple(indices), name), None)
            if widget is None:
                sid = bubbles[indices[0]].get("speaker", "")
                color_i = speaker_ids.index(sid) if sid in speaker_ids else len(speaker_ids)
                widget = Bubble(
                    self._chat, self, indices, name, SPEAKER_COLORS[color_i % len(SPEAKER_COLORS)]
                )
            else:
                widget.refresh()
            widget.grid(row=row, column=0, sticky="ew", padx=12, pady=4)
            self._bubbles.append(widget)
            for i in indices:
                self._bubble_for[i] = widget
        for stale in old.values():
            stale.destroy()

    def clear_bubbles(self) -> None:
        """Remove every bubble and scroll back to the top."""
        self._commit_active()
        for w in self._bubbles:
            w.destroy()
        self._bubbles = []
        self._bubble_for = {}
        self._bubble_data = []
        self._canvas.yview_moveto(0)

    def add_bubble(self, speaker: str, text: str) -> None:
        """Add a new bubble to the view.

        Not implemented: bubbles come from SessionManager and there is no append API on it that
        this view can call. Add the bubble to the session, then call render_bubbles().
        """
        pass

    def update_speaker_name(self, pyannote_id: str, new_name: str) -> None:
        """Rename a speaker and re-render, merging groups that now share a name."""
        self._rename_speakers([pyannote_id], new_name)

    def rename_speaker_of(self, indices: list[int]) -> None:
        """Ask for a new name for the speaker(s) shown in a Bubble, then rename."""
        ids: list[str] = []
        for i in indices:
            sid = self.get_bubble(i).get("speaker", "")
            if sid not in ids:
                ids.append(sid)
        current = self._speakers.get(ids[0], ids[0])
        new = simpledialog.askstring(
            "Rename speaker", "Speaker name:", initialvalue=current, parent=self
        )
        if new is not None and new.strip() and new.strip() != current:
            self._rename_speakers(ids, new.strip())

    def _rename_speakers(self, ids: list[str], new_name: str) -> None:
        if self.session is None:
            return
        for pid in ids:
            self.session.update_speaker_name(pid, new_name)
        self.session.save()
        self.render_bubbles(self.session.bubbles, self.session.speakers)

    # ---------- data access ----------

    def get_bubble(self, index: int) -> dict:
        """Session bubble `index` (falls back to the data last passed to render_bubbles)."""
        b = self.session.get_bubble(index) if self.session is not None else None
        return b if b else self._bubble_data[index]

    def bubble_text(self, index: int) -> str:
        return self.get_bubble(index).get("text", "")

    # ---------- playback ----------

    def _play(self, start: float, end: float) -> None:
        if self.playback is not None:
            actual_start = max(0.0, start)
            self.playback.play(actual_start, end)
            if self._on_playback_started is not None:
                self._on_playback_started(actual_start)

    def on_bubble_play(self, index: int, padding: float = 0.0) -> None:
        """Play one transcript bubble, optionally with `padding` seconds either side."""
        bubble = self.get_bubble(index)
        self._play(bubble["start"] - padding, bubble["end"] + padding)

    def play_group(self, indices: list[int], padding: float = 0.0) -> None:
        """Play a whole merged Bubble: first bubble's start to last bubble's end."""
        first, last = self.get_bubble(indices[0]), self.get_bubble(indices[-1])
        self._play(first["start"] - padding, last["end"] + padding)

    def on_word_play(self, bubble_index: int, word_index: int) -> None:
        """Play a word with +/-0.5 s of context, not running past the end of its bubble.

        After an edit the text can have more words than bubble["words"]; the extra ones use
        the last known word's timing. A bubble with no word timings plays as a whole.
        """
        bubble = self.get_bubble(bubble_index)
        words = bubble.get("words") or []
        if not words:
            self.on_bubble_play(bubble_index, PLAY_PADDING)
            return
        word = words[min(word_index, len(words) - 1)]
        self._play(word["start"] - PLAY_PADDING, min(bubble["end"], word["end"] + PLAY_PADDING))

    # ---------- editing ----------

    @staticmethod
    def _word_offset(text: str, word_index: int) -> int:
        """Character offset where the word_index-th word of `text` starts."""
        matches = list(WORD_RE.finditer(text))
        if not matches:
            return 0
        return matches[min(word_index, len(matches) - 1)].start()

    def enter_edit_mode(self, index: int, word_index: int) -> None:
        """Replace the text of bubble `index` with an entry, cursor at the clicked word.

        Any other edit in progress is committed first.
        """
        if self._edit_mode_index is not None and self._edit_mode_index != index:
            self._commit_active()
        widget = self._bubble_for.get(index)
        if widget is None:
            return
        offset = self._word_offset(self.bubble_text(index), word_index)
        if self._edit_mode_index == index and widget.entry is not None:
            widget.entry.icursor(offset)  # already editing this one: just move the cursor
            widget.entry.focus_set()
            return
        self._edit_mode_index = index
        widget.enter_edit(index, self.bubble_text(index), offset)

    def request_commit(self, index: int) -> None:
        """Entry event (Return / FocusOut): commit after the event handler has returned."""
        widget = self._bubble_for.get(index)
        if self._edit_mode_index != index or widget is None or widget.entry is None:
            return
        self.after_idle(self.commit_edit, index, widget.entry.get())

    def request_cancel(self, index: int) -> None:
        """Entry event (Escape): cancel after the event handler has returned."""
        self.after_idle(self.cancel_edit, index)

    def commit_edit(self, index: int, new_text: str) -> None:
        """Save the edit, leave edit mode and show the text again with its word tags."""
        if (
            self._edit_mode_index != index
        ):  # already committed/cancelled (e.g. Return then FocusOut)
            return
        self._edit_mode_index = None
        self.on_bubble_edit(index, new_text)  # also re-tags
        widget = self._bubble_for.get(index)
        if widget is not None:
            widget.focus_text()

    def cancel_edit(self, index: int) -> None:
        """Discard the edit and show the original text again."""
        if self._edit_mode_index != index:
            return
        self._edit_mode_index = None
        self._retag_words(index)
        widget = self._bubble_for.get(index)
        if widget is not None:
            widget.focus_text()

    def _commit_active(self) -> None:
        """Commit whatever edit is in progress (no-op if none)."""
        index = self._edit_mode_index
        if index is None:
            return
        widget = self._bubble_for.get(index)
        text = widget.entry.get() if widget is not None and widget.entry is not None else None
        if text is None:
            text = self.bubble_text(index)
        self.commit_edit(index, text)

    def on_bubble_edit(self, index: int, new_text: str) -> None:
        """Store edited text via the session and re-tag the words.

        Empty or unchanged text is ignored (nothing is written, so "edited" stays false).
        Word timestamps are kept as they are.
        """
        new_text = new_text.strip()
        if new_text and new_text != self.bubble_text(index):
            self.session.update_bubble(index, text=new_text)
        self._retag_words(index)

    def _retag_words(self, index: int) -> None:
        """Rebuild the read-mode text of the Bubble showing `index`, re-tagging every word."""
        widget = self._bubble_for.get(index)
        if widget is not None:
            widget.show_text()

    def _on_global_click(self, event) -> None:
        """A click anywhere except in the active entry commits the edit."""
        if self._edit_mode_index is None:
            return
        widget = self._bubble_for.get(self._edit_mode_index)
        if (
            widget is not None
            and widget.entry is not None
            and str(event.widget).startswith(str(widget.entry))
        ):
            return
        self.after_idle(self._commit_active)

    # ---------- scrolling ----------

    def bind_wheel(self, tw: tk.Text) -> None:
        """A tk.Text scrolls itself on the wheel; send it to the chat canvas instead."""
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            tw.bind(seq, lambda e: (self._on_wheel(e), "break")[1])

    def _pointer_inside(self, event) -> bool:
        try:
            w = self.winfo_containing(event.x_root, event.y_root)
        except KeyError, tk.TclError:
            return False
        while w is not None:
            if w == self:
                return True
            w = w.master
        return False

    def _pointer_inside(self, x_root: int, y_root: int) -> bool:
        try:
            w = self.winfo_containing(x_root, y_root)
        except KeyError, tk.TclError:
            return False
        while w is not None:
            if w == self:
                return True
            w = w.master
        return False

    def _on_wheel(self, event) -> None:
        if not self._pointer_inside(event.x_root, event.y_root):
            return
        if event.num == 4:
            units = -3
        elif event.num == 5:
            units = 3
        elif sys.platform == "darwin":
            units = -event.delta
        else:
            # 120 -> 3 units for a mouse wheel; small trackpad deltas add up
            self._wheel_accum += -event.delta / 40
            units = int(self._wheel_accum)
            self._wheel_accum -= units
        if units:
            self._canvas.yview_scroll(units, "units")

    def _bind_touchpad(self) -> None:
        """Tk 9 sends trackpad scrolling as <TouchpadScroll>, not <MouseWheel>."""
        cmd = self.register(self._on_touchpad)
        try:
            self.tk.call("bind", "all", "<TouchpadScroll>", f"+{cmd} %X %Y %D")
        except tk.TclError:
            pass  # Tk 8.6 doesn't know this event; <MouseWheel> covers it there

    def _on_touchpad(self, x_root, y_root, packed) -> None:
        if not self._pointer_inside(int(x_root), int(y_root)):
            return
        _dx, dy = (
            int(float(v))
            for v in self.tk.splitlist(self.tk.call("tk::PreciseScrollDeltas", packed))
        )
        bbox = self._canvas.bbox("all")
        if not dy or not bbox:
            return
        total = bbox[3] - bbox[1]
        if total <= self._canvas.winfo_height():
            return
        # dy is in pixels; move the view by -dy, like Tk's own bindings do
        self._canvas.yview_moveto(self._canvas.yview()[0] - dy / total)


class Scrubber(tk.Frame):
    """Playback controls whose position is driven by PlaybackManager.

    User interaction updates the scrubber immediately. A seek callback is sent only
    after a drag finishes and only if audio was playing when the drag began. When paused,
    dragging simply chooses the next start position, matching the original working app.
    """

    SCRUBBER_HEIGHT = 36
    BUTTON_WIDTH = 38
    STOP_WIDTH = 34
    TIME_LABEL_WIDTH = 96
    SPACING = 8

    WHITE = "#FFFFFF"
    RED = "#e5484d"
    BLACK = "#000000"

    def __init__(
        self,
        parent,
        on_seek,
        *,
        on_play=None,
        on_pause=None,
        on_stop=None,
    ) -> None:
        super().__init__(parent, height=self.SCRUBBER_HEIGHT)
        self.grid_propagate(False)

        self._seek_callback = on_seek
        self._play_callback = on_play
        self._pause_callback = on_pause
        self._stop_callback = on_stop

        self._is_playing = False
        self._dragging = False
        self._was_playing_before_drag = False
        self._total_duration: float | None = None
        self._current_position = 0.0

        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.columnconfigure(2, weight=0, minsize=self.TIME_LABEL_WIDTH)
        self.rowconfigure(0, weight=1)

        self._create_controls()
        self._create_progress_bar()
        self._create_time_label()
        self._refresh()

    def _create_controls(self) -> None:
        controls = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        controls.grid(row=0, column=0, padx=(self.SPACING, self.SPACING), sticky="w")

        self.play_icon = load_icon("play-solid-full.png", ICON_SIZE)
        self.pause_icon = load_icon("pause-solid-full.png", ICON_SIZE)

        self._play_button = ctk.CTkButton(
            controls,
            text="",
            image=self.play_icon,
            width=self.BUTTON_WIDTH,
            height=self.SCRUBBER_HEIGHT - 4,
            command=self._on_play_pause_click,
        )
        self._play_button.pack(side="left")

    def _create_progress_bar(self) -> None:
        self._bar_frame = ctk.CTkFrame(
            self,
            fg_color="transparent",
            corner_radius=0,
            height=self.SCRUBBER_HEIGHT,
        )
        self._bar_frame.grid(row=0, column=1, sticky="nsew", padx=(0, self.SPACING))
        self._bar_frame.columnconfigure(0, weight=1)
        self._bar_frame.rowconfigure(0, weight=1)

        self._bar = ctk.CTkProgressBar(
            self._bar_frame,
            height=3,
            corner_radius=4,
            border_width=0,
            fg_color=self.cget("bg"),
            progress_color=self.WHITE,
        )
        self._bar.set(0)
        self._bar.grid(row=0, column=0, sticky="ew")

        self._playhead = ctk.CTkFrame(
            self._bar_frame,
            width=2,
            height=12,
            corner_radius=1,
            fg_color=self.RED,
        )
        self._playhead.place(relx=0.0, rely=0.5, anchor="center")

        for widget in (self._bar_frame, self._bar, self._playhead):
            widget.bind("<Button-1>", self._on_mouse_down, add="+")
            widget.bind("<B1-Motion>", self._on_mouse_drag, add="+")
            widget.bind("<ButtonRelease-1>", self._on_mouse_up, add="+")

    def _create_time_label(self) -> None:
        self._time_label = ctk.CTkLabel(
            self,
            text="00:00 / 00:00",
            text_color=self.BLACK,
            anchor="e",
        )
        self._time_label.grid(row=0, column=2, sticky="e", padx=(0, self.SPACING))

    def _position_from_event(self, event) -> float | None:
        width = self._bar.winfo_width()
        if not self._total_duration or width <= 1:
            return None
        fraction = (event.x_root - self._bar.winfo_rootx()) / width
        fraction = max(0.0, min(1.0, fraction))
        return fraction * self._total_duration

    def _on_mouse_down(self, event) -> None:
        seconds = self._position_from_event(event)
        if seconds is None:
            return
        self._dragging = True
        self._was_playing_before_drag = self._is_playing
        self._on_seek(seconds, notify=False)

    def _on_mouse_drag(self, event) -> None:
        if not self._dragging:
            return
        seconds = self._position_from_event(event)
        if seconds is not None:
            self._on_seek(seconds, notify=False)

    def _on_mouse_up(self, _event=None) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self._current_position = self._clamp_position(self._current_position)
        self._refresh()

        # While audio is playing, commit the final seek once, after the drag. While paused,
        # leave the selected position here; App.on_play() will use it when playback resumes.
        if self._was_playing_before_drag and self._is_playing:
            self._notify_seek()
        self._was_playing_before_drag = False

    def _on_play_pause_click(self) -> None:
        if self._is_playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        if not self._total_duration:
            return
        if self._current_position >= self._total_duration:
            self._current_position = 0.0
        self.set_playing(True)
        if self._play_callback is not None:
            self._play_callback()

    def pause(self) -> None:
        if not self._is_playing:
            return
        self.set_playing(False)
        if self._pause_callback is not None:
            self._pause_callback()

    def set_playing(self, is_playing: bool) -> None:
        self._is_playing = bool(is_playing)
        self._play_button.configure(image=self.pause_icon if self._is_playing else self.play_icon)

    def set_total_duration(self, duration: float | None) -> None:
        self._total_duration = max(0.0, float(duration or 0.0)) or None
        self._current_position = self._clamp_position(self._current_position)
        self._refresh()

    def get_position(self) -> float:
        return self._current_position

    def get_duration(self) -> float | None:
        return self._total_duration

    def set_position(self, seconds: float) -> None:
        """Compatibility alias for an external clock update; never triggers on_seek."""
        self.update_position(seconds)

    def update_position(self, position: float) -> None:
        """Mirror PlaybackManager's clock without notifying it (prevents feedback loops)."""
        if self._dragging:
            return
        self._current_position = self._clamp_position(float(position))
        self._refresh()

    def _on_seek(self, seconds: float, notify: bool = True) -> None:
        """Update the visual position; optionally notify the application of a user seek."""
        self._current_position = self._clamp_position(float(seconds))
        self._refresh()
        if notify:
            self._notify_seek()

    def _notify_seek(self) -> None:
        if self._seek_callback is not None:
            self._seek_callback(self._current_position)

    def _clamp_position(self, position: float) -> float:
        if self._total_duration is None:
            return 0.0
        return max(0.0, min(self._total_duration, position))

    def _get_time_label_text(self) -> str:
        current = fmt(self._current_position)
        total = fmt(self._total_duration or 0.0)
        return f"{current} / {total}"

    def _refresh(self) -> None:
        duration = self._total_duration
        fraction = self._current_position / duration if duration else 0.0
        fraction = max(0.0, min(1.0, fraction))
        self._bar.set(fraction)
        self._playhead.place(relx=fraction, rely=0.5, anchor="center")
        self._time_label.configure(text=self._get_time_label_text())

    def reset(self) -> None:
        self._dragging = False
        self._was_playing_before_drag = False
        self.set_playing(False)
        self._total_duration = None
        self._current_position = 0.0
        self._refresh()

    def show(self) -> None:
        self.grid(sticky="ew")

    def hide(self) -> None:
        self.grid_remove()
