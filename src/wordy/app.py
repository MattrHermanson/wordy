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
import sys
import threading
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, simpledialog

from wordy.audio_io import load_audio
from wordy.config import SAMPLE_RATE, pick_device
from wordy.export import ExportManager
from wordy.playback import PlaybackManager
from wordy.session import SessionManager

STAGES = ["decode", "transcribe", "diarize", "ready"]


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

        self._build_menu()
        self._build_ui()
        self._render_stages()
        self.protocol("WM_DELETE_WINDOW", self.on_quit)
        self.after(200, self._tick)

    # ---------- layout ----------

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
        self.bind(f"<{mod}-o>", lambda e: self.on_open())
        self.bind(f"<{mod}-e>", lambda e: self.on_export())
        self.bind(f"<{mod}-q>", lambda e: self.on_quit())

    def _build_ui(self) -> None:
        self.status = tk.Label(self, text="File > Open File to choose audio", anchor="w")
        self.status.pack(fill="x")
        self.stage_line = tk.Label(self, anchor="w")
        self.stage_line.pack(fill="x")

        # Everything that's only useful once a file is open
        self.content = tk.Frame(self)

        # main Frame
        body = tk.Frame(self.content)
        body.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(body)
        scroll = tk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        # chat Frame added to canvas
        self.chat = tk.Frame(self.canvas)
        window = self.canvas.create_window((0, 0), window=self.chat, anchor="nw")
        self.chat.bind(
            "<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(seq, self._on_wheel)

        bar = tk.Frame(self.content)
        bar.pack(fill="x")
        tk.Button(bar, text="Play", command=self.on_play).pack(side="left")
        tk.Button(bar, text="Pause", command=self.on_pause).pack(side="left")
        tk.Button(bar, text="Stop", command=self.on_stop).pack(side="left")
        self.scrubber = tk.Scale(
            bar, from_=0, to=1, orient="horizontal", showvalue=False, resolution=0.01
        )
        self.scrubber.pack(side="left", fill="x", expand=True)
        self.scrubber.bind("<ButtonPress-1>", lambda e: setattr(self, "_dragging", True))
        self.scrubber.bind("<ButtonRelease-1>", self._on_scrub_release)
        self.time_label = tk.Label(bar, text="00:00 / 00:00")
        self.time_label.pack(side="left")

        # Landing page button (visible when no file is open)
        self._build_landing_page()
        self._update_landing_visibility()  # set the correct initial state

    def _build_landing_page(self) -> None:
        """Build centered landing page button for empty state."""
        self.landing_frame = tk.Frame(self)
        self.landing_button = tk.Button(
            self.landing_frame,
            text="Open File",
            command=self.on_open,
            font=("Arial", 16),
            padx=40,
            pady=20,
        )
        self.landing_button.pack(expand=True)  # no fill -> stays centered

    def _update_landing_visibility(self) -> None:
        """Show the landing page when no file is open, otherwise the editor."""
        if self.session is None:
            self.content.pack_forget()
            self.landing_frame.pack(expand=True, fill="both")
        else:
            self.landing_frame.pack_forget()
            self.content.pack(expand=True, fill="both")

    def _on_wheel(self, event) -> None:
        if event.num == 4:
            step = -1
        elif event.num == 5:
            step = 1
        else:
            step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step, "units")

    # ---------- open / pipeline ----------

    def on_open(self) -> None:
        if self.busy:
            return
        path = filedialog.askopenfilename(
            title="Open Audio File", filetypes=[("Audio files", "*.wav *.mp3 *.ogg *.flac")]
        )
        if not path:
            return
        self._commit_all_edits()
        if self.playback:
            self.playback.stop()

        self.session = SessionManager(path, {"sample_rate": SAMPLE_RATE, "duration": 0.0})
        has_saved_session = self.session.load()
        self._stage_status = {s: "queued" for s in STAGES}
        if has_saved_session:
            self._stage_status.update(transcribe="done", diarize="done")
        self._render_stages()

        self.busy = True
        self.status.configure(text=f"Working on {path} ...")
        self._start_worker(path, need_transcribe=not has_saved_session)
        self._update_landing_visibility()
        self.after(100, self._poll)

    def _start_worker(self, path: str, need_transcribe: bool) -> None:
        q, force_cpu = self._q, self.force_cpu

        def work() -> None:
            try:
                q.put(("stage", "decode", "active"))
                audio = load_audio(path)
                q.put(("stage", "decode", "done"))
                result = None
                if need_transcribe:
                    from wordy.transcribe import transcribe  # heavy imports, only when needed

                    device = pick_device(force_cpu)
                    result = transcribe(
                        audio, device, on_stage_status=lambda s, st: q.put(("stage", s, st))
                    )
                q.put(("done", audio, result))
            except Exception:
                q.put(("error", traceback.format_exc()))

        threading.Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        """UI-thread side of the worker queue."""
        try:
            while True:
                msg = self._q.get_nowait()
                if msg[0] == "stage":
                    self._stage_status[msg[1]] = msg[2]
                    self._render_stages()
                elif msg[0] == "done":
                    self._finish(msg[1], msg[2])
                    return
                elif msg[0] == "error":
                    self.busy = False
                    self.session = None  # no usable file loaded
                    self._update_landing_visibility()
                    self.status.configure(text="Failed")
                    messagebox.showerror("Failed", msg[1])
                    return
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _finish(self, audio, result) -> None:
        s = self.session
        self.playback = PlaybackManager(audio, SAMPLE_RATE)
        if result is not None:
            s.bubbles = result["bubbles"]
            s.speakers = result["speakers"]
        s.duration = self.playback.duration
        s.save()

        self.scrubber.configure(to=max(self.playback.duration, 0.01))
        self.scrubber.set(0)
        self._render_bubbles()
        self._stage_status["ready"] = "done"
        self._render_stages()
        self.status.configure(text=f"{s.source_path}  ({len(s.bubbles)} bubbles)")
        self.busy = False

    def _render_stages(self) -> None:
        self.stage_line.configure(text="   ".join(f"{s}: {self._stage_status[s]}" for s in STAGES))

    # ---------- transcript ----------

    def _render_bubbles(self) -> None:
        for w in self.chat.winfo_children():
            w.destroy()
        self._text_widgets = []

        for i, b in enumerate(self.session.bubbles):
            name = self.session.get_speaker_display_name(b["speaker"])
            row = tk.Frame(self.chat, bd=1, relief="solid")
            row.pack(fill="x", pady=2)

            head = tk.Frame(row)
            head.pack(fill="x")
            tk.Button(
                head, text=f"Speaker {name}", command=lambda sid=b["speaker"]: self._rename(sid)
            ).pack(side="left")
            tk.Label(head, text=f"{fmt(b['start'])} - {fmt(b['end'])}").pack(side="left")
            tk.Button(head, text="Play", command=lambda i=i: self._play_bubble(i)).pack(side="left")

            text = tk.Text(row, wrap="word", height=max(1, len(b["text"]) // 80 + 1))
            text.insert("1.0", b["text"])
            text.pack(fill="x")
            text.bind("<FocusOut>", lambda e, i=i: self._commit_edit(i))
            self._text_widgets.append(text)

    def _commit_edit(self, i: int) -> None:
        if not self.session or i >= len(self._text_widgets) or i >= len(self.session.bubbles):
            return
        new = self._text_widgets[i].get("1.0", "end-1c")
        if new != self.session.bubbles[i]["text"]:
            self.session.update_bubble(i, text=new, edited=True)
            self.session.mark_dirty()

    def _commit_all_edits(self) -> None:
        for i in range(len(self._text_widgets)):
            self._commit_edit(i)

    def _rename(self, speaker_id: str) -> None:
        current = self.session.get_speaker_display_name(speaker_id)
        new = simpledialog.askstring(
            "Rename speaker", f"New name for {current}:", initialvalue=current, parent=self
        )
        if new and new.strip() and new.strip() != current:
            self._commit_all_edits()  # re-render destroys the text widgets
            self.session.update_speaker_name(speaker_id, new.strip())
            self.session.save()
            self._render_bubbles()

    # ---------- playback ----------

    def _play_bubble(self, i: int) -> None:
        if self.playback:
            b = self.session.bubbles[i]
            self.playback.play(b["start"], b["end"])

    def on_play(self) -> None:
        if not self.playback:
            return
        start = self.scrubber.get()
        if start >= self.playback.duration - 0.05:
            start = 0.0
        self.playback.play(start)

    def on_pause(self) -> None:
        if self.playback:
            self.playback.stop()  # position is kept; Play resumes from the scrubber
            self.scrubber.set(self.playback.position())

    def on_stop(self) -> None:
        if self.playback:
            self.playback.stop()
            self.scrubber.set(0)

    def _on_scrub_release(self, event=None) -> None:
        self._dragging = False
        if self.playback and self.playback.is_playing:
            self.playback.play(self.scrubber.get())

    def _tick(self) -> None:
        """Move the scrubber while audio plays; keep the time label current."""
        if self.playback:
            if self.playback.is_playing and not self._dragging:
                self.scrubber.set(self.playback.position())
            self.time_label.configure(
                text=f"{fmt(self.scrubber.get())} / {fmt(self.playback.duration)}"
            )
        self.after(200, self._tick)

    # ---------- export / quit ----------

    def on_export(self) -> None:
        if not self.session or not self.session.bubbles:
            messagebox.showerror("Export failed", "Nothing to export yet.")
            return
        self._commit_all_edits()

        # Generate default filename from audio stem
        audio_stem = self.session.source_path.rsplit("/", 1)[-1]
        name_without_ext, _ = audio_stem.rsplit(".", 1)
        default_name = f"{name_without_ext}.txt"

        # Use last_export_dir or default to current directory
        initial_dir = self._last_export_dir or "."

        # Show save dialog
        export_path = filedialog.asksaveasfilename(
            title="Export to .txt",
            initialdir=initial_dir,
            initialfile=default_name,
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )

        # If user canceled, silently do nothing
        if not export_path:
            return

        # Export to the chosen path
        exporter = ExportManager(self.session, export_path)
        if exporter.export_to_text():
            # Update last_export_dir for next time
            self._last_export_dir = os.path.dirname(export_path)
            messagebox.showinfo("Exported", f"Wrote {export_path}")
        else:
            messagebox.showerror("Export failed", "Could not write the .txt file.")

    def on_quit(self) -> None:
        self._commit_all_edits()
        if self.playback:
            self.playback.stop()
        if self.session and self.session.is_dirty():
            self.session.flush()
        self.destroy()
