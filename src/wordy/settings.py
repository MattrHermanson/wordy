"""Declarative user settings: definitions, validation, defaults, and JSON persistence."""

import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import platformdirs

SETTINGS_VERSION = 1


@dataclass(frozen=True)
class Choice:
    label: str
    value: str


@dataclass(frozen=True)
class Page:
    id: str
    title: str


@dataclass(frozen=True)
class Setting:
    key: str
    page: str
    label: str
    description: str
    kind: str  # "choice", "bool", or "output_device"
    default: str | bool
    choices: tuple[Choice, ...] = ()

    def validate(self, value: Any) -> Any:
        if self.kind == "choice":
            allowed = {choice.value for choice in self.choices}
            if not isinstance(value, str) or value not in allowed:
                raise ValueError(f"{self.key!r} must be one of {sorted(allowed)}, got {value!r}")
            return value
        if self.kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{self.key!r} must be a boolean, got {value!r}")
            return value
        if self.kind == "output_device":
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{self.key!r} must be a non-empty device name, got {value!r}")
            return value
        raise ValueError(f"Unknown kind {self.kind!r} for setting {self.key!r}")


PAGES: tuple[Page, ...] = (
    Page("general", "General"),
    Page("advanced", "Advanced"),
)

SETTINGS: tuple[Setting, ...] = (
    Setting(
        key="appearance_mode",
        page="general",
        label="Mode",
        description="Choose whether Wordy follows your system appearance or stays light or dark.",
        kind="choice",
        default="system",
        choices=(
            Choice("System", "system"),
            Choice("Light", "light"),
            Choice("Dark", "dark"),
        ),
    ),
    Setting(
        key="processing_device",
        page="general",
        label="Processing device",
        description=(
            "Automatically use an available GPU or always run transcription on the CPU. "
            "Applies to new transcriptions."
        ),
        kind="choice",
        default="auto",
        choices=(
            Choice("Automatic", "auto"),
            Choice("CPU", "cpu"),
        ),
    ),
    Setting(
        key="playback_context",
        page="general",
        label="Playback context",
        description="Seconds of audio added before and after right-click playback.",
        kind="choice",
        default="0.5",
        choices=(
            Choice("Off", "0"),
            Choice("0.25 seconds", "0.25"),
            Choice("0.5 seconds", "0.5"),
            Choice("1 second", "1"),
        ),
    ),
    Setting(
        key="text_size",
        page="general",
        label="Text size",
        description="Adjust the size of transcript text and interface labels.",
        kind="choice",
        default="medium",
        choices=(
            Choice("Small", "small"),
            Choice("Medium", "medium"),
            Choice("Large", "large"),
        ),
    ),
    Setting(
        key="audio_output_device",
        page="general",
        label="Audio output device",
        description=(
            "Output used for new playback. A missing device falls back to the system default."
        ),
        kind="output_device",
        default="default",
    ),
    Setting(
        key="whisper_batch_size",
        page="advanced",
        label="Whisper batch size",
        description=(
            "Number of audio chunks processed together. Larger values may be faster but use "
            "more memory. Applies to new transcriptions."
        ),
        kind="choice",
        default="8",
        choices=(
            Choice("4", "4"),
            Choice("8", "8"),
            Choice("16", "16"),
        ),
    ),
    Setting(
        key="export_include_speakers",
        page="advanced",
        label="Include speaker names",
        description="Start each exported turn with the speaker's name.",
        kind="bool",
        default=True,
    ),
    Setting(
        key="export_include_timestamps",
        page="advanced",
        label="Include timestamps",
        description="Include each turn's end time in MM:SS in exported transcripts.",
        kind="bool",
        default=True,
    ),
)

PAGES_BY_ID = {page.id: page for page in PAGES}
SETTINGS_BY_KEY = {setting.key: setting for setting in SETTINGS}


def _validate_registry() -> None:
    if len(PAGES_BY_ID) != len(PAGES):
        raise ValueError("Settings page IDs must be unique")
    if len(SETTINGS_BY_KEY) != len(SETTINGS):
        raise ValueError("Setting keys must be unique")
    for setting in SETTINGS:
        if setting.page not in PAGES_BY_ID:
            raise ValueError(f"Setting {setting.key!r} uses unknown page {setting.page!r}")
        setting.validate(setting.default)


_validate_registry()


class SettingsStore:
    """Validated setting values, saved atomically as JSON and observable by key."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            path = Path(platformdirs.user_config_dir("Wordy")) / "settings.json"
        self.path = Path(path)
        self._values: dict[str, Any] = {setting.key: setting.default for setting in SETTINGS}
        self._listeners: dict[str, list[Callable[[Any], None]]] = {}

    @classmethod
    def load(cls, path: Path | None = None) -> SettingsStore:
        """Load saved values over defaults; bad or missing data leaves defaults in place."""
        store = cls(path)
        if not store.path.exists():
            return store
        try:
            raw = json.loads(store.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Could not load settings from {store.path}: {exc}")
            return store
        values = raw.get("values") if isinstance(raw, dict) else None
        if not isinstance(values, dict):
            print(f"Ignoring malformed settings file at {store.path}")
            return store
        for setting in SETTINGS:
            if setting.key not in values:
                continue
            try:
                store._values[setting.key] = setting.validate(values[setting.key])
            except ValueError as exc:
                print(f"Ignoring invalid setting {setting.key!r}: {exc}")
        return store

    def get(self, key: str) -> Any:
        if key not in SETTINGS_BY_KEY:
            raise KeyError(f"Unknown setting: {key!r}")
        return self._values[key]

    def set(self, key: str, value: Any) -> bool:
        """Validate, persist, and notify listeners. Returns whether the value changed."""
        if key not in SETTINGS_BY_KEY:
            raise KeyError(f"Unknown setting: {key!r}")
        validated = SETTINGS_BY_KEY[key].validate(value)
        previous = self._values[key]
        if previous == validated:
            return False
        self._values[key] = validated
        try:
            self.save()
        except OSError:
            self._values[key] = previous
            raise
        for callback in tuple(self._listeners.get(key, ())):
            callback(validated)
        return True

    def subscribe(self, key: str, callback: Callable[[Any], None]) -> None:
        if key not in SETTINGS_BY_KEY:
            raise KeyError(f"Unknown setting: {key!r}")
        self._listeners.setdefault(key, []).append(callback)

    def save(self) -> None:
        """Atomically write all values (temp file in the same directory, then os.replace)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": SETTINGS_VERSION, "values": self._values}
        fd, temp_path = tempfile.mkstemp(
            prefix="settings_", suffix=".json", dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            os.replace(temp_path, self.path)
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise
