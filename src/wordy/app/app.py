"""Tk main thread owns widgets and session state; a worker thread decodes/transcribes and reports via a queue. Playback position is read from PlaybackManager into the Scrubber."""

import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from tkinter import filedialog, messagebox
from typing import ClassVar

import customtkinter as ctk

from wordy.app.animation import Tween, curve_for
from wordy.app.export_dialog import ExportDialog
from wordy.app.help_tips import TipManager
from wordy.app.scrolling import (
    bind_precise_scroll,
    pointer_over,
    precise_scroll_dy,
    scroll_canvas_by_pixels,
    widget_at_pointer,
    widget_contains,
)
from wordy.app.settings_window import SettingsWindow
from wordy.app.theme import (
    APP_ICON_ASSET,
    COPY_BUTTON_INSET,
    COPY_BUTTON_SIZE,
    COPY_HEADER_RESERVE,
    ICON_ASSETS,
    ICON_SIZES,
    RADIUS_CARD,
    RADIUS_CONTROL,
    SCROLLBAR_BORDER_SPACING,
    SCROLLBAR_RADIUS,
    SCROLLBAR_WIDTH,
    SCRUBBER_HEIGHT,
    SCRUBBER_PLAYHEAD_RADIUS,
    SCRUBBER_PLAYHEAD_SIZE,
    SCRUBBER_TRACK_HEIGHT,
    SCRUBBER_TRACK_RADIUS,
    SKELETON_BUBBLE_HEIGHT,
    SKELETON_FADE_MS,
    SPEAKER_COLOR,
    STATUS_BAR_PROGRESS_HEIGHT,
    TRANSPORT_BUTTON_SIZE,
    WORDMARK_ASSET,
    WORDMARK_DARK_RECOLOR,
    WORDMARK_SIZE,
    font,
    init_fonts,
    mix_color,
    register_fonts,
    resolve,
    set_text_size,
    theme,
)
from wordy.audio_io import load_audio
from wordy.config import SAMPLE_RATE, asset, pick_device
from wordy.playback import PlaybackManager
from wordy.session import SessionManager
from wordy.settings import SettingsStore
from wordy.utils import cached_photo_icon, fmt, fmt_duration, load_icon, load_image

# Worker stages in execution order, with each stage's share of overall progress
# (the weights sum to 1.0).
STAGE_WEIGHTS = {"decode": 0.05, "transcribe": 0.65, "diarize": 0.30}
STAGE_INDEX = {stage: index for index, stage in enumerate(STAGE_WEIGHTS)}

# One skeleton bubble appears per this many seconds while the worker runs.
SKELETON_INTERVAL_S = 6.0


def stage_milestone(stage: str) -> int:
    """Overall percent covered once `stage` finishes (the bar creeps toward this)."""
    covered = 0.0
    for name, weight in STAGE_WEIGHTS.items():
        covered += weight
        if name == stage:
            break
    return round(100 * covered)


