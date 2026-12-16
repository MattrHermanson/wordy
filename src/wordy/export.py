"""Transcript export in plain text, Markdown, SRT, and WebVTT.

Every renderer walks the session's bubbles the same way; only the framing differs. Cue
times are inherent to SRT/VTT, so `include_timestamps` only applies to text and Markdown.
"""

import os

from wordy.utils import fmt

EXPORT_FORMATS = ("txt", "md", "srt", "vtt")
FORMAT_EXTENSIONS = {"txt": ".txt", "md": ".md", "srt": ".srt", "vtt": ".vtt"}
FORMAT_FILETYPES = {
    "txt": ("Text files", "*.txt"),
    "md": ("Markdown files", "*.md"),
    "srt": ("SubRip subtitles", "*.srt"),
    "vtt": ("WebVTT subtitles", "*.vtt"),
}


def _fmt_srt_time(seconds: float) -> str:
    """SRT timestamps are HH:MM:SS,mmm (comma before the milliseconds)."""
    total_ms = max(0, round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _fmt_vtt_time(seconds: float) -> str:
    """VTT timestamps are HH:MM:SS.mmm (period before the milliseconds)."""
    total_ms = max(0, round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


class ExportManager:
    def __init__(
        self,
        session_manager,
        export_path: str | None = None,
        *,
        format: str = "txt",
        include_speakers: bool = True,
        include_timestamps: bool = True,
    ) -> None:
        if format not in EXPORT_FORMATS:
            raise ValueError(f"Unknown export format {format!r}; use one of {EXPORT_FORMATS}")
        self.session_manager = session_manager
        self._custom_export_path = export_path
        self._format = format
        self._include_speakers = include_speakers
        self._include_timestamps = include_timestamps

    def generate_export_path(self, source_path: str) -> str:
        parent = os.path.dirname(source_path)
        name = os.path.basename(source_path)
        name_without_ext, _ = os.path.splitext(name)
        return os.path.join(parent, f"{name_without_ext}{FORMAT_EXTENSIONS[self._format]}")

    def _validate_session(self) -> bool:
        if not self.session_manager:
            return False

        return bool(self.session_manager.bubbles)

    def export(self) -> bool:
        """Write the transcript in the chosen format. Returns whether the file was written."""
        if not self._validate_session():
            return False

        if self._custom_export_path:
            output_path = self._custom_export_path
        else:
            source_path = self.session_manager.source_path
            output_path = self.generate_export_path(source_path)

        renderer = {
            "txt": self._render_txt,
            "md": self._render_md,
            "srt": self._render_srt,
            "vtt": self._render_vtt,
        }[self._format]

        try:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(renderer())
            return True
        except OSError as e:
            print(f"Error exporting transcript: {e}")
            return False

    def _turns(self):
        """(display name, start, end, text) for each bubble, in order."""
        for bubble in self.session_manager.bubbles:
            speaker_id = bubble.get("speaker", "")
            display_name = self.session_manager.get_speaker_display_name(speaker_id)
            yield (
                display_name,
                bubble.get("start", 0.0),
                bubble.get("end", 0.0),
                bubble.get("text", ""),
            )

    def _render_txt(self) -> str:
        """Speaker-headed paragraphs, one per turn: `Speaker A (MM:SS)`."""
        parts = []
        for name, _start, end, text in self._turns():
            header = []
            if self._include_speakers:
                header.append(f"Speaker {name}")
            if self._include_timestamps:
                header.append(f"({fmt(end)})")
            if header:
                parts.append(" ".join(header))
            parts.append(text)
            parts.append("")
        return "\n".join(parts)

    def _render_md(self) -> str:
        """Markdown with one section per speaker turn."""
        parts = ["# Transcript", ""]
        for name, _start, end, text in self._turns():
            if self._include_speakers and self._include_timestamps:
                parts.append(f"### {name} — {fmt(end)}")
            elif self._include_speakers:
                parts.append(f"### {name}")
            elif self._include_timestamps:
                parts.append(f"*{fmt(end)}*")
            parts.append(text)
            parts.append("")
        return "\n".join(parts)

    def _render_srt(self) -> str:
        """SubRip subtitles, one cue per speaker turn."""
        parts = []
        for index, (name, start, end, text) in enumerate(self._turns(), start=1):
            body = f"Speaker {name}: {text}" if self._include_speakers else text
            parts.append(f"{index}\n{_fmt_srt_time(start)} --> {_fmt_srt_time(end)}\n{body}\n")
        return "\n".join(parts)

    def _render_vtt(self) -> str:
        """WebVTT subtitles, one cue per speaker turn."""
        parts = ["WEBVTT", ""]
        for name, start, end, text in self._turns():
            body = f"Speaker {name}: {text}" if self._include_speakers else text
            parts.append(f"{_fmt_vtt_time(start)} --> {_fmt_vtt_time(end)}\n{body}\n")
        return "\n".join(parts)
