"""Wordy wireframe: plain tkinter, no styling.

Layout (top to bottom):
    status line / stage line
    scrollable transcript: one row per bubble  [Speaker X] [mm:ss - mm:ss] [Play]  + editable text
    controls: [Play] [Pause] [Stop]  scrubber  time

Threading: decode + transcribe run in a worker thread. The worker never touches
widgets or the session; it only puts messages on a queue that the UI thread polls.
"""

import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
import warnings
from tkinter import filedialog, messagebox, simpledialog

import customtkinter as ctk

from wordy.audio_io import load_audio
from wordy.config import SAMPLE_RATE, pick_device
from wordy.export import ExportManager
from wordy.playback import PlaybackManager
from wordy.session import SessionManager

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


def fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


class App(tk.Tk):
    def __init__(self, force_cpu: bool = False) -> None:
        super().__init__()
        self.title("Wordy")
        self.geometry("800x600")

        self.force_cpu = force_cpu
        self.session: SessionManager | None = None
        self.playback: PlaybackManager | None = None
        self.busy = False
        self._q: queue.Queue = queue.Queue()
        self._text_widgets: list[tk.Text] = []  # index == bubble index
        self._dragging = False
        self._stage_status = {s: "queued" for s in STAGES}
        self._last_export_dir = None  # For save dialog

        # add both screens, then hide main screen for later
        self.no_file_screen = NoFileScreen(self)
        self.no_file_screen.grid(row=0, column=0, sticky="nsew")
        self.main_screen = MainScreen(self)
        self.main_screen.grid(row=0, column=0, sticky="nsew")
        self.main_screen.grid_forget()
        self.current = "nofile"

        # Queue processing for worker thread events
        # Worker thread puts events on self._q
        # UI thread polls queue via self._process_queue()
        self._time_start = None  # When pipeline started (for ETA)
        self._last_check = None  # Last queue check time

    # FIX: this should probably be tied to an event of loading or unloading a file
    def toggle_screen(self) -> None:
        if self.current == "nofile":
            self.main_screen.grid()
            self.no_file_screen.grid_forget()
        else:
            self.no_file_screen.grid()
            self.main_screen.grid_forget()

    # ---------- queue processing ----------
    # Worker thread puts events on self._q
    # UI thread polls queue via self._process_queue()
    #
    # Queue message format:
    #   Progress: (QUEUE_PROGRESS, {"percent": 34, "eta": 120, "step": "transcribing"})
    #   Error:    (QUEUE_ERROR, {"message": "Exception message"})
    #   Complete: (QUEUE_COMPLETE, {"step": "ready"})

    def _start_pipeline(self):
        """Start pipeline and initialize timing for ETA.

        Called when user opens file. Starts worker thread.

        Logic:
            - Set _time_start to current time
            - Set _last_check to current time
            - Start worker thread
            - Call status.update() to show initial state
        """
        # TODO: Initialize timing variables
        # TODO: Start worker thread
        # TODO: Update status bar to show initial state
        pass

    def _process_queue(self):
        """Poll worker queue for status events.

        Called periodically from mainloop via after().

        Logic:
            - Check queue for non-empty
            - Pop all available events
            - Dispatch to _handle_queue_event()
            - Schedule next check if events pending
        """
        # TODO: Implement queue polling
        # TODO: Check queue non-empty
        # TODO: Process all events
        # TODO: Schedule next check
        pass

    def _handle_queue_event(self, event: tuple):
        """Dispatch queue event to appropriate handler.

        Args:
            event: Queue event tuple ("type", payload)

        Logic:
            - Check event type
            - Dispatch to _handle_progress_event(), _handle_error_event(), or _handle_complete_event()
        """
        # TODO: Implement event dispatch
        # TODO: Check event type
        # TODO: Call appropriate handler
        pass

    def _handle_progress_event(self, payload: dict):
        """Handle progress event from worker.

        Args:
            payload: Event payload {"percent": 34, "eta": 120, "step": "transcribing"}

        Logic:
            - Extract percent, eta, step from payload
            - Calculate elapsed time since _time_start
            - Update status bar via status.update()
            - Handle ETA calculation if needed
        """
        # TODO: Implement progress event handler
        # TODO: Extract payload fields
        # TODO: Calculate elapsed time
        # TODO: Call status.update()
        pass

    def _handle_error_event(self, payload: dict):
        """Handle error event from worker.

        Args:
            payload: Event payload {"message": "Exception message"}

        Logic:
            - Extract message from payload
            - Call status.set_error(message)
            - Update UI to show error state
        """
        # TODO: Implement error event handler
        # TODO: Extract message from payload
        # TODO: Call status.set_error()
        pass

    def _handle_complete_event(self, payload: dict):
        """Handle complete event from worker.

        Args:
            payload: Event payload {"step": "ready"}

        Logic:
            - Call status.set_complete()
            - Update UI to show completion state
        """
        # TODO: Implement complete event handler
        # TODO: Call status.set_complete()
        pass

    def _set_time_start(self):
        """Set pipeline start time for ETA calculation.

        Logic:
            - Set _time_start to current time (time.time())
            - Reset _last_check to current time
        """
        # TODO: Set _time_start = time.time()
        # TODO: Set _last_check = time.time()
        pass

    def _get_elapsed_time(self) -> float:
        """Get elapsed time since pipeline started.

        Returns:
            Elapsed time in seconds

        Logic:
            - Return current_time - _time_start
            - If _time_start is None, return 0
        """
        # TODO: Implement elapsed time calculation
        # TODO: Return time.time() - _time_start
        pass

    # ---------- layout ----------

    # def _build_menu(self) -> None:
    #     mod = "Command" if sys.platform == "darwin" else "Control"
    #     accel = "Cmd" if sys.platform == "darwin" else "Ctrl"
    #     menubar = tk.Menu(self)
    #     file_menu = tk.Menu(menubar, tearoff=0)
    #     file_menu.add_command(label="Open File", accelerator=f"{accel}+O", command=self.on_open)
    #     file_menu.add_command(label="Export .txt", accelerator=f"{accel}+E", command=self.on_export)
    #     file_menu.add_separator()
    #     file_menu.add_command(label="Quit", accelerator=f"{accel}+Q", command=self.on_quit)
    #     menubar.add_cascade(label="File", menu=file_menu)
    #     self.config(menu=menubar)
    #     self.bind(f"<{mod}-o>", lambda e: self.on_open())
    #     self.bind(f"<{mod}-e>", lambda e: self.on_export())
    #     self.bind(f"<{mod}-q>", lambda e: self.on_quit())


class NoFileScreen(tk.Frame):
    """Initial UI when no file is loaded."""

    def __init__(self, parent):
        super().__init__(parent)
        _ = tk.Button(
            self,
            text="Open File",
            command=on_open,
            font=("Arial", 16),
            padx=40,
            pady=20,
        )


class MainScreen(tk.Frame):
    """Main UI with status, transcription, and playback scrubber.

    Layout:
        Row 0: StatusBar (status bar)
        Row 1: ChatView (transcription bubbles)
        Row 2: Scrubber (playback controls)

    Status bar integration:
        - self.status = StatusBar(self)
        - Status bar hidden when NoFileScreen shown (via toggle_screen())
        - Status bar visible when MainScreen shown

    Queue integration:
        - App polls self._q via _process_queue()
        - Worker thread puts events on self._q
        - Events dispatched to status bar via status.update()
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.status = StatusBar(self)
        self.chat = ChatView(self)
        self.scrubber = Scrubber(self, on_seek=self._on_seek)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.status.grid(row=0, column=0, sticky="ew")
        self.chat.grid(row=1, column=0, sticky="nsew")
        self.scrubber.grid(row=2, column=0, sticky="ew")

        # TODO: Configure status bar visibility with parent App
        # TODO: Ensure status bar hides when NoFileScreen shown
        # TODO: Ensure status bar shows when MainScreen shown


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
        self._font = ctk.CTkFont(size=13)  # also used to measure text for truncation
        self._reset_state()
        self._configure_grid()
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

    def _configure_grid(self) -> None:
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.columnconfigure(2, weight=0)

    def _create_widgets(self) -> None:
        # Left: file path
        self._file_label = ctk.CTkLabel(
            self, text="", width=self.FILE_COL_WIDTH, anchor="w", font=self._font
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
            middle, text="", width=self.PERCENT_WIDTH, anchor="e", font=self._font
        )
        self._percent_label.grid(row=0, column=1, padx=(8, 0))
        self._eta_label = ctk.CTkLabel(
            middle, text="", width=self.ETA_WIDTH, anchor="w", font=self._font
        )
        self._eta_label.grid(row=0, column=2, padx=(4, 0))

        # Right: step text + (N/3)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=2, sticky="e", padx=(8, 12), pady=6)
        self._step_label = ctk.CTkLabel(
            right, text="", width=self.STEP_COL_WIDTH, anchor="e", font=self._font
        )
        self._step_label.grid(row=0, column=0)
        self._stage_label = ctk.CTkLabel(
            right, text="", width=self.STAGE_COL_WIDTH, anchor="w", font=self._font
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
        if self._font.measure(path) <= max_px:
            return path
        stem, ext = os.path.splitext(path)
        for keep in range(len(stem) - 1, -1, -1):  # how many stem chars to keep
            head = (keep + 1) // 2
            tail = keep - head
            candidate = stem[:head] + "..." + (stem[-tail:] if tail else "") + ext
            if self._font.measure(candidate) <= max_px:
                return candidate
        return "..." + ext

    def _truncate_end(self, text: str, max_px: int) -> str:
        if self._font.measure(text) <= max_px:
            return text
        for n in range(len(text) - 1, -1, -1):
            candidate = text[:n].rstrip() + "..."
            if self._font.measure(candidate) <= max_px:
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

    BODY_FONT_SIZE = 14  # logical px; scaled for the display below
    BODY_FG = ("gray10", "gray90")  # (light mode, dark mode)
    BODY_BG = ("white", "gray20")

    def __init__(
        self, parent, chat: "ChatView", indices: list[int], speaker_name: str, accent: str
    ):
        super().__init__(parent, corner_radius=10, fg_color=self.BODY_BG)
        self.chat = chat
        self.indices = list(indices)
        self.speaker_name = speaker_name
        self.key = (tuple(self.indices), speaker_name)  # lets ChatView reuse unchanged widgets
        self.entry: ctk.CTkEntry | None = None  # set while one of our bubbles is being edited
        self._segments: list[tk.Widget] = []  # widgets currently inside text_container
        self._text_sig: tuple | None = None  # texts last rendered; None forces a rebuild
        self._font = ctk.CTkFont(size=self.BODY_FONT_SIZE)  # used by the CTkEntry in edit mode
        # tk.Text does no DPI scaling of its own, so scale its font to match the CTk widgets.
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        self._text_font = tkfont.Font(
            family=self._font.cget("family"), size=-round(self.BODY_FONT_SIZE * scale)
        )

        self.columnconfigure(0, weight=1)
        self.speaker_label = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            text_color=accent,
            font=ctk.CTkFont(size=12, weight="bold"),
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

        entry = ctk.CTkEntry(self.text_container, font=self._font)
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

    Component tree:
        App -> MainScreen -> ChatView -> Bubble (xN)

    Data flow:
        1. Load: attach(session, playback) renders session.bubbles / session.speakers.
        2. Edit: click a word -> a CTkEntry replaces the text of that bubble; Enter or a click
                 elsewhere commits (session.update_bubble), Escape cancels. Word timestamps are
                 not recomputed: the k-th word of the new text keeps the k-th word's timing.
        3. Rename: double-click a speaker header -> dialog -> session.update_speaker_name ->
                   re-render, so renamed speakers that now touch merge into one Bubble.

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
    ):
        """Create the scrollable view. With a session, render it straight away; otherwise the
        view stays empty until attach() is called (MainScreen builds it before a file is open)."""
        super().__init__(parent)
        self.session = session_manager
        self.playback = playback_manager
        self._speakers: dict[str, str] = {}
        self._bubble_data: list[dict] = []
        self._bubbles: list[Bubble] = []  # Bubble widgets, top to bottom
        self._bubble_for: dict[int, Bubble] = {}  # transcript bubble index -> widget showing it
        self._edit_mode_index: int | None = None  # transcript bubble being edited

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
        for pid in ids:
            self.session.update_speaker_name(pid, new_name)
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
            self.playback.play(max(0.0, start), end)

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

    def _on_wheel(self, event) -> None:
        if not self._pointer_inside(event):
            return
        if event.num == 4:
            units = -3
        elif event.num == 5:
            units = 3
        elif sys.platform == "darwin":
            units = -event.delta
        else:
            units = -3 * int(event.delta / 120)
        if units:
            self._canvas.yview_scroll(units, "units")


class Scrubber(tk.Frame):
    """Scrubber component for audio playback controls.

    Layout (left to right, within 30px total height):
        - Play/Pause button (tkinter PhotoImage from SVG, 24x24px, white, centered vertically)
        - White progress bar (3px height, 4px rounded corners) with a red playhead line
        - Time label "MM:SS/MM:SS" (right-aligned)

    Color scheme:
        - White: #FFFFFF (bar fill, icon)
        - Red: #e5484d (playhead line, matches StatusBar ERROR_COLOR)
        - Black: #000000 (time text)

    Interactions:
        - Play/Pause: Click toggles between play and pause
        - Seek: Click anywhere on bar jumps to position; drag for precision
        - Callback: on_seek(seconds: float) receives the playback position whenever the
          scrubber changes it on the user's behalf: a click/drag on the bar, set_position(),
          or play() starting from the current position. It is NOT called on every playback
          tick, so a host that seeks audio from it won't re-seek 30 times a second.

    Clock:
        - While playing, the scrubber advances its own position from wall-clock time via
          after(). A host that owns the real audio clock can correct drift by calling
          update_position(seconds); that call never fires on_seek (no feedback loop).

    Threading:
        - All widget manipulation happens in main thread
        - Playback position updates via after() callbacks
        - on_seek callback called from main thread
    """

    # Scrubber dimensions and styling constants
    SCRUBBER_HEIGHT = 30  # Total height in pixels
    BUTTON_WIDTH = 40  # Width for play/pause button area
    BAR_HEIGHT = 3  # White progress bar height
    BAR_CORNER_RADIUS = 4  # Rounded corners for progress bar
    ICON_SIZE = 24  # Play/pause icon size (24x24px)
    TIME_LABEL_WIDTH = 60  # Minimum width for time label area (grows if the text needs it)
    SPACING = 10  # Spacing between elements
    PLAYHEAD_WIDTH = 2
    PLAYHEAD_HEIGHT = 12
    TICK_MS = 33  # ~30 fps position updates while playing

    # Color constants
    WHITE = "#FFFFFF"
    RED = "#e5484d"
    BLACK = "#000000"

    # 24x24 material-style glyphs; {color} is filled in with WHITE
    _PLAY_SVG = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path fill="{color}" d="M8 5v14l11-7z"/></svg>'
    )
    _PAUSE_SVG = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path fill="{color}" d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>'
    )

    def __init__(self, parent, on_seek):
        """Initialize Scrubber component.

        Args:
            parent: Parent tk.Frame (MainScreen)
            on_seek: Callable that receives seconds (float) when user seeks

        Layout:
            - Column 0: Play/Pause button (BUTTON_WIDTH)
            - Column 1: Progress bar (remaining space, weight=1)
            - Column 2: Time label (TIME_LABEL_WIDTH minimum, sticky=e)

        Widget hierarchy:
            - Scrubber frame (30px height, fill=ew)
                - Play/Pause button (CTkButton, text="")
                - Progress bar frame (transparent, contains CTkProgressBar + playhead)
                - Time label (CTkLabel)
        """
        super().__init__(parent, height=self.SCRUBBER_HEIGHT)
        self.grid_propagate(False)  # hold the 30px height; width comes from the parent's grid

        # Named _seek_callback (not _on_seek): _on_seek is the internal handler below.
        self._seek_callback = on_seek
        self._is_playing = False
        self._dragging = False
        self._total_duration: float | None = None  # Audio duration in seconds
        self._current_position: float = 0.0  # Current playback position in seconds
        self._last_tick = 0.0  # time.monotonic() of the last position advance
        self._tick_job: str | None = None  # pending after() id
        self._play_icon: tk.PhotoImage | None = None  # Play icon
        self._pause_icon: tk.PhotoImage | None = None  # Pause icon

        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.columnconfigure(2, weight=0, minsize=self.TIME_LABEL_WIDTH)
        self.rowconfigure(0, weight=1)  # lets children center vertically in the 30px

        self._create_play_pause_button()
        self._create_progress_bar()
        self._create_time_label()
        self._refresh()

    # ---------- construction ----------

    def _create_play_pause_button(self) -> None:
        """Create play/pause toggle button.

        - tkinter PhotoImage from SVG (24x24px, white)
        - Centered vertically within 30px height
        - Click toggles playback state
        - Calls self.play() or self.pause() based on current state
        """
        self._play_icon = tk.PhotoImage(data=self._PLAY_SVG.format(color=self.WHITE))
        self._pause_icon = tk.PhotoImage(data=self._PAUSE_SVG.format(color=self.WHITE))
        self._play_button = ctk.CTkButton(
            self,
            text="",
            width=self.BUTTON_WIDTH,
            height=self.SCRUBBER_HEIGHT - 2,
            command=self._on_play_pause_click,
        )
        self._play_button.grid(row=0, column=0, padx=self.SPACING)
        self._show_icon(self._play_icon)

    def _create_progress_bar(self) -> None:
        """Create white progress bar with rounded corners and a red playhead.

        - 3px height white bar, 4px rounded corners
        - Fills 0% to 100% based on current_position / total_duration
        - Red playhead line marks the current position
        - Click and drag to seek (bar, its container and the playhead all accept it, since
          a 3px bar alone is a poor click target)

        Layout:
            - CTkFrame (transparent, weight=1)
                - CTkProgressBar (height=3, corner_radius=4)
                - CTkFrame playhead, place()d at relx=fraction
        """
        self._bar_frame = ctk.CTkFrame(
            self, fg_color="transparent", corner_radius=0, height=self.SCRUBBER_HEIGHT
        )
        self._bar_frame.grid(row=0, column=1, sticky="nsew", padx=(0, self.SPACING))
        self._bar_frame.columnconfigure(0, weight=1)
        self._bar_frame.rowconfigure(0, weight=1)

        # CTkProgressBar rejects fg_color="transparent" (ValueError), so use the parent's
        # own background color, which looks identical.
        self._bar = ctk.CTkProgressBar(
            self._bar_frame,
            height=self.BAR_HEIGHT,
            corner_radius=self.BAR_CORNER_RADIUS,
            border_width=0,
            fg_color=self.cget("bg"),
            progress_color=self.WHITE,
        )
        self._bar.set(0)
        self._bar.grid(row=0, column=0, sticky="ew")

        # Created after the bar so it stacks on top of it.
        self._playhead = ctk.CTkFrame(
            self._bar_frame,
            width=self.PLAYHEAD_WIDTH,
            height=self.PLAYHEAD_HEIGHT,
            corner_radius=self.PLAYHEAD_WIDTH // 2,
            fg_color=self.RED,
        )
        self._playhead.place(relx=0.0, rely=0.5, anchor="center")

        for widget in (self._bar_frame, self._bar, self._playhead):
            widget.bind("<Button-1>", self._on_mouse_down, add="+")
            widget.bind("<B1-Motion>", self._on_mouse_drag, add="+")
            widget.bind("<ButtonRelease-1>", self._on_mouse_up, add="+")

    def _create_time_label(self) -> None:
        """Create time label showing current/total duration.

        Format: "MM:SS/MM:SS" (e.g., "00:12/01:23")
        - Right-aligned (column 2 has a TIME_LABEL_WIDTH minimum and grows with the text)
        - Black text for contrast
        - Updates on seek and during playback
        """
        self._time_label = ctk.CTkLabel(self, text="", text_color=self.BLACK, anchor="e")
        self._time_label.grid(row=0, column=2, sticky="e", padx=(0, self.SPACING))

    def _show_icon(self, icon: tk.PhotoImage) -> None:
        """Put an icon on the button."""
        self._play_button.configure(image=icon)

    # ---------- mouse interaction ----------

    def _position_from_event(self, event) -> float | None:
        """Map a mouse event to seconds along the bar, or None if there's nothing to seek.

        Uses root coordinates so it works whichever widget got the event, and keeps
        working while the pointer is dragged past either end of the bar (clamped).
        """
        width = self._bar.winfo_width()
        if not self._total_duration or width <= 1:
            return None
        fraction = (event.x_root - self._bar.winfo_rootx()) / width
        return max(0.0, min(1.0, fraction)) * self._total_duration

    def _on_mouse_down(self, event) -> None:
        """Handle mouse button press for seeking.

        Args:
            event: tk.Event with x position

        Logic:
            - Jump to the clicked position
            - Start drag state
            - If not playing, start playback
        """
        seconds = self._position_from_event(event)
        if seconds is None:
            return
        self._dragging = True
        was_playing = self._is_playing
        # When we're about to call play(), it reports the position itself; don't tell the
        # host twice.
        self._on_seek(seconds, notify=was_playing)
        if not was_playing:
            self.play()

    def _on_mouse_drag(self, event) -> None:
        """Handle mouse drag for precise seeking.

        Args:
            event: tk.Event with x position

        Logic:
            - Map pointer x to a position on the bar (absolute, so click and drag agree)
            - Update _current_position, progress bar and time label
            - Call on_seek callback
        """
        if not self._dragging:
            return
        seconds = self._position_from_event(event)
        if seconds is not None:
            self._on_seek(seconds)

    def _on_mouse_up(self, event) -> None:
        """Handle mouse button release.

        Args:
            event: tk.Event

        Logic:
            - Stop drag state
            - Clamp position to valid range
            - Resume the playback clock from the dropped position
        """
        if not self._dragging:
            return
        self._dragging = False
        self._current_position = self._clamp_position(self._current_position)
        if self._is_playing:
            self._last_tick = time.monotonic()

    def _on_play_pause_click(self) -> None:
        """Play/Pause button handler: toggle, restarting from 0 if the audio had finished."""
        if self._is_playing:
            self.pause()
            return
        if self._total_duration and self._current_position >= self._total_duration:
            self._current_position = 0.0
        self.play()

    # ---------- playback control ----------

    def play(self) -> None:
        """Start audio playback.

        Logic:
            - Set _is_playing = True
            - Start the after() loop that advances position and refreshes the display
            - Report the starting position through on_seek
            - Does nothing if already playing or no duration has been set
        """
        if self._is_playing or not self._total_duration:
            return
        self._is_playing = True
        self._show_icon(self._pause_icon)
        self._schedule_ticks()
        self._refresh()
        self._notify_seek()

    def pause(self) -> None:
        """Pause audio playback.

        Logic:
            - Set _is_playing = False
            - Stop playback timer/loop
            - Keep current position in _current_position
        """
        self._is_playing = False
        self._cancel_ticks()
        self._show_icon(self._play_icon)

    def stop(self) -> None:
        """Stop playback and reset to beginning.

        Logic:
            - Set _is_playing = False
            - Set _current_position = 0
            - Reset progress bar to 0%
            - Reset time label to "00:00/total"
        """
        self._is_playing = False
        self._dragging = False
        self._cancel_ticks()
        self._current_position = 0.0
        self._show_icon(self._play_icon)
        self._refresh()

    def set_position(self, fraction: float) -> None:
        """Set playback position as fraction of total duration.

        Args:
            fraction: Float between 0.0 (start) and 1.0 (end)

        Logic:
            - Clamp fraction to [0.0, 1.0]
            - Calculate _current_position = fraction * total_duration
            - Update progress bar and time label
            - Call on_seek callback
        """
        fraction = max(0.0, min(1.0, fraction))
        self._on_seek(fraction * (self._total_duration or 0.0))

    def set_duration(self, duration: float) -> None:
        """Set total audio duration.

        Args:
            duration: Total duration in seconds

        Logic:
            - Set _total_duration = duration
            - Update time label to show "00:00/duration"
            - If position > duration, clamp to duration
        """
        self._total_duration = max(0.0, float(duration))
        self._current_position = self._clamp_position(self._current_position)
        self._refresh()

    def update_position(self, position: float) -> None:
        """Update current playback position (called during playback).

        For a host that owns the real audio clock. Does not fire on_seek, and is ignored
        while the user is dragging so it can't fight the pointer.

        Args:
            position: Current position in seconds
        """
        if self._dragging:
            return
        self._current_position = self._clamp_position(position)
        if self._is_playing:
            self._last_tick = time.monotonic()  # don't double-count the time since last tick
        self._refresh()

    # ---------- formatting ----------

    def _format_time(self, seconds: float) -> str:
        """Format seconds as MM:SS (truncated, not rounded), e.g. 72.9 -> "01:12"."""
        return fmt(max(0.0, seconds))

    def _get_time_label_text(self) -> str:
        """Get current time label text.

        Returns:
            "MM:SS/MM:SS" format (current/total)
        """
        current = self._format_time(self._current_position)
        total = self._format_time(self._total_duration or 0.0)
        return f"{current}/{total}"

    # ---------- internals ----------

    def _on_seek(self, seconds: float, notify: bool = True) -> None:
        """Move to a new position on the user's behalf (click, drag, set_position).

        Logic:
            - Update _current_position (clamped)
            - Update progress bar and time label
            - Restart the tick baseline so playback continues from the new spot
            - Tell the host through the on_seek callback (unless notify=False)
        """
        self._current_position = self._clamp_position(seconds)
        if self._is_playing:
            self._last_tick = time.monotonic()
        self._refresh()
        if notify:
            self._notify_seek()

    def _notify_seek(self) -> None:
        if self._seek_callback is not None:
            self._seek_callback(self._current_position)

    def _schedule_ticks(self) -> None:
        self._cancel_ticks()
        self._last_tick = time.monotonic()
        self._tick_job = self.after(self.TICK_MS, self._update_progress)

    def _cancel_ticks(self) -> None:
        if self._tick_job is not None:
            self.after_cancel(self._tick_job)
            self._tick_job = None

    def _update_progress(self) -> None:
        """One step of the playback loop; runs via after() while playing.

        Logic:
            - Advance position by the wall-clock time since the last step (frozen while the
              user is dragging)
            - Update progress bar and time label
            - At the end of the audio, stop (position stays at the end); otherwise reschedule
        """
        self._tick_job = None
        if not self._is_playing:
            return
        now = time.monotonic()
        if not self._dragging:
            self._current_position = self._clamp_position(
                self._current_position + (now - self._last_tick)
            )
        self._last_tick = now
        self._refresh()
        if self._current_position >= (self._total_duration or 0.0):
            self._is_playing = False
            self._show_icon(self._play_icon)
            return
        self._tick_job = self.after(self.TICK_MS, self._update_progress)

    def _update_time_label(self) -> None:
        """Update time label display."""
        self._time_label.configure(text=self._get_time_label_text())

    def _update_progress_bar(self) -> None:
        """Update progress bar fill and playhead from the current position."""
        duration = self._total_duration
        fraction = self._current_position / duration if duration else 0.0
        fraction = max(0.0, min(1.0, fraction))
        self._bar.set(fraction)
        self._playhead.place(relx=fraction, rely=0.5, anchor="center")

    def _clamp_position(self, position: float) -> float:
        """Clamp position to valid range [0, total_duration].

        Args:
            position: Position in seconds

        Returns:
            Clamped position in seconds (always 0 until a duration is set)
        """
        return max(0.0, min(self._total_duration or 0.0, position))

    def _refresh(self) -> None:
        """Refresh all displays: progress bar and time label."""
        self._update_progress_bar()
        self._update_time_label()

    # ---------- public accessors ----------

    def get_position(self) -> float:
        """Get current playback position.

        Returns:
            Current position in seconds
        """
        return self._current_position

    def get_duration(self) -> float | None:
        """Get total audio duration.

        Returns:
            Total duration in seconds, or None if not set
        """
        return self._total_duration

    def reset(self) -> None:
        """Reset scrubber to initial state (no audio loaded).

        Logic:
            - Set _is_playing = False
            - Clear duration and set _current_position = 0
            - Reset progress bar to 0%
            - Reset time label to "00:00/00:00"
        """
        self._is_playing = False
        self._dragging = False
        self._cancel_ticks()
        self._total_duration = None
        self._current_position = 0.0
        self._show_icon(self._play_icon)
        self._refresh()

    def show(self) -> None:
        """Show the Scrubber widget (restores the row/column it had before hide())."""
        self.grid(sticky="ew")

    def hide(self) -> None:
        """Hide the Scrubber widget."""
        self.grid_remove()

    def destroy(self) -> None:
        self._cancel_ticks()  # a pending after() callback would otherwise fire on a dead widget
        super().destroy()