class App(tk.Tk):
    """Owns the session and the real PlaybackManager; UI components use callbacks rather than
    reaching into App."""

    def __init__(
        self,
        force_cpu: bool = False,
        reset_tips: bool = False,
        force_tour: bool = False,
    ) -> None:
        register_fonts()
        super().__init__()
        # Keep a reference: Tk does not own the PhotoImage and it would disappear if collected.
        self._app_icon = tk.PhotoImage(file=str(asset(APP_ICON_ASSET)))
        self.iconphoto(True, self._app_icon)
        self.settings = SettingsStore.load()
        ctk.set_appearance_mode(self.settings.get("appearance_mode"))
        self._apply_theme()
        ctk.AppearanceModeTracker.add(self._apply_theme, self)
        init_fonts(self.settings.get("text_size"))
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
        self._stage_status = {stage: "queued" for stage in STAGE_WEIGHTS}
        self._stage_fraction: dict[str, float] = {}  # 0..1 within the active stage
        self._stage_detail: dict[str, str] = {}  # last detail text reported per stage
        self._active_stage: str | None = None
        self._last_export_dir: str | None = None
        self._time_start: float | None = None
        self._skeleton_next: float | None = None  # monotonic time of the next skeleton bubble
        self._settings_window: SettingsWindow | None = None
        self._transcribe_ack: threading.Event | None = None
        self.tips = TipManager(
            self,
            reset_tips=reset_tips,
            force_tour=force_tour,
        )

        self._build_menu()

        self.no_file_screen = NoFileScreen(self, self.on_open)
        self.main_screen = MainScreen(self, self)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.no_file_screen.grid(row=0, column=0, sticky="nsew")
        self.main_screen.grid(row=0, column=0, sticky="nsew")
        self.main_screen.grid_remove()
        self.current = "nofile"

        self.bind("<space>", self._on_space, add="+")
        self._bind_settings()
        self.protocol("WM_DELETE_WINDOW", self.on_quit)
        self._tick_job = self.after(100, self._tick)
        self.after(300, lambda: self.tips.notify("launch"))

    def _apply_theme(self, _mode_string=None) -> None:
        self.configure(bg=resolve("background"))

    def _bind_settings(self) -> None:
        """Connect settings with live effects to the running app. Settings read directly where
        used need no entry here."""
        self._setting_appliers = {
            "appearance_mode": ctk.set_appearance_mode,
            "text_size": self._apply_text_size,
            "audio_output_device": self._apply_audio_output_device,
        }
        for key, applier in self._setting_appliers.items():
            applier(self.settings.get(key))
            self.settings.subscribe(key, applier)

    def _apply_text_size(self, text_size: str) -> None:
        set_text_size(text_size)
        self.main_screen.chat.refresh_fonts()

    def _apply_audio_output_device(self, device: str) -> None:
        if self.playback is not None:
            self.playback.set_output_device(device)

    def open_settings(self) -> None:
        if self._settings_window is not None and self._settings_window.winfo_exists():
            self._settings_window.lift()
            self._settings_window.focus_force()
            return
        self._settings_window = SettingsWindow(
            self, self.settings, on_close=self._on_settings_closed
        )

    def _on_settings_closed(self) -> None:
        self._settings_window = None

    def _show_main_screen(self) -> None:
        self.no_file_screen.grid_remove()
        self.main_screen.grid()
        self.current = "main"

    def _show_no_file_screen(self) -> None:
        self.main_screen.grid_remove()
        self.no_file_screen.grid()
        self.current = "nofile"

    def _build_menu(self) -> None:
        mod = "Command" if sys.platform == "darwin" else "Control"
        accel = "Cmd" if sys.platform == "darwin" else "Ctrl"
        menubar = tk.Menu(self)
        if sys.platform == "darwin":
            app_menu = tk.Menu(menubar, name="apple")
            menubar.add_cascade(menu=app_menu)
            self.createcommand("tk::mac::ShowPreferences", self.open_settings)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Open File", accelerator=f"{accel}+O", command=self.on_open)
        file_menu.add_command(
            label="Export Transcript…", accelerator=f"{accel}+E", command=self.on_export
        )
        if sys.platform != "darwin":
            file_menu.add_separator()
            label = "Settings..." if sys.platform == "win32" else "Preferences..."
            file_menu.add_command(label=label, accelerator=f"{accel}+,", command=self.open_settings)

        file_menu.add_separator()
        file_menu.add_command(label="Quit", accelerator=f"{accel}+Q", command=self.on_quit)
        menubar.add_cascade(label="File", menu=file_menu)
        self.config(menu=menubar)
        self.bind(f"<{mod}-o>", lambda _event: self.on_open())
        self.bind(f"<{mod}-e>", lambda _event: self.on_export())
        self.bind(f"<{mod}-q>", lambda _event: self.on_quit())
        if sys.platform != "darwin":
            self.bind_all("<Control-comma>", lambda _event: self.open_settings())

    def on_open(self) -> None:
        if self.busy:
            return

        path = filedialog.askopenfilename(
            title="Open Audio or Video File",
            filetypes=[
                ("Audio files", "*.wav *.mp3 *.ogg *.flac"),
                (
                    "Video files",
                    (
                        "*.mp4 *.m4v *.mov *.mkv *.webm *.avi *.wmv *.flv *.mpg *.mpeg *.ts "
                        "*.m2ts *.3gp"
                    ),
                ),
            ],
        )
        if not path:
            return
        self.open_path(path)

    def open_path(self, path: str) -> None:
        if self.busy:
            return
        self.tips.cancel()
        self.tips.performed("file_opened")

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

        self._stage_status = {stage: "queued" for stage in STAGE_WEIGHTS}
        self._stage_fraction = {}
        self._stage_detail = {}
        self._active_stage = None
        stages = {"transcribe": "pending", "diarize": "pending"}
        progress_seconds = 0.0
        partial_words: list[dict] = []
        saved_words: list[dict] = []
        if has_saved_session:
            stages = dict(self.session.stages)
            progress_seconds, partial_words = self.session.get_resume_state()
            saved_words = list(self.session.transcript_words)
            if stages["transcribe"] == "done":
                self._stage_status["transcribe"] = "done"
            if stages["diarize"] == "done":
                self._stage_status["diarize"] = "done"

        self.busy = True
        self._time_start = time.monotonic()
        self.main_screen.status.reset()
        self.main_screen.status.set_busy(True)
        self.main_screen.status.update_status(
            file=path,
            progress=self._stage_progress(),
            step="decode",
            milestone=stage_milestone("decode"),
        )
        self._show_main_screen()

        # Skeleton bubbles appear on a steady cadence while the worker runs.
        self._skeleton_next = time.monotonic() + SKELETON_INTERVAL_S
        self._start_worker(path, stages, progress_seconds, partial_words, saved_words)
        self._schedule_poll()

    def _start_worker(
        self,
        path: str,
        stages: dict[str, str],
        progress_seconds: float,
        partial_words: list[dict],
        saved_words: list[dict],
    ) -> None:
        """Decode and process only unfinished stages off the UI thread; the worker only sends
        queue messages, all widget/session changes happen on the Tk thread."""
        event_queue = self._q
        force_cpu = self.force_cpu or not self.settings.get("gpu_accelerated")
        num_beams = int(self.settings.get("whisper_num_beams"))
        transcribe_ack = threading.Event()
        self._transcribe_ack = transcribe_ack

        def work() -> None:
            try:
                event_queue.put(("stage", "decode", "active"))
                audio = load_audio(path)
                event_queue.put(("stage", "decode", "done"))
                duration = len(audio) / SAMPLE_RATE

                words = saved_words
                if stages["transcribe"] != "done":
                    # Heavy imports are delayed until a transcription is actually needed.
                    from wordy.transcribe import transcribe_words

                    device = pick_device(force_cpu)
                    words, meta = transcribe_words(
                        audio,
                        device,
                        progress_seconds=progress_seconds,
                        partial_words=partial_words,
                        on_stage_status=lambda stage, status: event_queue.put(
                            ("stage", stage, status)
                        ),
                        on_progress=lambda stage, fraction: event_queue.put(
                            ("progress", stage, fraction)
                        ),
                        on_detail=lambda stage, text: event_queue.put(("detail", stage, text)),
                        on_checkpoint=lambda new_words, progress, metadata: event_queue.put(
                            ("checkpoint", new_words, progress, metadata)
                        ),
                        num_beams=num_beams,
                    )
                    event_queue.put(("transcribe_done", words, meta))
                    transcribe_ack.wait()

                result = None
                if stages["diarize"] != "done":
                    from wordy.transcribe import diarize_words

                    device = pick_device(force_cpu)
                    result = diarize_words(
                        audio,
                        device,
                        words,
                        duration,
                        on_stage_status=lambda stage, status: event_queue.put(
                            ("stage", stage, status)
                        ),
                        on_progress=lambda stage, fraction: event_queue.put(
                            ("progress", stage, fraction)
                        ),
                        on_detail=lambda stage, text: event_queue.put(("detail", stage, text)),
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
                if status == "active":
                    self._active_stage = stage
                self.main_screen.status.update_status(
                    progress=self._stage_progress(),
                    step=stage,
                    milestone=stage_milestone(stage),
                    detail=(self._stage_detail.get(stage) or "") if status == "active" else "",
                )
            elif kind == "progress":
                stage, fraction = message[1], message[2]
                self._stage_fraction[stage] = fraction
                self.main_screen.status.update_status(progress=self._stage_progress())
            elif kind == "detail":
                stage, text = message[1], message[2]
                self._stage_detail[stage] = text
                if stage == self._active_stage:
                    self.main_screen.status.update_status(detail=text)
            elif kind == "checkpoint":
                new_words, progress_seconds, metadata = message[1], message[2], message[3]
                if self.session is not None:
                    self.session.save_checkpoint(new_words, progress_seconds, metadata)
            elif kind == "transcribe_done":
                words, metadata = message[1], message[2]
                try:
                    if self.session is not None:
                        self.session.save_transcript(words, metadata)
                finally:
                    ack = self._transcribe_ack
                    self._transcribe_ack = None
                    if ack is not None:
                        ack.set()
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
            self.playback = PlaybackManager(
                audio, SAMPLE_RATE, self.settings.get("audio_output_device")
            )
            if result is not None:
                session.save_final(
                    result["bubbles"], result["speakers"], duration=self.playback.duration
                )
            else:
                session.save_final(duration=self.playback.duration)

            self.main_screen.chat.attach(session)
            self.main_screen.scrubber.set_total_duration(self.playback.duration)
            self.main_screen.scrubber.update_position(0.0)
            self.main_screen.scrubber.set_playing(False)

            self.main_screen.status.set_complete()
            self.main_screen.status.update_status(file=session.source_path)
            self.busy = False
            self._skeleton_next = None
            self.tips.notify("transcript_ready")
        except Exception:
            self._handle_worker_error(traceback.format_exc())

    def _handle_worker_error(self, error_text: str) -> None:
        self.busy = False
        self._skeleton_next = None
        if self._transcribe_ack is not None:
            self._transcribe_ack.set()
            self._transcribe_ack = None
        if self.playback is not None:
            try:
                self.playback.stop()
            except Exception:
                pass

        self._commit_all_edits()
        self.main_screen.chat.attach_empty()
        self.playback = None
        self.session = None
        self.main_screen.scrubber.reset()
        self.main_screen.status.set_error(error_text)
        self._show_no_file_screen()
        self.tips.cancel()
        messagebox.showerror("Processing failed", error_text)

    def _on_space(self, _event=None) -> str | None:
        if self.playback is None or self.main_screen.chat.is_editing():
            return None
        self.main_screen.scrubber.toggle_playback()
        return "break"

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
        self.tips.performed("playback_started")

    def on_pause(self) -> None:
        if self.playback is None:
            return

        self.playback.stop()
        position = self.playback.position()
        self.main_screen.scrubber.set_playing(False)
        self.main_screen.scrubber.update_position(position)

    def on_scrubber_seek(self, seconds: float) -> None:
        """Restart audio at the selected position if playing; otherwise move the paused playhead
        without starting playback."""
        if self.playback is None:
            return
        if self.playback.is_playing:
            self.playback.play(seconds)
        else:
            self.playback.seek(seconds)
        self.tips.performed("timeline_seeked")
        self.main_screen.chat.scroll_to_time(seconds)

    def play_range(self, start: float, end: float) -> None:
        """Play a transcript range and move the scrubber's playhead to its actual start."""
        if self.playback is None:
            return
        applied = self.playback.play(start, end)
        scrubber = self.main_screen.scrubber
        scrubber.animate_position(self.playback.position() if applied is None else applied)
        scrubber.set_playing(self.playback.is_playing)

    def _tick(self) -> None:
        """Mirror PlaybackManager's real position into the scrubber display, and grow the
        skeleton transcript while the worker runs."""
        self._tick_job = None
        if self._closing:
            return

        if self.busy and self._skeleton_next is not None:
            now = time.monotonic()
            while now >= self._skeleton_next:
                self.main_screen.chat.append_skeleton_bubble()
                self._skeleton_next += SKELETON_INTERVAL_S

        if self.playback is not None:
            try:
                position = self.playback.position()
                is_playing = bool(self.playback.is_playing)
                self.main_screen.scrubber.update_position(position)
                self.main_screen.scrubber.set_playing(is_playing)
            except Exception:
                # Do not let a transient player error kill the Tk refresh loop.
                traceback.print_exc()

        # Nothing is in motion when the worker is idle and playback is paused: a slow tick
        # keeps the loop alive (playback state changes reach the UI directly) without
        # waking the CPU ten times a second.
        active = self.busy or (self.playback is not None and self.playback.is_playing)
        self._tick_job = self.after(100 if active else 500, self._tick)

    def _commit_all_edits(self) -> None:
        """Commit any in-progress text or speaker edit in the chat view."""
        self.main_screen.chat._commit_active()

    def on_export(self) -> None:
        """Open the export wizard for the current transcript."""
        if not self.session or not self.session.bubbles:
            messagebox.showerror("Export failed", "Nothing to export yet.")
            return

        self._commit_all_edits()
        ExportDialog(
            self,
            self.session,
            self.settings,
            initial_dir=self._last_export_dir or os.path.dirname(self.session.source_path),
            on_exported=self._remember_export,
        )

    def _remember_export(self, export_path: str) -> None:
        self._last_export_dir = os.path.dirname(export_path) or "."

    def _drain_worker_checkpoints(self) -> None:
        """Persist any completed checkpoints still sitting in the worker queue on quit."""
        while True:
            try:
                message = self._q.get_nowait()
            except queue.Empty:
                return
            kind = message[0]
            if self.session is None:
                continue
            if kind == "checkpoint":
                self.session.save_checkpoint(message[1], message[2], message[3])
            elif kind == "transcribe_done":
                self.session.save_transcript(message[1], message[2])

    def on_quit(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._commit_all_edits()
        self._drain_worker_checkpoints()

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
        if self._transcribe_ack is not None:
            self._transcribe_ack.set()
            self._transcribe_ack = None
        self.tips.close()
        ctk.AppearanceModeTracker.remove(self._apply_theme)
        self.destroy()


class NoFileScreen(ctk.CTkFrame):
    def __init__(self, parent, open_callback) -> None:
        super().__init__(parent, fg_color=theme("background"), corner_radius=0)
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(expand=True)

        self.wordmark = ctk.CTkLabel(
            content,
            text="",
            image=load_image(WORDMARK_ASSET, WORDMARK_SIZE, dark_recolor=WORDMARK_DARK_RECOLOR),
            fg_color="transparent",
        )
        self.wordmark.pack(pady=(0, 4))

        ctk.CTkLabel(
            content,
            text="User-friendly transcription locally.",
            font=font("tagline"),
            text_color=theme("secondary"),
        ).pack(pady=(0, 32))

        button_label = "Open file"
        button_font = font("ui_strong")

        self.landing_button = ctk.CTkButton(
            content,
            text=button_label,
            command=open_callback,
            compound="left",
            font=button_font,
            width=0,
            height=0,
            fg_color=theme("primary"),
            hover_color=theme("secondary"),
            text_color=theme("background"),
        )
        self.landing_button.pack(ipadx=14, ipady=8)
        self.landing_button.configure(corner_radius=RADIUS_CONTROL)

        shortcut = ctk.CTkFrame(content, fg_color="transparent")
        shortcut.pack(pady=(8, 0))
        hint_color = theme("shortcut_hint")
        if sys.platform == "darwin":
            ctk.CTkLabel(
                shortcut,
                text="",
                image=load_icon(ICON_ASSETS["command"], ICON_SIZES["shortcut"], hint_color),
                fg_color="transparent",
            ).pack(side="left")
            ctk.CTkLabel(
                shortcut,
                text="+ O",
                font=font("meta"),
                text_color=hint_color,
            ).pack(side="left", padx=(4, 0))
        else:
            ctk.CTkLabel(
                shortcut,
                text="ctrl + O",
                font=font("meta"),
                text_color=hint_color,
            ).pack()


class MainScreen(ctk.CTkFrame):
    def __init__(self, parent, app: App) -> None:
        super().__init__(parent, fg_color=theme("background"), corner_radius=0)
        self.status = StatusBar(self)
        self.chat = ChatView(
            self,
            on_play_range=app.play_range,
            settings=app.settings,
            on_tip_action=app.tips.performed,
        )
        self.scrubber = Scrubber(
            self,
            on_seek=app.on_scrubber_seek,
            on_play=app.on_play,
            on_pause=app.on_pause,
            settings=app.settings,
        )

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.status.grid(row=0, column=0, sticky="ew")
        self.chat.grid(row=1, column=0, sticky="nsew")
        self.scrubber.grid(row=2, column=0, sticky="ew")


class StatusBar(ctk.CTkFrame):
    """Three-column status bar. update_status() changes only provided fields. While busy, the
    bar creeps between real progress reports, the step label shows friendly stage names with
    live detail, and the elapsed column shows how long the current run has taken."""

    TOTAL_STAGES = len(STAGE_WEIGHTS)  # decode, transcribe, diarize

    # Cell widths in logical px (customtkinter applies DPI scaling itself)
    FILE_COL_WIDTH = 200
    STEP_COL_WIDTH = 170
    STAGE_COL_WIDTH = 44
    PERCENT_WIDTH = 44
    ELAPSED_WIDTH = 90
    TEXT_PAD = 6  # slack so truncated text never touches the cell edge

    PROGRESS_COLOR = theme("progress")
    ERROR_COLOR = theme("primary")
    TRACK_COLOR = theme("surface")  # (light mode, dark mode)

    STAGE_LABELS: ClassVar[dict[str, str]] = {
        "decode": "Decoding audio",
        "transcribe": "Transcribing",
        "diarize": "Identifying speakers",
        "complete": "Done",
    }

    TICK_MS = 100  # animation and elapsed-time refresh cadence while busy
    # The displayed bar eases toward this fraction of the distance to the stage milestone, so
    # long silent stretches still feel alive without ever faking a finished stage.
    CREEP_TIME_CONSTANT = 20.0  # seconds
    CREEP_SHARE = 0.35

    _current_file: str | None
    _current_progress: float
    _current_step: str
    _current_stage_index: int
    _is_error: bool
    _error_message: str | None
    _started_at: float | None

    def __init__(self, parent):
        super().__init__(parent, corner_radius=0, fg_color=theme("background"))
        self._reset_state()
        self._create_widgets()
        self._refresh()

    def _reset_state(self) -> None:
        self._current_file = None
        self._current_progress = 0
        self._current_step = ""
        self._current_stage_index = 0
        self._current_detail = ""
        self._current_milestone = 100.0
        self._display_progress = 0.0
        self._elapsed_text: str | None = None
        self._is_error = False
        self._error_message = None
        self._started_at = None
        self._busy = False
        self._ticker_job: str | None = None

        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.columnconfigure(2, weight=0)

    def _create_widgets(self) -> None:
        self._file_label = ctk.CTkLabel(
            self,
            text="",
            width=self.FILE_COL_WIDTH,
            anchor="w",
            font=font("meta"),
            text_color=theme("text"),
        )
        self._file_label.grid(row=0, column=0, sticky="w", padx=(12, 8), pady=6)

        middle = ctk.CTkFrame(self, fg_color="transparent")
        middle.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        middle.columnconfigure(0, weight=1)
        self._bar = ctk.CTkProgressBar(
            middle,
            height=STATUS_BAR_PROGRESS_HEIGHT,
            corner_radius=SCRUBBER_TRACK_RADIUS,
            progress_color=self.PROGRESS_COLOR,
            fg_color=self.TRACK_COLOR,
        )
        self._bar.grid(row=0, column=0, sticky="ew")
        self._percent_label = ctk.CTkLabel(
            middle,
            text="",
            width=self.PERCENT_WIDTH,
            anchor="e",
            font=font("meta"),
            text_color=theme("text"),
        )
        self._percent_label.grid(row=0, column=1, padx=(8, 0))
        self._elapsed_label = ctk.CTkLabel(
            middle,
            text="",
            width=self.ELAPSED_WIDTH,
            anchor="w",
            font=font("meta"),
            text_color=theme("secondary"),
        )
        self._elapsed_label.grid(row=0, column=2, padx=(4, 0))

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=2, sticky="e", padx=(8, 12), pady=6)
        self._step_label = ctk.CTkLabel(
            right,
            text="",
            width=self.STEP_COL_WIDTH,
            anchor="e",
            font=font("meta"),
            text_color=theme("text"),
        )
        self._step_label.grid(row=0, column=0)
        self._stage_label = ctk.CTkLabel(
            right,
            text="",
            width=self.STAGE_COL_WIDTH,
            anchor="w",
            font=font("meta"),
            text_color=theme("secondary"),
        )
        self._stage_label.grid(row=0, column=1, padx=(4, 0))
        self._default_text_color = theme("text")

    def update_status(
        self, *, file=None, progress=None, step=None, detail=None, milestone=None, error=None
    ):
        """Batch update; only the provided fields change. An empty string clears the detail.
        The elapsed column is derived while busy, so no explicit duration is accepted."""
        if self._started_at is None:
            self._started_at = time.monotonic()

        if file is not None:
            self._current_file = file

        if step is not None and step != self._current_step:
            self._current_step = step
            self._current_stage_index = self._get_stage_index(step)

        if detail is not None:
            self._current_detail = detail

        if milestone is not None:
            self._current_milestone = float(milestone)

        if progress is not None:
            self._current_progress = max(0, min(100, progress))
            self._display_progress = max(self._display_progress, self._current_progress)

        if error is not None:
            self._is_error = True
            self._error_message = error

        self._refresh()

    def set_busy(self, busy: bool) -> None:
        """Run the animation/elapsed ticker while worker stages are in progress."""
        was_busy = self._busy
        self._busy = busy
        if busy and not was_busy:
            self._schedule_ticker()
        elif not busy and was_busy:
            self._cancel_ticker()
            self._display_progress = self._current_progress
            self._update_progress_display()
            self._update_elapsed_display()

    def _schedule_ticker(self) -> None:
        if self._ticker_job is None:
            self._ticker_job = self.after(self.TICK_MS, self._on_ticker)

    def _cancel_ticker(self) -> None:
        job, self._ticker_job = self._ticker_job, None
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass

    def _on_ticker(self) -> None:
        self._ticker_job = None
        if not self._busy:
            return
        try:
            if not self.winfo_exists():
                return
            self._update_display_progress()
            self._update_elapsed_display()
        except tk.TclError:
            return
        self._schedule_ticker()

    def _update_display_progress(self) -> None:
        """Ease the displayed bar toward the stage milestone. The real progress is a floor and
        the milestone a ceiling, so the bar never fakes finishing a stage early."""
        actual = self._current_progress
        if actual >= 100:
            display = actual
        else:
            milestone = max(self._current_milestone, actual)
            cap = actual + self.CREEP_SHARE * (milestone - actual)
            dt = self.TICK_MS / 1000.0
            eased = self._display_progress + (cap - self._display_progress) * (
                dt / self.CREEP_TIME_CONSTANT
            )
            display = min(cap, max(actual, eased))
        # Always advance the state; only skip the redraw when the move is subpixel.
        if abs(display - self._display_progress) >= 0.01:
            self._bar.set(display / 100)
        self._display_progress = display

    def set_error(self, message: str) -> None:
        self.set_busy(False)
        self.update_status(error=message)

    def set_complete(self) -> None:
        self._current_step = "complete"
        self._current_detail = ""
        self._current_progress = 100
        self._display_progress = 100
        self._current_stage_index = self.TOTAL_STAGES - 1
        self.set_busy(False)
        self._refresh()

    def reset(self) -> None:
        self._cancel_ticker()
        self._reset_state()
        self._refresh()

    def _get_stage_index(self, step: str) -> int:
        """Map a step name to 0/1/2, accepting "decode"/"decoding" forms; unknown names keep the
        current index."""
        return STAGE_INDEX.get(step.lower(), self._current_stage_index)

    def _truncate_path(self, path: str) -> str:
        """Fit path into the file cell by cutting the middle; the extension survives."""
        if not path:
            return ""
        max_px = self.FILE_COL_WIDTH - self.TEXT_PAD
        if font("meta").measure(path) <= max_px:
            return path
        stem, ext = os.path.splitext(path)
        for keep in range(len(stem) - 1, -1, -1):  # how many stem chars to keep
            head = (keep + 1) // 2
            tail = keep - head
            candidate = stem[:head] + "..." + (stem[-tail:] if tail else "") + ext
            if font("meta").measure(candidate) <= max_px:
                return candidate
        return "..." + ext

    def _truncate_end(self, text: str, max_px: int) -> str:
        if font("meta").measure(text) <= max_px:
            return text
        for n in range(len(text) - 1, -1, -1):
            candidate = text[:n].rstrip() + "..."
            if font("meta").measure(candidate) <= max_px:
                return candidate
        return "..."

    def _refresh(self) -> None:
        self._update_file_display()
        self._update_progress_display()
        self._update_progress_bar_color()
        self._update_elapsed_display()
        self._update_step_display()

    def _update_file_display(self) -> None:
        self._file_label.configure(text=self._truncate_path(self._current_file or ""))

    def _update_progress_display(self) -> None:
        self._bar.set(self._display_progress / 100)
        self._percent_label.configure(text=f"{int(self._current_progress)}%")

    def _update_progress_bar_color(self) -> None:
        color = self.ERROR_COLOR if self._is_error else self.PROGRESS_COLOR
        self._bar.configure(progress_color=color)

    def _update_elapsed_display(self) -> None:
        if self._is_error:
            text = ""
        elif self._busy:
            elapsed = time.monotonic() - (self._started_at or time.monotonic())
            text = f"{fmt_duration(elapsed)} elapsed"
        else:
            text = ""
        if text != self._elapsed_text:
            self._elapsed_text = text
            self._elapsed_label.configure(text=text)

    def _update_step_display(self) -> None:
        if self._is_error:
            text = self._truncate_end(
                f"error: {self._error_message}", self.STEP_COL_WIDTH - self.TEXT_PAD
            )
            color = self.ERROR_COLOR
        else:
            label = self.STAGE_LABELS.get(self._current_step, self._current_step)
            if self._busy and self._current_detail:
                label = f"{label} · {self._current_detail}" if label else self._current_detail
            text = self._truncate_end(label, self.STEP_COL_WIDTH - self.TEXT_PAD)
            color = self._default_text_color
        self._step_label.configure(text=text, text_color=color)

        if self._current_step:
            indicator = f"({self._current_stage_index + 1}/{self.TOTAL_STAGES})"
        else:
            indicator = ""
        self._stage_label.configure(text=indicator)


# Right-click is <Button-3> on all platforms with Tk 8.7+; macOS also needs Ctrl+click.
if sys.platform == "darwin":
    RIGHT_CLICK_EVENTS = ("<Button-3>", "<Control-Button-1>")
else:
    RIGHT_CLICK_EVENTS = ("<Button-3>",)

WORD_RE = re.compile(r"\S+")  # one match == one word of a bubble's text


class Bubble(ctk.CTkFrame):
    """One speaker turn: header (any click renames the speaker) plus merged bubble text. Both the
    speaker name and the transcript are edited in place in the same tk.Text widget so styling and
    layout never change."""

    BODY_BG = theme("surface")

    # Fonts and copy icons are identical for every bubble, so they are created once and
    # shared (a long transcript would otherwise create thousands of Tcl font and image
    # objects). _shared_fonts is keyed by the widget scaling it was built for.
    _shared_fonts: ClassVar[tuple[tkfont.Font, tkfont.Font, tkfont.Font] | None] = None
    _shared_fonts_scale: ClassVar[float | None] = None

    @classmethod
    def _ensure_fonts(cls, scale: float) -> tuple[tkfont.Font, tkfont.Font, tkfont.Font]:
        """Shared body/speaker/meta fonts for the given widget scaling, built on first use."""
        if cls._shared_fonts is None or cls._shared_fonts_scale != scale:
            body_font = font("body")
            speaker_font = font("speaker")
            meta_font = font("meta")
            cls._shared_fonts = (
                tkfont.Font(
                    family=body_font.cget("family"), size=-round(body_font.cget("size") * scale)
                ),
                tkfont.Font(
                    family=speaker_font.cget("family"),
                    size=-round(speaker_font.cget("size") * scale),
                    weight=speaker_font.cget("weight"),
                ),
                tkfont.Font(
                    family=meta_font.cget("family"),
                    size=-round(meta_font.cget("size") * scale),
                    weight=meta_font.cget("weight"),
                ),
            )
            cls._shared_fonts_scale = scale
        return cls._shared_fonts

    def __init__(
        self,
        parent,
        chat: ChatView,
        indices: list[int],
        speaker_name: str,
        *,
        left: bool = True,
    ):
        super().__init__(parent, corner_radius=0, fg_color="transparent")
        self.chat = chat
        self.indices = list(indices)
        self.speaker_name = speaker_name
        # Lets ChatView reuse unchanged widgets, including when a bubble changes lane.
        self.key = (tuple(self.indices), self.speaker_name, left)
        self.edit_widget: tk.Text | None = None  # same as _text while text is being edited
        self._text: tk.Text | None = None
        self._editing_index: int | None = None
        self._editing_speaker = False
        self._speaker_hover = False
        self._bubble_hover = False
        self._copy_visible = False
        self._copy_hovered = False
        self._span_marks: dict[int, tuple[str, str]] = {}  # bubble index -> start/end mark names
        # Bubble index -> (start, end) char offsets within this widget's text. Word hits are
        # resolved arithmetically from these, so no per-word Tcl tags are needed.
        self._span_offsets: dict[int, tuple[int, int]] = {}
        # The exact content _fill last inserted; Tk "line.char" indices are resolved against it.
        self._widget_text = ""
        self._text_sig: tuple | None = None  # texts last rendered; None forces a rebuild
        # tk.Text does no DPI scaling of its own, so scale its font to match the CTk widgets.
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        self._text_font, self._speaker_font, self._meta_font = Bubble._ensure_fonts(scale)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        # Transparent wrapper supplies an invisible click target larger than the painted bubble.
        self.body = ctk.CTkFrame(self, corner_radius=RADIUS_CARD, fg_color=self.BODY_BG)
        self.body.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=(12, 6) if left else (6, 12),
            pady=4,
        )
        self.body.columnconfigure(0, weight=1)

        self.speaker_label = tk.Text(
            self.body,
            width=1,
            height=1,
            wrap="none",
            font=self._speaker_font,
            borderwidth=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            cursor="arrow",
            insertwidth=0,
        )
        self._apply_speaker_theme()
        self.speaker_label.grid(
            row=0, column=0, sticky="ew", padx=(12, COPY_HEADER_RESERVE), pady=(8, 0)
        )
        self.speaker_label.bind("<Button-1>", self._on_speaker_click)
        for seq in RIGHT_CLICK_EVENTS:
            self.speaker_label.bind(seq, self._on_speaker_right_click)
        self.speaker_label.bind("<Motion>", self._on_speaker_motion)
        self.speaker_label.bind("<Leave>", self._on_speaker_leave)
        self.speaker_label.bind("<Return>", self._on_speaker_return)
        self.speaker_label.bind("<KP_Enter>", self._on_speaker_return)
        self.speaker_label.bind("<Escape>", self._on_speaker_escape)
        self.speaker_label.bind("<FocusOut>", self._on_speaker_focus_out)
        self.chat.bind_wheel(self.speaker_label)

        self.text_container = ctk.CTkFrame(self.body, fg_color="transparent", corner_radius=0)
        self.text_container.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 10))
        self.text_container.columnconfigure(0, weight=1)

        self._reload_copy_icons()
        self.copy_button = tk.Label(
            self.body,
            image=self._copy_icon,
            width=COPY_BUTTON_SIZE,
            height=COPY_BUTTON_SIZE,
            bd=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            bg=resolve("surface"),
            cursor="hand2",
        )
        self.copy_button.bind("<Button-1>", self._on_copy_click)
        self.copy_button.bind("<Enter>", self._on_copy_enter, add="+")
        self.copy_button.bind("<Enter>", self._on_bubble_enter, add="+")
        self.copy_button.bind("<Leave>", self._on_copy_leave, add="+")
        self.copy_button.bind("<Leave>", self._on_bubble_leave, add="+")

        for widget in (self, self.body, self.text_container):
            widget.bind("<Enter>", self._on_bubble_enter)
            widget.bind("<Leave>", self._on_bubble_leave)
            for seq in RIGHT_CLICK_EVENTS:
                widget.bind(seq, self._on_bubble_right_click)
        self.speaker_label.bind("<Enter>", self._on_bubble_enter, add="+")
        self.speaker_label.bind("<Leave>", self._on_bubble_leave, add="+")

        self.refresh()

    def _body_bg(self) -> str:
        return resolve("surface_hover") if self._bubble_hover else resolve("surface")

    def _on_bubble_enter(self, _event=None) -> None:
        self._refresh_bubble_hover()

    def _on_bubble_leave(self, _event=None) -> None:
        self.after_idle(self._refresh_bubble_hover)

    def _refresh_bubble_hover(self) -> None:
        try:
            if not self.winfo_exists():
                return
            x_root, y_root = self.winfo_pointerxy()
        except tk.TclError:
            return
        target = widget_at_pointer(self, x_root, y_root)
        inside = target is not None and widget_contains(self, target)
        editing = self.edit_widget is not None or self._editing_speaker
        self._set_copy_visible(inside and not editing)
        if not inside or editing:
            self._set_bubble_hover(False)
            return
        if target is self.speaker_label:
            self._set_bubble_hover(False)
            return
        if target is self._text:
            hit = self._word_at_xy(
                target, x_root - target.winfo_rootx(), y_root - target.winfo_rooty()
            )
            self._set_bubble_hover(hit is None)
            return
        self._set_bubble_hover(True)

    def _copyable_text(self) -> str:
        return " ".join(self.chat.bubble_text(index) for index in self.indices)

    def _set_copy_visible(self, visible: bool) -> None:
        visible = visible and bool(self._copyable_text())
        if visible == self._copy_visible:
            return
        self._copy_visible = visible
        if visible:
            self.copy_button.place(
                relx=1.0,
                x=-COPY_BUTTON_INSET,
                y=COPY_BUTTON_INSET,
                anchor="ne",
            )
            self.copy_button.lift()
            self._apply_copy_button_theme()
        else:
            self._copy_hovered = False
            self.copy_button.place_forget()

    def _reload_copy_icons(self) -> None:
        compact = ICON_SIZES["compact"]
        # Cached: one shared PhotoImage per (icon, size, color) instead of two per bubble.
        self._copy_icon = cached_photo_icon(ICON_ASSETS["copy"], compact, resolve("secondary"))
        self._copy_hover_icon = cached_photo_icon(ICON_ASSETS["copy"], compact, resolve("primary"))

    def _apply_copy_button_theme(self) -> None:
        self.copy_button.configure(
            image=self._copy_hover_icon if self._copy_hovered else self._copy_icon,
            bg=resolve("control_hover") if self._copy_hovered else self._body_bg(),
        )

    def _on_copy_enter(self, _event=None) -> None:
        self._copy_hovered = True
        self._apply_copy_button_theme()

    def _on_copy_leave(self, _event=None) -> None:
        self._copy_hovered = False
        self._apply_copy_button_theme()

    def _on_copy_click(self, _event=None) -> str:
        self.copy_text()
        return "break"

    def copy_text(self) -> None:
        text = self._copyable_text()
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update_idletasks()

    def _set_bubble_hover(self, hover: bool) -> None:
        if hover == self._bubble_hover:
            return
        self._bubble_hover = hover
        self._apply_bubble_theme()

    def _apply_bubble_theme(self) -> None:
        self.body.configure(fg_color=self._body_bg())
        self._apply_speaker_theme()
        if hasattr(self, "copy_button"):
            self._apply_copy_button_theme()
        if self._text is not None:
            self._apply_text_theme(self._text)

    def _on_bubble_right_click(self, _event=None) -> str:
        if self.edit_widget is None and not self._editing_speaker:
            self.chat.play_group(self.indices, self.chat.playback_padding())
        return "break"

    def _speaker_accent(self) -> str:
        return resolve(SPEAKER_COLOR)

    def _apply_speaker_theme(self) -> None:
        accent = self._speaker_accent()
        background = self._body_bg()
        self.speaker_label.configure(
            fg=accent,
            bg=background,
            insertbackground=accent,
            selectbackground=resolve("selection_bg"),
            selectforeground=resolve("selection_fg"),
        )
        self.speaker_label.tag_configure("speaker_hover", foreground=resolve("speaker_hover"))
        self.speaker_label.tag_configure(
            "speaker_meta", font=self._meta_font, foreground=resolve("secondary")
        )

    def _speaker_name_end(self) -> str:
        return f"1.0 + {len(self.speaker_name)}c"

    def _set_speaker_hover(self, hover: bool) -> None:
        if hover == self._speaker_hover:
            return
        self._speaker_hover = hover
        tw = self.speaker_label
        if hover:
            tw.tag_add("speaker_hover", "1.0", self._speaker_name_end())
            tw.configure(cursor="hand2")
        else:
            tw.tag_remove("speaker_hover", "1.0", "end")
            if not self._editing_speaker:
                tw.configure(cursor="arrow")

    def _over_speaker_name(self, event) -> bool:
        if self._editing_speaker:
            return False
        idx = self.speaker_label.index(f"@{event.x},{event.y}")
        return self.speaker_label.compare(idx, "<", self._speaker_name_end())

    def _on_speaker_motion(self, event) -> None:
        if self._editing_speaker:
            if self._speaker_hover:
                self._set_speaker_hover(False)
            return
        self._set_speaker_hover(self._over_speaker_name(event))

    def _on_speaker_leave(self, _event=None) -> None:
        if not self._editing_speaker:
            self._set_speaker_hover(False)

    def _on_speaker_click(self, _event=None) -> str | None:
        if self._editing_speaker:
            return None  # edit mode: let Tk place the caret / select text normally
        self.chat.enter_speaker_edit(self.indices)
        return "break"  # keep the window-wide click handler from committing this new edit

    def _on_speaker_right_click(self, _event=None) -> str:
        if not self._editing_speaker:
            self.chat.enter_speaker_edit(self.indices)
        return "break"

    def _on_speaker_return(self, _event=None) -> str:
        if self._editing_speaker:
            self.chat.request_speaker_commit()
        return "break"

    def _on_speaker_escape(self, _event=None) -> str:
        if self._editing_speaker:
            self.chat.request_speaker_cancel()
        return "break"

    def _on_speaker_focus_out(self, _event=None) -> None:
        if self._editing_speaker:
            self.chat.request_speaker_commit()

    def _render_speaker(self) -> None:
        first = self.chat.get_bubble(self.indices[0])
        last = self.chat.get_bubble(self.indices[-1])
        tw = self.speaker_label
        tw.tag_remove("speaker_hover", "1.0", "end")
        tw.tag_remove("sel", "1.0", "end")
        tw.configure(state="normal")
        tw.delete("1.0", "end")
        tw.insert("1.0", self.speaker_name)
        tw.insert("end", f"   {fmt(first['start'])} - {fmt(last['end'])}", "speaker_meta")
        tw.configure(state="disabled", insertwidth=0, cursor="arrow")

    def enter_speaker_edit(self) -> None:
        """Turn the speaker header's tk.Text into an editor in place."""
        if self._editing_speaker:
            self.speaker_label.focus_set()
            return
        self._editing_speaker = True
        self._set_copy_visible(False)
        self._set_speaker_hover(False)
        tw = self.speaker_label
        tw.configure(state="normal")
        tw.delete("1.0", "end")
        tw.insert("1.0", self.speaker_name)
        tw.tag_remove("sel", "1.0", "end")
        tw.configure(insertwidth=2, cursor="xterm")
        tw.focus_set()
        tw.tag_add("sel", "1.0", "end-1c")
        tw.mark_set("insert", "end-1c")

    def edited_speaker_name(self) -> str:
        if not self._editing_speaker:
            return self.speaker_name
        return self.speaker_label.get("1.0", "end-1c")

    def leave_speaker_edit(self) -> None:
        """Leave in-place speaker editing and restore the header."""
        if not self._editing_speaker:
            return
        self._editing_speaker = False
        self._render_speaker()
        self.after_idle(self._refresh_bubble_hover)

    def refresh(self) -> None:
        if not self._editing_speaker:
            self._render_speaker()
        if self._text_sig != self._current_sig():
            self.show_text()

    def _current_sig(self) -> tuple:
        return tuple(self.chat.bubble_text(i) for i in self.indices)

    def show_text(self) -> None:
        tw = self._text
        if tw is None:
            tw = self._make_text()
            self._text = tw
            tw.grid(row=0, column=0, sticky="ew")
        self._leave_edit_mode(tw)
        self._fill(tw, self.indices)
        self._text_sig = self._current_sig()

    def _leave_edit_mode(self, tw: tk.Text) -> None:
        self.edit_widget = None
        self._editing_index = None
        tw._wordy_hover = None
        tw.tag_remove("hover", "1.0", "end")
        tw.configure(state="disabled", insertwidth=0, cursor="xterm")
        self.after_idle(self._refresh_bubble_hover)

    def set_speaker_name(self, name: str) -> None:
        """Rename the speaker shown in this bubble without rebuilding the widget."""
        if name == self.speaker_name:
            return
        self.speaker_name = name
        self.key = (self.key[0], name, self.key[2])
        if not self._editing_speaker:
            self._render_speaker()

    def refresh_font(self) -> None:
        """Update the shared tk.Text fonts and body row height after global font size changes.
        The fonts are shared by every bubble, so they are only reconfigured when the theme
        parameters actually changed; every text widget reflows at once when they are."""
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        text_font, speaker_font, meta_font = Bubble._ensure_fonts(scale)
        for shared, role in (
            (text_font, "body"),
            (speaker_font, "speaker"),
            (meta_font, "meta"),
        ):
            role_font = font(role)
            desired = (
                role_font.cget("family"),
                -round(role_font.cget("size") * scale),
                role_font.cget("weight"),
            )
            if (shared.cget("family"), shared.cget("size"), shared.cget("weight")) != desired:
                shared.configure(family=desired[0], size=desired[1], weight=desired[2])
        self.speaker_label.configure(font=speaker_font)
        self.speaker_label.tag_configure("speaker_meta", font=meta_font)
        if self._text is not None:
            self._text.configure(font=text_font)
            self._fit(self._text, self._text.winfo_width(), force=True)

    def focus_text(self) -> None:
        if self._text is not None:
            self._text.focus_set()

    def _make_text(self) -> tk.Text:
        tw = tk.Text(
            self.text_container,
            height=1,  # corrected by _fit() as soon as the widget has a width
            wrap="word",
            font=self._text_font,
            borderwidth=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            cursor="xterm",
            insertwidth=0,
        )
        self._apply_text_theme(tw)
        tw._wordy_hover = None
        tw._wordy_fit_width = None
        tw.bind("<Configure>", lambda e: self._fit(tw, e.width), add="+")
        tw.bind("<Button-1>", lambda e: self._on_text_click(tw, e))
        tw.bind("<B1-Motion>", lambda e: self._on_text_drag(tw, e))
        for seq in RIGHT_CLICK_EVENTS:
            tw.bind(seq, lambda e: self._on_text_right_click(tw, e))
        tw.bind("<Motion>", lambda e: self._on_motion(tw, e))
        tw.bind("<Enter>", self._on_bubble_enter, add="+")
        tw.bind("<Leave>", lambda e: self._on_leave(tw))
        tw.bind("<Leave>", self._on_bubble_leave, add="+")
        tw.bind("<Return>", lambda e: self._on_edit_return(e))
        tw.bind("<KP_Enter>", lambda e: self._on_edit_return(e))
        tw.bind("<Escape>", lambda e: self._on_edit_escape(e))
        tw.bind("<FocusOut>", lambda e: self._on_edit_focus_out(e))
        tw.bind("<<Modified>>", lambda e: self._on_modified(tw))
        self.chat.bind_wheel(tw)
        return tw

    def _body_colors(self) -> tuple[str, str]:
        """(text, background) for current light/dark mode; tk.Text can't take a colour pair."""
        return resolve("text"), self._body_bg()

    def _apply_text_theme(self, tw: tk.Text) -> None:
        fg, bg = self._body_colors()
        tw.configure(
            fg=fg,
            bg=bg,
            insertbackground=fg,
            selectbackground=resolve("selection_bg"),
            selectforeground=resolve("selection_fg"),
        )
        tw.tag_configure("hover", foreground=resolve("text_hover"))

    def _set_appearance_mode(self, mode_string: str) -> None:
        super()._set_appearance_mode(mode_string)
        if hasattr(self, "body"):
            self._reload_copy_icons()
            self._apply_bubble_theme()

    def _fill(self, tw: tk.Text, indices: list[int]) -> None:
        """Insert the text of the given bubbles as plain text, recording each bubble's span as
        both Tk marks (so an in-place edit can extract each bubble's text) and char offsets (so
        word clicks resolve without per-word Tcl tags). Whitespace is preserved exactly."""
        tw.configure(state="normal")
        tw.delete("1.0", "end")
        for start_mark, end_mark in self._span_marks.values():
            tw.mark_unset(start_mark)
            tw.mark_unset(end_mark)
        self._span_marks = {}
        self._span_offsets = {}
        pos = 0
        parts: list[str] = []
        for n, bi in enumerate(indices):
            if n:
                tw.insert("end", " ")  # separator between merged bubbles
                pos += 1
                parts.append(" ")
            text = self.chat.bubble_text(bi)
            parts.append(text)
            start = tw.index("end-1c")
            tw.insert("end", text)
            end = tw.index("end-1c")
            start_mark, end_mark = f"bubble_{bi}_start", f"bubble_{bi}_end"
            tw.mark_set(start_mark, start)
            tw.mark_gravity(start_mark, "left")
            tw.mark_set(end_mark, end)
            tw.mark_gravity(end_mark, "right")
            self._span_marks[bi] = (start_mark, end_mark)
            self._span_offsets[bi] = (pos, pos + len(text))
            pos += len(text)
        self._widget_text = "".join(parts)
        tw.edit_modified(False)
        tw.configure(state="disabled")

    def _fit(self, tw: tk.Text, width: int, force: bool = False) -> None:
        """Set height to the exact wrapped-line count. Re-measure only on width change unless
        forced: <Configure> also fires on mere moves, which made rendering O(N^2)."""
        if not force and width == tw._wordy_fit_width:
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

    def _on_modified(self, tw: tk.Text) -> None:
        if not tw.edit_modified():
            return
        tw.edit_modified(False)
        if self.edit_widget is tw:
            self._fit(tw, tw.winfo_width(), force=True)

    def _word_at_xy(self, tw: tk.Text, x: int, y: int) -> tuple[int, int] | None:
        """(bubble, word) index under the pointer, else the nearest neighbour. Resolved from
        char offsets against the bubble spans, so no per-word Tcl tags are needed."""
        idx = tw.index(f"@{x},{y}")
        for probe in (idx, f"{idx}-1c", f"{idx}+1c"):
            bbox = tw.bbox(probe)
            if bbox is None:
                continue
            bx, by, bw, bh = bbox
            if not (bx - 2 <= x <= bx + bw + 2 and by <= y <= by + bh):
                continue
            hit = self._word_at_index(tw, probe)
            if hit is not None:
                return hit
        return None

    def _word_at_index(self, tw: tk.Text, index: str) -> tuple[int, int] | None:
        """(bubble, word) index containing the char at `index`, or None on whitespace."""
        offset = self._char_offset(tw, index)
        if offset is None:
            return None
        for bi in self.indices:
            start, end = self._span_offsets.get(bi, (0, 0))
            if offset < start:
                return None
            if offset >= end:
                continue
            rel = offset - start
            for k, m in enumerate(WORD_RE.finditer(self.chat.bubble_text(bi))):
                if m.start() <= rel < m.end():
                    return bi, k
            return None
        return None

    def _char_offset(self, tw: tk.Text, index: str) -> int | None:
        """Absolute char offset of a Tk index in this widget's text, computed against the
        exact content _fill inserted (a Tcl count call returns nothing for some valid index
        pairs, e.g. equal indices)."""
        try:
            line_no = int(tw.index(index).split(".")[0]) - 1
            char_no = int(tw.index(index).split(".")[1])
        except ValueError, IndexError, tk.TclError:
            return None
        lines = self._widget_text.split("\n")
        if not 0 <= line_no < len(lines) or not 0 <= char_no <= len(lines[line_no]):
            return None
        return char_no + sum(len(part) + 1 for part in lines[:line_no])

    def _word_at(self, tw: tk.Text, event) -> tuple[int, int] | None:
        return self._word_at_xy(tw, event.x, event.y)

    def _word_char_range(self, bi: int, k: int) -> tuple[int, int] | None:
        """Absolute char offsets of word `k` of bubble `bi` within this widget's text."""
        span = self._span_offsets.get(bi)
        if span is None:
            return None
        for n, m in enumerate(WORD_RE.finditer(self.chat.bubble_text(bi))):
            if n == k:
                return span[0] + m.start(), span[0] + m.end()
        return None

    def _set_hover(self, tw: tk.Text, hit: tuple[int, int] | None) -> None:
        if hit == tw._wordy_hover:
            return
        tw._wordy_hover = hit
        tw.tag_remove("hover", "1.0", "end")
        if hit:
            span = self._word_char_range(*hit)
            if span is not None:
                tw.tag_add("hover", f"1.0 + {span[0]}c", f"1.0 + {span[1]}c")
        tw.configure(cursor="hand2" if hit else "xterm")

    def _on_motion(self, tw: tk.Text, event) -> None:
        if self.edit_widget is tw:
            return
        hit = self._word_at(tw, event)
        self._set_hover(tw, hit)
        if tw is self._text:
            self._set_bubble_hover(hit is None)

    def _on_leave(self, tw: tk.Text) -> None:
        if self.edit_widget is not tw:
            self._set_hover(tw, None)

    def _on_text_click(self, tw: tk.Text, event) -> str | None:
        if self.edit_widget is tw:
            return None  # edit mode: let Tk place the caret / select text normally
        hit = self._word_at(tw, event)
        if hit:
            # Deferred so entering edit mode happens after this event handler returns.
            self.chat.after_idle(self.chat.enter_edit_mode, hit[0], hit[1])
        else:
            self.chat.after_idle(self.chat._commit_active)
        return "break"  # keep Tk's default text selection / focus handling out of it

    def _on_text_drag(self, tw: tk.Text, event) -> str | None:
        return None if self.edit_widget is tw else "break"

    def _on_text_right_click(self, tw: tk.Text, event) -> str:
        if self.edit_widget is tw:
            return "break"
        hit = self._word_at(tw, event)
        if hit:
            self.chat.on_word_play(hit[0], hit[1])
        else:
            self.chat.play_group(self.indices, self.chat.playback_padding())
        return "break"

    def _on_edit_return(self, _event) -> str:
        if self.edit_widget is not None and self._editing_index is not None:
            self.chat.request_commit(self._editing_index)
        return "break"

    def _on_edit_escape(self, _event) -> str:
        if self.edit_widget is not None and self._editing_index is not None:
            self.chat.request_cancel(self._editing_index)
        return "break"

    def _on_edit_focus_out(self, _event) -> None:
        if self.edit_widget is not None and self._editing_index is not None:
            self.chat.request_commit(self._editing_index)

    def _edit_index(self, index: int, offset: int) -> str:
        start_mark = self._span_marks.get(index, (None, None))[0]
        if start_mark is None:
            return f"1.0 + {offset} chars"
        return f"{start_mark} + {offset} chars"

    def _set_edit_insert(self, index: int, offset: int) -> None:
        tw = self.edit_widget
        if tw is not None:
            tw.mark_set("insert", self._edit_index(index, offset))

    def enter_edit(self, index: int, offset: int) -> None:
        """Turn the existing tk.Text into an editor in place, caret after the clicked word."""
        tw = self._text
        if tw is None:
            return
        self._set_hover(tw, None)
        self._set_bubble_hover(False)
        self._editing_index = index
        self.edit_widget = tw
        self._set_copy_visible(False)
        tw.configure(
            state="normal",
            insertwidth=2,
            insertbackground=resolve("text"),
            selectbackground=resolve("selection_bg"),
            selectforeground=resolve("selection_fg"),
            cursor="xterm",
        )
        self._set_edit_insert(index, offset)
        tw.focus_set()
        self._text_sig = None  # the next refresh() must rebuild read mode

    def focus_edit_at(self, index: int, offset: int) -> None:
        """Move the caret within the active in-place editor."""
        tw = self.edit_widget
        if tw is None:
            return
        self._set_edit_insert(index, offset)
        tw.tag_remove("sel", "1.0", "end")
        tw.focus_set()

    def edited_texts(self) -> dict[int, str]:
        """Return the current editor text for every bubble shown in this visual bubble."""
        tw = self.edit_widget
        if tw is None:
            return {}
        texts: dict[int, str] = {}
        for bi in self.indices:
            marks = self._span_marks.get(bi)
            if marks is not None:
                texts[bi] = tw.get(*marks)
        return texts


