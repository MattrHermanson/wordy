"""Audio playback with sounddevice. Play a time range, stop, and ask where we are."""

import time

import numpy as np
import sounddevice as sd


class PlaybackManager:
    def __init__(self, audio_data: np.ndarray, sample_rate: int) -> None:
        self.audio_data = audio_data
        self.sample_rate = sample_rate
        self.duration = len(audio_data) / sample_rate
        self._playing = False
        self._start = 0.0
        self._end = 0.0
        self._t0 = 0.0

    def play(self, start: float = 0.0, end: float | None = None) -> None:
        """Play audio[start:end] in seconds. Replaces whatever is playing."""
        self.stop()
        end = self.duration if end is None else min(end, self.duration)
        start = max(0.0, min(start, end))
        clip = self.audio_data[int(start * self.sample_rate) : int(end * self.sample_rate)]
        if len(clip) == 0:
            return
        sd.play(clip, self.sample_rate)  # non-blocking
        self._start, self._end, self._t0, self._playing = start, end, time.monotonic(), True

    def stop(self) -> None:
        """Stop playback; position() keeps reporting where it stopped."""
        if self._playing:
            self._start = self.position()
        sd.stop()
        self._playing = False

    def position(self) -> float:
        """Current playback time in seconds."""
        if not self._playing:
            return self._start
        return min(self._end, self._start + (time.monotonic() - self._t0))

    @property
    def is_playing(self) -> bool:
        return self._playing and self.position() < self._end
