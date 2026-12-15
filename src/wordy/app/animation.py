"""Easing curves and Tk-driven transitions for the playhead, transcript, and other UI motion."""

import time
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

TRANSITION_DURATION_MS = 200
FRAME_INTERVAL_MS = 16


@dataclass(frozen=True)
class CubicBezier:
    """A CSS-style cubic Bézier easing curve from (0, 0) to (1, 1). x values must be in [0, 1];
    y values may overshoot for a bounce."""

    x1: float
    y1: float
    x2: float
    y2: float

    def __post_init__(self) -> None:
        if not all(0.0 <= x <= 1.0 for x in (self.x1, self.x2)):
            raise ValueError("Cubic Bézier x control points must be between 0 and 1")

    @staticmethod
    def _component(t: float, p1: float, p2: float) -> float:
        inv = 1.0 - t
        return 3.0 * inv * inv * t * p1 + 3.0 * inv * t * t * p2 + t * t * t

    def __call__(self, progress: float) -> float:
        progress = max(0.0, min(1.0, progress))
        if progress in (0.0, 1.0):
            return progress
        # x(t) is monotonic for x control points in [0, 1], so bisection finds the curve
        # parameter for this progress without the instability of Newton's method near flat spots.
        low, high = 0.0, 1.0
        for _ in range(20):
            mid = (low + high) / 2.0
            if self._component(mid, self.x1, self.x2) < progress:
                low = mid
            else:
                high = mid
        return self._component((low + high) / 2.0, self.y1, self.y2)


# Tune the control points here, or add a curve and expose it as a choice in settings.py.
CURVES: dict[str, CubicBezier] = {
    "snappy": CubicBezier(0.20, 0.80, 0.20, 1.00),
    "natural": CubicBezier(0.40, 0.00, 0.20, 1.00),
    "linear": CubicBezier(0.00, 0.00, 1.00, 1.00),
}
DEFAULT_CURVE = "natural"


def curve_for(name: str) -> CubicBezier:
    return CURVES.get(name, CURVES[DEFAULT_CURVE])


class Tween:
    """Call on_frame with eased progress until duration elapses. Runs on the Tk thread."""

    def __init__(
        self,
        widget: tk.Misc,
        *,
        curve: Callable[[float], float],
        on_frame: Callable[[float], None],
        on_done: Callable[[], None] | None = None,
        duration_ms: int = TRANSITION_DURATION_MS,
    ) -> None:
        self._widget = widget
        self._curve = curve
        self._on_frame = on_frame
        self._on_done = on_done
        self._duration_ms = max(0, duration_ms)
        self._after_id: str | None = None
        self._started = 0.0
        self._cancelled = False

    def start(self) -> None:
        self._started = time.monotonic()
        self._tick()

    def cancel(self) -> None:
        self._cancelled = True
        self._on_done = None
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _tick(self) -> None:
        self._after_id = None
        if self._cancelled:
            return
        elapsed_ms = (time.monotonic() - self._started) * 1000.0
        progress = 1.0 if self._duration_ms == 0 else min(1.0, elapsed_ms / self._duration_ms)
        self._on_frame(self._curve(progress))
        if progress >= 1.0:
            self._cancelled = True
            done = self._on_done
            self._on_done = None
            if done is not None:
                done()
            return
        self._after_id = self._widget.after(FRAME_INTERVAL_MS, self._tick)