class ChatView(ctk.CTkFrame):
    """Transcript view. Header: any click edits the speaker name in place; word: click edits at
    that word, right-click plays with the configured context. Word hits map to
    bubble["words"][N] via char offsets recorded per bubble. Committed edits are written back
    to the session file on disk through a short debounced save; file switch and quit still
    flush synchronously as the backstop."""

    SCROLL_TOP_MARGIN = 16
    SCROLL_STEP = 24  # pixels per wheel unit
    SAVE_DEBOUNCE_MS = 400  # coalesce rapid edit commits into one atomic session write

    def __init__(
        self,
        parent,
        on_play_range,
        settings: SettingsStore | None = None,
        on_tip_action=None,
    ):
        """Create the scrollable view. It stays empty until attach() is called (MainScreen
        builds it before a file is open)."""
        super().__init__(parent, fg_color=theme("background"), corner_radius=0)
        self.session: SessionManager | None = None
        self._on_play_range = on_play_range
        self._on_tip_action = on_tip_action
        self.settings = settings if settings is not None else SettingsStore()
        self._speakers: dict[str, str] = {}
        self._bubble_data: list[dict] = []
        self._bubbles: list[Bubble] = []  # Bubble widgets, top to bottom
        self._bubble_for: dict[int, Bubble] = {}  # transcript bubble index -> widget showing it
        self._skeletons: list[ctk.CTkFrame] = []  # faint empty cards while the worker runs
        self._follow_skeletons = True  # autoscroll while bubbles grow, unless the user scrolls up
        self._edit_mode_index: int | None = None  # transcript bubble being edited
        self._speaker_edit_widget: Bubble | None = None  # bubble whose speaker is being renamed
        self._wheel_accum = 0.0
        self._scroll_tween: Tween | None = None
        self._scroll_from = 0.0
        self._scroll_target = 0.0
        self._save_job: str | None = None  # after() id of the pending debounced session save

        self._canvas = tk.Canvas(
            self,
            highlightthickness=0,
            width=800,
            height=400,
            bg=resolve("background"),
            yscrollincrement=1,
        )
        self._vbar = ctk.CTkScrollbar(
            self,
            width=SCROLLBAR_WIDTH,
            corner_radius=SCROLLBAR_RADIUS,
            border_spacing=SCROLLBAR_BORDER_SPACING,
            command=self._canvas.yview,
            fg_color=theme("scrollbar_track"),
            button_color=theme("scrollbar_thumb"),
            button_hover_color=theme("scrollbar_thumb_hover"),
        )
        self._chat = tk.Frame(self._canvas, bg=resolve("background"))
        self._configure_grid()
        self._apply_theme()

        # Wheel scrolling and click-outside-commits are window-wide bindings; both check
        # where the pointer is before acting.
        toplevel = self.winfo_toplevel()
        toplevel.bind_all("<MouseWheel>", self._on_wheel, add="+")
        toplevel.bind_all("<Button-4>", self._on_wheel, add="+")
        toplevel.bind_all("<Button-5>", self._on_wheel, add="+")
        toplevel.bind("<Button-1>", self._on_global_click, add="+")
        self._bind_touchpad()

        if self.session is not None:
            self.render_bubbles(self.session.bubbles, self.session.speakers)

    def _apply_theme(self) -> None:
        background = resolve("background")
        self._canvas.configure(bg=background)
        self._chat.configure(bg=background)

    def _set_appearance_mode(self, mode_string: str) -> None:
        super()._set_appearance_mode(mode_string)
        if hasattr(self, "_canvas"):
            self._apply_theme()

    def _configure_grid(self) -> None:
        """Canvas + vertical scrollbar; bubbles live in a two-lane frame inside the canvas."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._canvas.configure(yscrollcommand=self._vbar.set)
        self._canvas.grid(row=0, column=0, sticky="nsew")
        self._vbar.grid(row=0, column=1, sticky="ns")
        self._chat.columnconfigure(0, weight=1, uniform="bubble_lane")
        self._chat.columnconfigure(1, weight=1, uniform="bubble_lane")
        self._window = self._canvas.create_window((0, 0), window=self._chat, anchor="nw")
        self._canvas.bind(
            "<Configure>", lambda e: self._canvas.itemconfigure(self._window, width=e.width)
        )
        self._chat.bind(
            "<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        )

    def attach(self, session_manager: SessionManager) -> None:
        self.session = session_manager
        self.render_bubbles(self.session.bubbles, self.session.speakers)

    def attach_empty(self) -> None:
        # A pending debounced save belongs to the previous session; App.flush() on file switch
        # has already written it out synchronously.
        self._cancel_session_save()
        self.clear_bubbles()
        self.session = None

    def _schedule_session_save(self) -> None:
        """Write edits to the session file on disk shortly after they commit. One atomic write
        per burst of edits keeps the UI responsive on large transcripts."""
        if self._save_job is None:
            self._save_job = self.after(self.SAVE_DEBOUNCE_MS, self._flush_session_save)

    def _flush_session_save(self) -> None:
        self._save_job = None
        if self.session is not None and self.session.is_dirty():
            self.session.flush()

    def _cancel_session_save(self) -> None:
        if self._save_job is not None:
            try:
                self.after_cancel(self._save_job)
            except tk.TclError:
                pass  # the job already fired
            self._save_job = None

    def render_bubbles(self, bubbles: list[dict], speakers: dict[str, str]) -> None:
        """Render contiguous same-name bubbles as one Bubble in that name's lane, reusing
        unchanged widgets and committing any edit first. The first name is on the left; the rest
        are on the right."""
        self._cancel_scroll_animation()
        self._commit_active()
        self.clear_skeletons()
        self._bubble_data = bubbles
        self._speakers = speakers

        groups: list[tuple[str, list[int]]] = []  # display name, indices
        for i, b in enumerate(bubbles):
            sid = b.get("speaker", "")
            name = speakers.get(sid, sid)
            if groups and groups[-1][0] == name:
                groups[-1][1].append(i)
            else:
                groups.append((name, [i]))

        if bubbles:
            first_sid = bubbles[0].get("speaker", "")
            left_name = speakers.get(first_sid, first_sid)
        else:
            left_name = None

        old = {w.key: w for w in self._bubbles}
        self._bubbles = []
        self._bubble_for = {}
        for row, (name, indices) in enumerate(groups):
            left = name == left_name
            widget = old.pop((tuple(indices), name, left), None)
            if widget is None:
                widget = Bubble(self._chat, self, indices, name, left=left)
            else:
                widget.refresh()
            widget.grid(
                row=row,
                column=0 if left else 1,
                sticky="ew",
                padx=0,
                pady=0,
            )
            self._bubbles.append(widget)
            for i in indices:
                self._bubble_for[i] = widget
        for stale in old.values():
            stale.destroy()

    def clear_bubbles(self) -> None:
        self._cancel_scroll_animation()
        self._commit_active()
        self.clear_skeletons()
        self._follow_skeletons = True
        for w in self._bubbles:
            w.destroy()
        self._bubbles = []
        self._bubble_for = {}
        self._bubble_data = []
        self._canvas.yview_moveto(0)

    def append_skeleton_bubble(self) -> None:
        """Add one faint empty bubble while the worker processes audio. Ephemeral: never bound
        to the session, cleared when the real transcript is attached. Fills the lane like a
        real bubble, at one line of height. When the column reaches the bottom of the visible
        chat, it fades out and the cycle starts over with a single bubble."""
        if self._skeleton_column_full():
            self._recycle_skeletons()
            return
        left = len(self._skeletons) % 2 == 0
        card = ctk.CTkFrame(
            self._chat,
            corner_radius=RADIUS_CARD,
            fg_color=resolve("skeleton_surface"),
            height=SKELETON_BUBBLE_HEIGHT,
        )
        card.grid(
            row=len(self._skeletons),
            column=0 if left else 1,
            sticky="ew",
            padx=(12, 6) if left else (6, 12),
            pady=4,
        )
        self._skeletons.append(card)
        self._fade_in(card)
        if self._follow_skeletons:
            self._scroll_to_bottom()

    def _skeleton_column_full(self) -> bool:
        """True when one more bubble would pass the bottom of the visible chat."""
        if not self._skeletons:
            return False
        self.update_idletasks()
        bbox = self._canvas.bbox("all")
        height = (bbox[3] - bbox[1]) if bbox else 0
        return height + SKELETON_BUBBLE_HEIGHT + 8 > self._canvas.winfo_height()

    def _recycle_skeletons(self) -> None:
        """Fade the finished column out, then begin a fresh cycle with a single bubble."""
        cards = self._skeletons
        start_color = resolve("skeleton_surface")
        end_color = resolve("background")

        def on_frame(progress: float) -> None:
            color = mix_color(start_color, end_color, progress)
            for card in cards:
                try:
                    card.configure(fg_color=color)
                except tk.TclError:
                    pass  # the column was cleared mid-fade

        def on_done() -> None:
            if self._skeletons is not cards:
                return  # the transcript attached (or the chat was cleared) while fading
            for card in cards:
                card.destroy()
            self._skeletons = []
            self._canvas.yview_moveto(0)
            self.append_skeleton_bubble()  # first bubble of the new cycle

        fade = Tween(
            self,
            curve=curve_for(self.settings.get("transition_curve")),
            on_frame=on_frame,
            on_done=on_done,
            duration_ms=SKELETON_FADE_MS,
        )
        fade.start()

    def _update_follow_state(self) -> None:
        """Keep autoscrolling only while the view sits at (or is chasing) the bottom."""
        self._follow_skeletons = self._canvas.yview()[1] >= 0.99

    def clear_skeletons(self) -> None:
        for card in self._skeletons:
            card.destroy()
        self._skeletons = []

    def _fade_in(self, card: ctk.CTkFrame) -> None:
        """Ease the card's color up from the background so it appears gently."""
        start_color = resolve("background")
        end_color = resolve("skeleton_surface")

        def on_frame(progress: float) -> None:
            try:
                card.configure(fg_color=mix_color(start_color, end_color, progress))
            except tk.TclError:
                pass  # the card was cleared mid-fade

        fade = Tween(
            self,
            curve=curve_for(self.settings.get("transition_curve")),
            on_frame=on_frame,
            duration_ms=SKELETON_FADE_MS,
        )
        fade.start()

    def _scroll_to_bottom(self) -> None:
        """Ease the chat to its end when a skeleton bubble arrives."""
        self.update_idletasks()
        bbox = self._canvas.bbox("all")
        if not bbox:
            return
        height = bbox[3] - bbox[1]
        viewport = self._canvas.winfo_height()
        if height <= viewport:
            return
        self._cancel_scroll_animation()
        self._scroll_target = float(height - viewport)
        self._scroll_from = self._canvas.yview()[0] * height
        if abs(self._scroll_target - self._scroll_from) < 0.5:
            self._apply_scroll_offset(self._scroll_target)
            return
        self._scroll_tween = Tween(
            self,
            curve=curve_for(self.settings.get("transition_curve")),
            on_frame=self._scroll_frame,
            on_done=self._finish_scroll,
        )
        self._scroll_tween.start()

    def _cancel_scroll_animation(self) -> None:
        tween = self._scroll_tween
        self._scroll_tween = None
        if tween is not None:
            tween.cancel()

    def _apply_scroll_offset(self, offset: float) -> None:
        bbox = self._canvas.bbox("all")
        if not bbox:
            return
        height = bbox[3] - bbox[1]
        viewport = self._canvas.winfo_height()
        offset = max(0.0, min(float(offset), float(max(0, height - viewport))))
        self._canvas.yview_moveto(offset / height)

    def _scroll_frame(self, progress: float) -> None:
        offset = self._scroll_from + (self._scroll_target - self._scroll_from) * progress
        self._apply_scroll_offset(offset)

    def _finish_scroll(self) -> None:
        self._scroll_tween = None
        self._apply_scroll_offset(self._scroll_target)

    def scroll_to_time(self, seconds: float) -> None:
        """Animate the bubble containing seconds, or the next upcoming bubble, near the top."""
        self._cancel_scroll_animation()
        index = self._bubble_index_at(seconds)
        widget = self._bubble_for.get(index) if index is not None else None
        if widget is None:
            return
        self.update_idletasks()
        bbox = self._canvas.bbox("all")
        if not bbox:
            return
        height = bbox[3] - bbox[1]
        viewport = self._canvas.winfo_height()
        if height <= viewport:
            return
        target = widget.winfo_y() - self.SCROLL_TOP_MARGIN
        self._scroll_target = max(0.0, min(float(target), float(height - viewport)))
        self._scroll_from = self._canvas.yview()[0] * height
        if abs(self._scroll_target - self._scroll_from) < 0.5:
            self._apply_scroll_offset(self._scroll_target)
            return
        self._scroll_tween = Tween(
            self,
            curve=curve_for(self.settings.get("transition_curve")),
            on_frame=self._scroll_frame,
            on_done=self._finish_scroll,
        )
        self._scroll_tween.start()

    def _bubble_index_at(self, seconds: float) -> int | None:
        """Index of the bubble spanning seconds, falling back to the next bubble or the last."""
        if not self._bubble_data:
            return None
        for index, bubble in enumerate(self._bubble_data):
            try:
                end = float(bubble.get("end", 0.0))
            except TypeError, ValueError:
                continue
            if seconds < end:
                return index
        return len(self._bubble_data) - 1

    def first_tip_anchor(self) -> tk.Widget | None:
        """First rendered bubble for tip anchoring, or None before a transcript exists."""
        if not self._bubbles:
            return None
        return self._bubbles[0].speaker_label

    def is_editing(self) -> bool:
        return self._edit_mode_index is not None or self._speaker_edit_widget is not None

    def enter_speaker_edit(self, indices: list[int]) -> None:
        """Edit the speaker name shown in a Bubble in place; commit any active edit first."""
        self._commit_active()
        widget = self._bubble_for.get(indices[0]) if indices else None
        if widget is None:
            return
        self._speaker_edit_widget = widget
        widget.enter_speaker_edit()
        self._notify_tip_action("speaker_edit_started")

    def request_speaker_commit(self) -> None:
        """Entry event (Return/FocusOut): commit after this handler returns."""
        if self._speaker_edit_widget is not None:
            self.after_idle(self._commit_speaker_edit)

    def request_speaker_cancel(self) -> None:
        """Entry event (Escape): cancel after this handler returns."""
        if self._speaker_edit_widget is not None:
            self.after_idle(self.cancel_speaker_edit)

    def _commit_speaker_edit(self) -> None:
        widget = self._speaker_edit_widget
        if widget is None:
            return
        new_name = widget.edited_speaker_name().strip()
        current = widget.speaker_name
        self._speaker_edit_widget = None
        widget.leave_speaker_edit()
        if not new_name or new_name == current:
            return

        ids: list[str] = []
        for i in widget.indices:
            sid = self.get_bubble(i).get("speaker", "")
            if sid not in ids:
                ids.append(sid)
        self._rename_speakers(ids, new_name)

    def cancel_speaker_edit(self) -> None:
        widget = self._speaker_edit_widget
        if widget is None:
            return
        self._speaker_edit_widget = None
        widget.leave_speaker_edit()

    def get_bubble(self, index: int) -> dict:
        """Session bubble `index`, falling back to the data last passed to render_bubbles()."""
        b = self.session.get_bubble(index) if self.session is not None else None
        if b is not None:
            return b
        if not 0 <= index < len(self._bubble_data):
            raise IndexError(f"no transcript bubble at index {index}")
        return self._bubble_data[index]

    def bubble_text(self, index: int) -> str:
        return self.get_bubble(index).get("text", "")

    def _play(self, start: float, end: float) -> None:
        self._on_play_range(max(0.0, start), end)

    def on_bubble_play(self, index: int, padding: float = 0.0) -> None:
        bubble = self.get_bubble(index)
        self._play(bubble["start"] - padding, bubble["end"] + padding)

    def play_group(self, indices: list[int], padding: float = 0.0) -> None:
        first, last = self.get_bubble(indices[0]), self.get_bubble(indices[-1])
        self._play(first["start"] - padding, last["end"] + padding)

    def playback_padding(self) -> float:
        return float(self.settings.get("playback_context"))

    def refresh_fonts(self) -> None:
        for widget in self._bubbles:
            widget.refresh_font()

    def on_word_play(self, bubble_index: int, word_index: int) -> None:
        """Play a word with the configured context, clamped to its bubble. Words added by an edit
        reuse the last known timing; a bubble with no timings plays whole."""
        bubble = self.get_bubble(bubble_index)
        words = bubble.get("words") or []
        padding = self.playback_padding()
        if not words:
            self.on_bubble_play(bubble_index, padding)
            return
        word = words[min(word_index, len(words) - 1)]
        self._play(word["start"] - padding, min(bubble["end"], word["end"] + padding))

    @staticmethod
    def _word_end(text: str, word_index: int) -> int:
        """Character offset just after the clicked word token."""
        matches = list(WORD_RE.finditer(text))
        if not matches:
            return 0
        return matches[min(word_index, len(matches) - 1)].end()

    def enter_edit_mode(self, index: int, word_index: int) -> None:
        """Edit bubble `index` in place, caret at the end of the clicked word. Any other edit in
        progress is committed first."""
        if self._speaker_edit_widget is not None:
            self._commit_speaker_edit()
        if self._edit_mode_index is not None and self._edit_mode_index != index:
            self._commit_active()
        widget = self._bubble_for.get(index)
        if widget is None:
            return
        self._notify_tip_action("word_edit_started")
        offset = self._word_end(self.bubble_text(index), word_index)
        if self._edit_mode_index == index and widget.edit_widget is not None:
            widget.focus_edit_at(index, offset)
            return
        self._edit_mode_index = index
        widget.enter_edit(index, offset)

    def _notify_tip_action(self, action: str) -> None:
        if self._on_tip_action is not None:
            self._on_tip_action(action)

    def request_commit(self, index: int) -> None:
        """Editor event (Return/FocusOut): commit after this handler returns."""
        widget = self._bubble_for.get(index)
        if self._edit_mode_index != index or widget is None or widget.edit_widget is None:
            return
        self.after_idle(self.commit_edit, index)

    def request_cancel(self, index: int) -> None:
        """Editor event (Escape): cancel after this handler returns."""
        self.after_idle(self.cancel_edit, index)

    def commit_edit(self, index: int) -> None:
        """Save the in-place edit, leave edit mode and rebuild word tags."""
        if self._edit_mode_index != index:
            return  # already committed/cancelled (e.g. Return then FocusOut)
        self._edit_mode_index = None
        widget = self._bubble_for.get(index)
        if widget is None:
            return
        for bubble_index, new_text in widget.edited_texts().items():
            self.on_bubble_edit(bubble_index, new_text)
        widget.show_text()
        widget.focus_text()

    def cancel_edit(self, index: int) -> None:
        if self._edit_mode_index != index:
            return
        self._edit_mode_index = None
        widget = self._bubble_for.get(index)
        if widget is not None:
            widget.show_text()
            widget.focus_text()

    def _commit_active(self) -> None:
        """Commit whatever text or speaker edit is in progress (no-op if none)."""
        index = self._edit_mode_index
        if index is not None:
            widget = self._bubble_for.get(index)
            if widget is not None and widget.edit_widget is not None:
                self.commit_edit(index)
            else:
                self._edit_mode_index = None
        if self._speaker_edit_widget is not None:
            self._commit_speaker_edit()

    def on_bubble_edit(self, index: int, new_text: str) -> None:
        new_text = new_text.strip()
        if new_text and new_text != self.bubble_text(index) and self.session is not None:
            self.session.update_bubble(index, text=new_text)
            self._schedule_session_save()

    def _rename_speakers(self, ids: list[str], new_name: str) -> None:
        """Persist the rename and update the affected headers in place. A full rebuild is only
        needed when the rename would change lane identity or merge adjacent groups."""
        if self.session is None:
            return
        for pid in ids:
            self.session.update_speaker_name(pid, new_name)
        self._speakers = self.session.speakers
        self._schedule_session_save()
        renames = {pid: new_name for pid in ids}
        if self._rename_needs_rebuild(renames):
            self.render_bubbles(self.session.bubbles, self.session.speakers)
            return
        for widget in self._bubbles:
            if any(self.get_bubble(i).get("speaker", "") in renames for i in widget.indices):
                widget.set_speaker_name(new_name)

    def _rename_needs_rebuild(self, renames: dict[str, str]) -> bool:
        """True when the rename cannot be applied by updating headers in place: renaming the
        first speaker changes which lane is "left", and adjacent widgets that come to share a
        display name must merge into one."""
        if not self._bubble_data:
            return False
        first_pid = self._bubble_data[0].get("speaker", "")
        if first_pid in renames:
            return True
        previous_name: str | None = None
        for widget in self._bubbles:
            names = {
                renames.get(self.get_bubble(i).get("speaker", ""), widget.speaker_name)
                for i in widget.indices
            }
            if len(names) > 1:
                return True  # the widget's bubbles would no longer share one display name
            name = names.pop()
            if name == previous_name:
                return True  # adjacent groups must merge
            previous_name = name
        return False

    def _on_global_click(self, event) -> None:
        """A click anywhere except in the active editor commits the edit."""
        # Bubble text clicks handle their own commit/enter-edit flow; scheduling a commit here
        # too would commit a newly entered edit from the same click's after_idle queue.
        if any(widget._text is event.widget for widget in self._bubbles):
            return
        edit_widget = None
        if self._edit_mode_index is not None:
            widget = self._bubble_for.get(self._edit_mode_index)
            if widget is not None:
                edit_widget = widget.edit_widget
        if edit_widget is None and self._speaker_edit_widget is not None:
            edit_widget = self._speaker_edit_widget.speaker_label
        if edit_widget is None or str(event.widget).startswith(str(edit_widget)):
            return
        self.after_idle(self._commit_active)

    def bind_wheel(self, tw: tk.Text) -> None:
        """A tk.Text scrolls itself on the wheel; redirect its wheel events to the chat canvas
        instead."""
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            tw.bind(seq, lambda e: (self._on_wheel(e), "break")[1])

    def _on_wheel(self, event) -> None:
        if not pointer_over(self, event.x_root, event.y_root):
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
            self._cancel_scroll_animation()
            self._canvas.yview_scroll(units * self.SCROLL_STEP, "units")
            self._update_follow_state()

    def _bind_touchpad(self) -> None:
        """Tk 9 sends trackpad scrolling as <TouchpadScroll>, not <MouseWheel>."""
        bind_precise_scroll(self, "all", self._on_touchpad)

    def _on_touchpad(self, x_root, y_root, packed) -> None:
        if not pointer_over(self, int(x_root), int(y_root)):
            return
        dy = precise_scroll_dy(self, packed)
        if dy:
            self._cancel_scroll_animation()
            scroll_canvas_by_pixels(self._canvas, dy)
            self._update_follow_state()


