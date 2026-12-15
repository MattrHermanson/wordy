"""Writes .txt transcripts matching the format in sample/call-text.txt."""

import os

from wordy.utils import fmt


class ExportManager:
    def __init__(
        self,
        session_manager,
        export_path: str | None = None,
        *,
        include_speakers: bool = True,
        include_timestamps: bool = True,
    ) -> None:
        self.session_manager = session_manager
        self._custom_export_path = export_path
        self._include_speakers = include_speakers
        self._include_timestamps = include_timestamps

    def generate_export_path(self, source_path: str) -> str:
        parent = os.path.dirname(source_path)
        name = os.path.basename(source_path)
        name_without_ext, _ = os.path.splitext(name)
        return os.path.join(parent, f"{name_without_ext}.txt")

    def _validate_session(self) -> bool:
        if not self.session_manager:
            return False

        return bool(self.session_manager.bubbles)

    def export_to_text(self) -> bool:
        """Write edited, renamed transcript blocks, optionally with speaker names and timestamps."""
        if not self._validate_session():
            return False

        if self._custom_export_path:
            output_path = self._custom_export_path
        else:
            source_path = self.session_manager.source_path
            output_path = self.generate_export_path(source_path)

        try:
            with open(output_path, "w", encoding="utf-8") as f:
                for bubble in self.session_manager.bubbles:
                    speaker_id = bubble.get("speaker", "")
                    display_name = self.session_manager.get_speaker_display_name(speaker_id)
                    end_time = bubble.get("end", 0.0)

                    header = []
                    if self._include_speakers:
                        header.append(f"Speaker {display_name}")
                    if self._include_timestamps:
                        header.append(f"({fmt(end_time)})")
                    if header:
                        f.write(" ".join(header) + "\n")

                    text = bubble.get("text", "")
                    f.write(text + "\n")

                    f.write("\n")

            return True

        except OSError as e:
            print(f"Error exporting to text: {e}")
            return False
