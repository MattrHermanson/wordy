import time

import numpy as np
import sounddevice as sd


def output_device_choices() -> list[tuple[str, str]]:
    """(label, saved device name) pairs for output devices, plus the system default."""
    choices = [("System default", "default")]
    try:
        devices = sd.query_devices()
    except Exception:  # noqa: BLE001 - audio backends can fail in backend-specific ways
        return choices
    try:
        hostapis = sd.query_hostapis()
    except Exception:  # noqa: BLE001
        hostapis = []

    seen: set[str] = set()
    for info in devices:
        try:
            if int(info.get("max_output_channels", 0)) <= 0:
                continue
        except (TypeError, ValueError):
            continue
        name = str(info.get("name", "")).strip()
        if not name or name == "default" or name in seen:
            continue
        seen.add(name)
        hostapi_name = ""
        try:
            hostapi_name = str(hostapis[int(info.get("hostapi", -1))].get("name", ""))
        except (IndexError, KeyError, TypeError, ValueError):
            pass
        label = f"{name} ({hostapi_name})" if hostapi_name else name
        choices.append((label, name))
    return choices


def _resolve_output_device(name: str | None) -> int | None:
    if not name or name == "default":
        return None
    try:
        devices = sd.query_devices()
    except Exception:  # noqa: BLE001
        return None
    for index, info in enumerate(devices):
        try:
            if int(info.get("max_output_channels", 0)) <= 0:
                continue
        except (TypeError, ValueError):
            continue
        if str(info.get("name", "")).strip() == name:
            return index
    return None


class PlaybackManager:
    def __init__(
        self, audio_data: np.ndarray, sample_rate: int, output_device: str | None = None
    ) -> None:
        self.audio_data = audio_data
        self.sample_rate = sample_rate
        self.duration = len(audio_data) / sample_rate
        self._output_device = output_device or "default"
        self._playing = False
        self._start = 0.0
        self._end = 0.0
        self._t0 = 0.0

    def set_output_device(self, output_device: str | None) -> None:
        """Use this device for subsequent playback; None restores the system default."""
        self._output_device = output_device or "default"

    def play(self, start: float = 0.0, end: float | None = None) -> float | None:
        """Play audio[start:end] in seconds, replacing whatever is playing. Return the applied
        start time, or None when the range is empty."""
        self.stop()
        end = self.duration if end is None else min(end, self.duration)
        start = max(0.0, min(start, end))
        clip = self.audio_data[int(start * self.sample_rate) : int(end * self.sample_rate)]
        self._start, self._end = start, end
        if len(clip) == 0:
            self._playing = False
            return None
        device = _resolve_output_device(self._output_device)
        if device is None:
            sd.play(clip, self.sample_rate)  # non-blocking
        else:
            sd.play(clip, self.sample_rate, device=device)  # non-blocking
        self._t0, self._playing = time.monotonic(), True
        return start

    def stop(self) -> None:
        """Stop playback; position() keeps reporting where it stopped."""
        if self._playing:
            self._start = self.position()
        sd.stop()
        self._playing = False

    def seek(self, position: float) -> None:
        """Move the paused playhead without starting audio."""
        self._start = max(0.0, min(position, self.duration))

    def position(self) -> float:
        if not self._playing:
            return self._start
        return min(self._end, self._start + (time.monotonic() - self._t0))

    @property
    def is_playing(self) -> bool:
        return self._playing and self.position() < self._end