class Scrubber(ctk.CTkFrame):
    """Playback controls driven by PlaybackManager. Seek callback fires once on drag release,
    whether playing or paused."""

    TIME_LABEL_WIDTH = 96
    SPACING = 8

    def __init__(
        self,
        parent,
        on_seek,
        *,
        on_play=None,
        on_pause=None,
        settings: SettingsStore | None = None,
    ) -> None:
        super().__init__(
            parent, height=SCRUBBER_HEIGHT, corner_radius=0, fg_color=theme("background")
        )
        self.grid_propagate(False)

        self._seek_callback = on_seek
        self._play_callback = on_play
        self._pause_callback = on_pause
        self.settings = settings if settings is not None else SettingsStore()

        self._is_playing = False
        self._dragging = False
        self._total_duration: float | None = None
        self._current_position = 0.0  # logical playback/seek position
        self._display_position = 0.0  # may trail the logical position during animation
        self._position_tween: Tween | None = None
        self._position_from = 0.0
        self._position_target = 0.0
        self._refresh_state: tuple[float, str] | None = None  # last applied (fraction, label)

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

        icon_color = theme("text")
        self.play_icon = load_icon(ICON_ASSETS["play"], ICON_SIZES["transport"], icon_color)
        self.pause_icon = load_icon(ICON_ASSETS["pause"], ICON_SIZES["transport"], icon_color)

        self.play_button = ctk.CTkButton(
            controls,
            text="",
            image=self.play_icon,
            width=TRANSPORT_BUTTON_SIZE,
            height=TRANSPORT_BUTTON_SIZE,
            corner_radius=RADIUS_CONTROL,
            fg_color="transparent",
            hover_color=theme("control_hover"),
            text_color=icon_color,
            border_width=0,
            command=self._on_play_pause_click,
        )
        self.play_button.pack(side="left")

    def _create_progress_bar(self) -> None:
        self._bar_frame = ctk.CTkFrame(
            self,
            fg_color="transparent",
            corner_radius=0,
            height=SCRUBBER_HEIGHT,
        )
        self._bar_frame.grid(row=0, column=1, sticky="nsew", padx=(0, self.SPACING))
        self._bar_frame.columnconfigure(0, weight=1)
        self._bar_frame.rowconfigure(0, weight=1)

        self._bar = ctk.CTkProgressBar(
            self._bar_frame,
            height=SCRUBBER_TRACK_HEIGHT,
            corner_radius=SCRUBBER_TRACK_RADIUS,
            border_width=0,
            fg_color=theme("surface"),
            progress_color=theme("progress"),
        )
        self._bar.set(0)
        self._bar.grid(row=0, column=0, sticky="ew")

        self._playhead = ctk.CTkFrame(
            self._bar_frame,
            width=SCRUBBER_PLAYHEAD_SIZE[0],
            height=SCRUBBER_PLAYHEAD_SIZE[1],
            corner_radius=SCRUBBER_PLAYHEAD_RADIUS,
            fg_color=theme("playhead"),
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
            font=font("meta"),
            text_color=theme("text"),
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
        # Direct manipulation of the playhead always snaps to the pointer; only transcript
        # playback eases the playhead to a new position.
        self._set_position_direct(seconds)

    def _on_mouse_drag(self, event) -> None:
        if not self._dragging:
            return
        seconds = self._position_from_event(event)
        if seconds is not None:
            self._set_position_direct(seconds)

    def _on_mouse_up(self, _event=None) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self._current_position = self._clamp_position(self._current_position)

        # Commit the final position once, after the drag. App decides whether to restart audio
        # or just move the paused playhead.
        self._notify_seek()

    def _on_play_pause_click(self) -> None:
        self.toggle_playback()

    def toggle_playback(self) -> None:
        if self._is_playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        if not self._total_duration:
            return
        self.cancel_position_animation()
        if self._current_position >= self._total_duration:
            self._current_position = 0.0
        self._display_position = self._current_position
        self._refresh()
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
        # Guarded: App._tick mirrors this every tick; reconfiguring the button each time is
        # pure Tcl churn while paused.
        is_playing = bool(is_playing)
        if self._is_playing == is_playing:
            return
        self._is_playing = is_playing
        self.play_button.configure(image=self.pause_icon if self._is_playing else self.play_icon)

    def set_total_duration(self, duration: float | None) -> None:
        self.cancel_position_animation()
        self._total_duration = max(0.0, float(duration or 0.0)) or None
        self._current_position = self._clamp_position(self._current_position)
        self._display_position = self._current_position
        self._refresh()

    def get_position(self) -> float:
        return self._current_position

    def update_position(self, position: float) -> None:
        """Mirror PlaybackManager's clock without notifying it back (prevents feedback loops)."""
        if self._dragging:
            return
        self._current_position = self._clamp_position(float(position))
        if self._position_tween is not None:
            self._position_target = self._current_position
            return
        self._display_position = self._current_position
        self._refresh()

    def animate_position(self, position: float) -> None:
        """Move the displayed playhead to position with the configured easing curve."""
        self._cancel_position_animation()
        target = self._clamp_position(float(position))
        self._current_position = target
        self._position_from = self._display_position
        self._position_target = target
        if abs(target - self._position_from) < 0.001:
            self._display_position = target
            self._refresh()
            return
        self._position_tween = Tween(
            self,
            curve=curve_for(self.settings.get("transition_curve")),
            on_frame=self._on_position_frame,
            on_done=self._finish_position_animation,
        )
        self._position_tween.start()

    def cancel_position_animation(self) -> None:
        """Stop any playhead transition immediately, leaving the display where it is."""
        self._cancel_position_animation()

    def _cancel_position_animation(self) -> None:
        tween = self._position_tween
        self._position_tween = None
        if tween is not None:
            tween.cancel()

    def _set_position_direct(self, position: float) -> None:
        self._cancel_position_animation()
        target = self._clamp_position(float(position))
        self._current_position = target
        self._display_position = target
        self._refresh()

    def _on_position_frame(self, progress: float) -> None:
        target = self._position_target
        self._display_position = self._clamp_position(
            self._position_from + (target - self._position_from) * progress
        )
        self._refresh()

    def _finish_position_animation(self) -> None:
        self._position_tween = None
        self._display_position = self._clamp_position(self._position_target)
        self._refresh()

    def _notify_seek(self) -> None:
        if self._seek_callback is not None:
            self._seek_callback(self._current_position)

    def _clamp_position(self, position: float) -> float:
        if self._total_duration is None:
            return 0.0
        return max(0.0, min(self._total_duration, position))

    def _get_time_label_text(self) -> str:
        current = fmt(self._display_position)
        total = fmt(self._total_duration or 0.0)
        return f"{current} / {total}"

    def _refresh(self) -> None:
        duration = self._total_duration
        fraction = self._display_position / duration if duration else 0.0
        fraction = max(0.0, min(1.0, fraction))
        text = self._get_time_label_text()
        # The 10 Hz mirror tick calls this while paused too; skip when the display state is
        # unchanged so an idle UI does no Tcl work.
        if (fraction, text) == self._refresh_state:
            return
        self._refresh_state = (fraction, text)
        self._bar.set(fraction)
        self._playhead.place(relx=fraction, rely=0.5, anchor="center")
        self._time_label.configure(text=text)

    def reset(self) -> None:
        self._cancel_position_animation()
        self._dragging = False
        self.set_playing(False)
        self._total_duration = None
        self._current_position = 0.0
        self._display_position = 0.0
        self._refresh()
