"""Export module for Wordy transcription sessions.

Generates .txt files from transcription sessions matching the format
in sample/call-text.txt.
"""

import os


class ExportManager:
    """Manages export functionality for Wordy transcription sessions."""

    def __init__(self, session_manager, export_path: str | None = None) -> None:
        """
        Initialize export manager with session manager.

        Args:
            session_manager: SessionManager instance containing bubbles and speakers
            export_path: Optional custom export path. If None, uses default location.
        """
        self.session_manager = session_manager
        self._custom_export_path = export_path

    def generate_export_path(self, source_path: str) -> str:
        """
        Generate path for export file next to source audio.

        Args:
            source_path: Path to source audio file

        Returns:
            Path to export .txt file
        """
        parent = os.path.dirname(source_path)
        name = os.path.basename(source_path)
        name_without_ext, _ = os.path.splitext(name)
        return os.path.join(parent, f"{name_without_ext}.txt")

    def _format_timestamp(self, seconds: float) -> str:
        """
        Format seconds as MM:SS string.

        Args:
            seconds: Time in seconds

        Returns:
            Formatted time string (e.g., "00:05")
        """
        mm, ss = divmod(int(seconds), 60)
        return f"{mm:02d}:{ss:02d}"

    def _validate_session(self) -> bool:
        """
        Validate session has required data for export.

        Returns:
            True if session is valid for export
        """
        if not self.session_manager:
            return False

        return bool(self.session_manager.bubbles)

    def export_to_text(self) -> bool:
        """
        Export transcription to .txt file.

        Format:
        - Each bubble has "Speaker <name> (MM:SS)" header
        - Bubble text on next line
        - Blank line between blocks

        Returns:
            True if export successful, False otherwise
        """
        if not self._validate_session():
            return False

        if self._custom_export_path:
            output_path = self._custom_export_path
        else:
            source_path = self.session_manager.source_path
            output_path = self.generate_export_path(source_path)

        try:
            with open(output_path, "w", encoding="utf-8") as f:
                for i, bubble in enumerate(self.session_manager.bubbles):
                    speaker_id = bubble.get("speaker", "")
                    display_name = self.session_manager.get_speaker_display_name(speaker_id)
                    end_time = bubble.get("end", 0.0)

                    # Write header line
                    f.write(f"Speaker {display_name} ({self._format_timestamp(end_time)})\n")

                    # Write bubble text
                    text = bubble.get("text", "")
                    f.write(text + "\n")

                    # Blank line between blocks (and after last)
                    f.write("\n")

            return True

        except OSError as e:
            print(f"Error exporting to text: {e}")
            return False

    def get_export_path(self) -> str | None:
        """
        Get path to exported file.

        Returns:
            Path to exported file, or None if export failed
        """
        if not self._validate_session():
            return None

        if self._custom_export_path:
            return self._custom_export_path
        return self.generate_export_path(self.session_manager.source_path)
