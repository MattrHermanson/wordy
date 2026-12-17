"""Export wizard: pick a format and options, then save through the native file dialog."""

import os
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from wordy.app.theme import (
    RADIUS_CARD,
    RADIUS_CONTROL,
    font,
    theme,
)
from wordy.export import EXPORT_FORMATS, FORMAT_EXTENSIONS, FORMAT_FILETYPES, ExportManager

# (setting value, radio label, short description) shown in the format list.
FORMAT_CHOICES = (
    ("txt", "Plain text (.txt)", "Simple paragraphs, one per speaker turn."),
    ("md", "Markdown (.md)", "Structured headings for notes and docs."),
    ("srt", "Subtitles (.srt)", "Turn-by-turn subtitles for video players."),
    ("vtt", "WebVTT (.vtt)", "Web-standard subtitles for online players."),
)
SUBTITLE_FORMATS = ("srt", "vtt")  # cue times are inherent, so the timestamp toggle is off


class ExportDialog(ctk.CTkToplevel):
    """Small modal-ish dialog over the main window: format radios, content switches, export."""

    WIDTH = 480
    ROW_PAD = 8
    SECTION_GAP = 14

    def __init__(
        self, parent, session, settings, initial_dir: str | None = None, on_exported=None
    ) -> None:
        super().__init__(parent, fg_color=theme("background"))
        self._session = session
        self._settings = settings
        self._initial_dir = initial_dir or "."
        self._on_exported = on_exported

        self.title("Export Transcript")
        self.transient(parent)
        self.resizable(False, False)

        self._format_var = tk.StringVar(master=self, value=self._format_setting())
        self._speakers_var = tk.BooleanVar(
            master=self, value=bool(settings.get("export_include_speakers"))
        )
        self._timestamps_var = tk.BooleanVar(
            master=self, value=bool(settings.get("export_include_timestamps"))
        )
        self._format_var.trace_add("write", lambda *_: self._on_format_changed())

        self._build_content()
        self._on_format_changed()

        self.bind("<Escape>", lambda _event: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.lift()
        self.focus_set()

    def _format_setting(self) -> str:
        value = self._settings.get("export_format")
        return value if value in EXPORT_FORMATS else "txt"

    def _build_content(self) -> None:
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=24, pady=(18, 20))
        content.columnconfigure(0, weight=1)

        ctk.CTkLabel(
            content,
            text="Export transcript",
            font=font("heading"),
            anchor="w",
            text_color=theme("text"),
        ).grid(row=0, column=0, sticky="ew")

        source_name = os.path.basename(self._session.source_path)
        self._preview_label = ctk.CTkLabel(
            content,
            text="",
            font=font("meta"),
            anchor="w",
            text_color=theme("secondary"),
        )
        self._preview_label.grid(row=1, column=0, sticky="ew", pady=(2, self.SECTION_GAP))
        self._source_name = source_name

        formats = ctk.CTkFrame(content, corner_radius=RADIUS_CARD, fg_color=theme("surface"))
        formats.grid(row=2, column=0, sticky="ew")
        formats.columnconfigure(0, weight=1)
        for row, (value, label, description) in enumerate(FORMAT_CHOICES):
            self._build_format_row(formats, row, value, label, description)

        options = ctk.CTkFrame(content, fg_color="transparent")
        options.grid(row=3, column=0, sticky="ew", pady=(self.SECTION_GAP, 0))
        options.columnconfigure(0, weight=1)
        self._speakers_switch = self._build_option_switch(
            options, 0, "Include speaker names", self._speakers_var
        )
        self._timestamps_switch = self._build_option_switch(
            options, 1, "Include timestamps (text and Markdown only)", self._timestamps_var
        )

        buttons = ctk.CTkFrame(content, fg_color="transparent")
        buttons.grid(row=4, column=0, sticky="e", pady=(self.SECTION_GAP, 0))
        cancel = ctk.CTkButton(
            buttons,
            text="Cancel",
            width=96,
            corner_radius=RADIUS_CONTROL,
            font=font("ui"),
            fg_color="transparent",
            hover_color=theme("surface"),
            text_color=theme("text"),
            border_width=1,
            border_color=theme("rule_on_surface"),
            command=self.close,
        )
        cancel.pack(side="left", padx=(0, 8))
        export = ctk.CTkButton(
            buttons,
            text="Choose Location…",
            width=140,
            corner_radius=RADIUS_CONTROL,
            font=font("ui_strong"),
            fg_color=theme("primary"),
            hover_color=theme("secondary"),
            text_color=theme("background"),
            command=self._on_export,
        )
        export.pack(side="left")

    def _build_format_row(self, parent, row: int, value: str, label: str, description: str) -> None:
        radio = ctk.CTkRadioButton(
            parent,
            text=label,
            variable=self._format_var,
            value=value,
            corner_radius=RADIUS_CONTROL,
            font=font("ui"),
            fg_color=theme("primary"),
            hover_color=theme("secondary"),
            border_color=theme("rule_on_surface"),
            border_width_unchecked=2,
            text_color=theme("text"),
        )
        radio.grid(row=row * 2, column=0, sticky="w", padx=16, pady=(12 if row else 14, 0))
        ctk.CTkLabel(
            parent,
            text=description,
            font=font("meta"),
            anchor="w",
            justify="left",
            text_color=theme("secondary"),
        ).grid(row=row * 2 + 1, column=0, sticky="w", padx=(40, 16))

    def _build_option_switch(self, parent, row: int, label: str, variable: tk.Variable):
        row_frame = ctk.CTkFrame(parent, fg_color="transparent")
        row_frame.grid(row=row, column=0, sticky="ew", pady=(self.ROW_PAD // 2, 0))
        row_frame.columnconfigure(0, weight=1)
        ctk.CTkLabel(
            row_frame,
            text=label,
            font=font("ui"),
            anchor="w",
            text_color=theme("text"),
        ).grid(row=0, column=0, sticky="w")
        switch = ctk.CTkSwitch(
            row_frame,
            text="",
            width=36,
            variable=variable,
            fg_color=theme("surface"),
            progress_color=theme("accent"),
            button_color=theme("text"),
            button_hover_color=theme("text"),
        )
        # CTkSwitch defaults to width=100 and keeps a gap for its text label; collapse
        # both so the toggle itself sits against the right edge.
        switch.grid_columnconfigure(1, minsize=0)
        switch.grid_columnconfigure(2, weight=0)
        switch.grid(row=0, column=1, sticky="e")
        return switch

    def _selected_format(self) -> str:
        return self._format_var.get()

    def _on_format_changed(self) -> None:
        fmt = self._selected_format()
        stem = os.path.splitext(self._source_name)[0]
        self._preview_label.configure(
            text=f"{self._source_name}  →  {stem}{FORMAT_EXTENSIONS[fmt]}"
        )
        # Subtitle formats always carry cue times; the toggle would be misleading.
        self._timestamps_switch.configure(
            state="normal" if fmt not in SUBTITLE_FORMATS else "disabled"
        )

    def _on_export(self) -> None:
        fmt = self._selected_format()
        include_speakers = bool(self._speakers_var.get())
        include_timestamps = (
            bool(self._timestamps_var.get()) if fmt not in SUBTITLE_FORMATS else True
        )
        if not self._remember_choices(fmt, include_speakers, include_timestamps):
            return

        stem = os.path.splitext(self._source_name)[0]
        export_path = filedialog.asksaveasfilename(
            parent=self,
            title="Export transcript",
            initialdir=self._initial_dir,
            initialfile=f"{stem}{FORMAT_EXTENSIONS[fmt]}",
            filetypes=[FORMAT_FILETYPES[fmt], ("All files", "*.*")],
        )
        if not export_path:
            return  # keep the wizard open so the user can pick a different format

        exporter = ExportManager(
            self._session,
            export_path,
            format=fmt,
            include_speakers=include_speakers,
            include_timestamps=include_timestamps,
        )
        if exporter.export():
            if self._on_exported is not None:
                self._on_exported(export_path)
            messagebox.showinfo("Exported", f"Wrote {export_path}", parent=self)
            self.close()
        else:
            messagebox.showerror(
                "Export failed",
                f"Could not write {os.path.basename(export_path)}.",
                parent=self,
            )

    def _remember_choices(self, fmt: str, include_speakers: bool, include_timestamps: bool) -> bool:
        """Persist the wizard's choices as the settings defaults for next time."""
        try:
            # One atomic write for all three keys, not one full settings save per key.
            self._settings.set_many(
                {
                    "export_format": fmt,
                    "export_include_speakers": include_speakers,
                    "export_include_timestamps": include_timestamps,
                }
            )
            return True
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not save settings", str(exc), parent=self)
            return False

    def close(self) -> None:
        self.destroy()
