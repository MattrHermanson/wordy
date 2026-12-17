"""Declarative user settings: definitions, validation, defaults, and JSON persistence."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import platformdirs

from wordy.utils import write_json_atomic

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
    Page("appearance", "Appearance"),
    Page("advanced", "Advanced"),
)

SETTINGS: tuple[Setting, ...] = (
    Setting(
        key="appearance_mode",
        page="appearance",
        label="Appearance",
        description="",
        kind="choice",
        default="system",
        choices=(
            Choice("System", "system"),
            Choice("Light", "light"),
            Choice("Dark", "dark"),
        ),
    ),
    Setting(
        key="gpu_accelerated",
        page="general",
        label="GPU accelerated",
        description=("Use your GPU to speed up transcription."),
        kind="bool",
        default=True,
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
        key="transition_curve",
        page="appearance",
        label="Animation",
        description=(
            "Easing used when the playhead and transcript move to a new position. Snappy starts "
            "quickly, natural eases in and out, and linear moves at a constant speed."
        ),
        kind="choice",
        default="natural",
        choices=(
            Choice("Snappy", "snappy"),
            Choice("Natural", "natural"),
            Choice("Linear", "linear"),
        ),
    ),
    Setting(
        key="text_size",
        page="appearance",
        label="Text size",
        description="",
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
        description="",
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
        default="4",
        choices=(
            Choice("4", "4"),
            Choice("8", "8"),
            Choice("16", "16"),
        ),
    ),
    Setting(
        key="whisper_num_beams",
        page="advanced",
        label="Whisper decoding beams",
        description=(
            "Beam width used when decoding Whisper output. 1 uses greedy decoding; 5 uses "
            "beam search. Applies to new transcriptions."
        ),
        kind="choice",
        default="5",
        choices=(
            Choice("1 (greedy)", "1"),
            Choice("5 (beam search)", "5"),
        ),
    ),
    Setting(
        key="export_format",
        page="advanced",
        label="Export format",
        description="Format used by the export dialog.",
        kind="choice",
        default="txt",
        choices=(
            Choice("Plain text", "txt"),
            Choice("Markdown", "md"),
            Choice("Subtitles", "srt"),
            Choice("WebVTT", "vtt"),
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
        # Migrate the old Automatic/CPU choice to the GPU accelerated toggle.
        if "gpu_accelerated" not in values and "processing_device" in values:
            legacy = values["processing_device"]
            if legacy == "cpu":
                values["gpu_accelerated"] = False
            elif legacy == "auto":
                values["gpu_accelerated"] = True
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

    def set_many(self, values: dict[str, Any]) -> None:
        """Validate, persist, and notify for several settings with one atomic save. Callers
        changing multiple settings at once avoid one full file write per key."""
        validated: dict[str, Any] = {}
        previous: dict[str, Any] = {}
        for key, value in values.items():
            if key not in SETTINGS_BY_KEY:
                raise KeyError(f"Unknown setting: {key!r}")
            checked = SETTINGS_BY_KEY[key].validate(value)
            if self._values[key] != checked:
                validated[key] = checked
                previous[key] = self._values[key]
        if not validated:
            return
        for key, value in validated.items():
            self._values[key] = value
        try:
            self.save()
        except OSError:
            for key, value in previous.items():
                self._values[key] = value
            raise
        for key, value in validated.items():
            for callback in tuple(self._listeners.get(key, ())):
                callback(value)

    def subscribe(self, key: str, callback: Callable[[Any], None]) -> None:
        if key not in SETTINGS_BY_KEY:
            raise KeyError(f"Unknown setting: {key!r}")
        self._listeners.setdefault(key, []).append(callback)

    def save(self) -> None:
        """Atomically write all values."""
        payload = {"version": SETTINGS_VERSION, "values": self._values}
        write_json_atomic(self.path, payload, prefix="settings_")
