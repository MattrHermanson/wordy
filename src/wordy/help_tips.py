"""Declarative first-run coach marks: tip content, anchors, state, and sequencing.

Edit TIPS to tune the tour. Rendering lives in tip_popup.py.
"""

import json
import os
import tempfile
import tkinter as tk
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import platformdirs

STATE_VERSION = 1
TRIGGERS = frozenset({"launch", "transcript_ready"})
SIDES = frozenset({"below", "above", "left", "right"})
ACTIONS = frozenset(
    {
        "file_opened",
        "word_edit_started",
        "speaker_edit_started",
        "playback_started",
        "timeline_seeked",
    }
)


@dataclass(frozen=True)
class TipSpec:
    id: str
    trigger: str  # a key in TRIGGERS
    anchor: str  # a key in ANCHORS
    title: str
    body: str
    side: str = "below"  # below / above / left / right
    dx: int = 0
    dy: int = 10
    order: int = 0
    complete_on: tuple[str, ...] = ()  # action names from ACTIONS that finish this tip


# Resolved lazily at show time: ChatView bubbles are rebuilt as the session changes.
ANCHORS = {
    "nofile.open": lambda app: app.no_file_screen.landing_button,
    "chat.top": lambda app: app.main_screen.chat.first_tip_anchor()
    or app.main_screen.chat,
    "scrubber.controls": lambda app: app.main_screen.scrubber.play_button,
}


TIPS: tuple[TipSpec, ...] = (
    TipSpec(
        id="open-file",
        trigger="launch",
        anchor="nofile.open",
        title="Open an interview",
        body="Choose an audio file to transcribe. Wordy saves your edits per file.",
        side="below",
        order=0,
        complete_on=("file_opened",),
    ),
    TipSpec(
        id="edit-transcript",
        trigger="transcript_ready",
        anchor="chat.top",
        title="Editing and playback",
        body="Click a word to edit from there. Click a speaker name to rename them.",
        side="below",
        order=0,
        complete_on=("word_edit_started", "speaker_edit_started"),
    ),
    TipSpec(
        id="scrubber",
        trigger="transcript_ready",
        anchor="scrubber.controls",
        title="Playback controls",
        body="Use the play button or drag the timeline to move around the recording.",
        side="above",
        dy=8,
        order=1,
        complete_on=("playback_started", "timeline_seeked"),
    ),
)


def _validate_tips() -> None:
    ids: set[str] = set()
    for tip in TIPS:
        if tip.id in ids:
            raise ValueError(f"Duplicate help tip id: {tip.id!r}")
        ids.add(tip.id)
        if tip.trigger not in TRIGGERS:
            raise ValueError(f"Tip {tip.id!r} uses unknown trigger {tip.trigger!r}")
        if tip.anchor not in ANCHORS:
            raise ValueError(f"Tip {tip.id!r} uses unknown anchor {tip.anchor!r}")
        if tip.side not in SIDES:
            raise ValueError(f"Tip {tip.id!r} uses unknown side {tip.side!r}")
        if not tip.complete_on:
            raise ValueError(f"Tip {tip.id!r} must declare at least one completion action")
        for action in tip.complete_on:
            if action not in ACTIONS:
                raise ValueError(f"Tip {tip.id!r} uses unknown action {action!r}")


_validate_tips()


def tips_for(trigger: str) -> list[TipSpec]:
    return sorted((tip for tip in TIPS if tip.trigger == trigger), key=lambda tip: tip.order)


def state_path() -> Path:
    return Path(platformdirs.user_config_dir("Wordy")) / "help_tips.json"


def _resolve_path(path: Path | None) -> Path:
    return Path(path) if path is not None else state_path()


def load_seen(path: Path | None = None) -> set[str]:
    """Read dismissed tip IDs; missing, malformed, or unreadable state means nothing is seen."""
    state_file = _resolve_path(path)
    if not state_file.exists():
        return set()
    try:
        raw: Any = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Could not load help tip state from {state_file}: {exc}")
        return set()
    seen = raw.get("seen") if isinstance(raw, dict) else None
    if not isinstance(seen, dict):
        print(f"Ignoring malformed help tip state at {state_file}")
        return set()
    return {key for key, value in seen.items() if isinstance(key, str) and value is True}


def save_seen(seen: set[str], path: Path | None = None) -> None:
    """Atomically write dismissed tip IDs as JSON."""
    state_file = _resolve_path(path)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": STATE_VERSION, "seen": {tip_id: True for tip_id in sorted(seen)}}
    fd, temp_path = tempfile.mkstemp(prefix="help_tips_", suffix=".json", dir=state_file.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temp_path, state_file)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def reset_seen(path: Path | None = None) -> None:
    """Forget dismissed tips so the next run starts the tour over."""
    try:
        _resolve_path(path).unlink()
    except FileNotFoundError:
        pass


class TipManager:
    """Shows queued first-run tips on the Tk thread; App calls notify() at trigger points."""

    SHOW_DELAY_MS = 250  # let the screen or transcript finish mapping before measuring anchors

    def __init__(
        self,
        app,
        *,
        reset_tips: bool = False,
        force_tour: bool = False,
        fonts: Callable[[], tuple[Any, Any]] | None = None,
        state_file: Path | None = None,
    ) -> None:
        self.app = app
        self._force_tour = force_tour
        self._fonts = fonts
        self._state_file = Path(state_file) if state_file is not None else None
        self._popup = None
        self._queue: list[TipSpec] = []
        self._show_job: str | None = None
        self._closed = False

        if reset_tips:
            self.seen: set[str] = set()
            try:
                reset_seen(self._state_file)
            except OSError as exc:
                print(f"Could not reset help tip state: {exc}")
        else:
            self.seen = load_seen(self._state_file)

        self._configure_binding = self.app.bind("<Configure>", self._on_app_configure, add="+")

    def notify(self, trigger: str) -> None:
        """Queue unseen tips for this trigger and show the first one when idle."""
        if self._closed or self.app.busy:
            return

        showing = {self._popup.spec.id} if self._popup_exists() else set()
        queued = {tip.id for tip in self._queue}
        added = False
        for spec in tips_for(trigger):
            if spec.id in showing or spec.id in queued:
                continue
            if not self._force_tour and spec.id in self.seen:
                continue
            self._queue.append(spec)
            added = True

        if added and self._popup is None and self._show_job is None:
            self._schedule_show(self.SHOW_DELAY_MS)

    def performed(self, action: str) -> None:
        """Record a user action: complete matching tips, including queued or not-yet-shown ones."""
        if action not in ACTIONS:
            raise ValueError(f"Unknown help tip action: {action!r}")
        matching = {tip.id for tip in TIPS if action in tip.complete_on}
        if not matching:
            return

        self._queue = [tip for tip in self._queue if tip.id not in matching]
        popup = self._popup
        current_matches = popup is not None and popup.spec.id in matching
        if current_matches:
            self._popup = None
            self._destroy_popup(popup)
        self._mark_seen_ids(matching)
        if current_matches:
            self._show_next()

    def cancel(self) -> None:
        """Drop pending tips and hide any visible one without marking anything seen."""
        self._queue.clear()
        self._cancel_show_job()
        popup = self._popup
        self._popup = None
        if popup is not None:
            self._destroy_popup(popup)

    def close(self) -> None:
        """Shut down with the app without marking a visible tip as seen."""
        if self._closed:
            return
        self._closed = True
        self.cancel()
        if self._configure_binding:
            try:
                self.app.unbind("<Configure>", self._configure_binding)
            except tk.TclError:
                pass
            self._configure_binding = None

    def _schedule_show(self, delay_ms: int) -> None:
        if self._show_job is None and not self._closed:
            self._show_job = self.app.after(delay_ms, self._on_show_job)

    def _cancel_show_job(self) -> None:
        if self._show_job is None:
            return
        try:
            self.app.after_cancel(self._show_job)
        except tk.TclError:
            pass
        self._show_job = None

    def _on_show_job(self) -> None:
        self._show_job = None
        self._show_next()

    def _show_next(self) -> None:
        if self._closed or self._popup is not None:
            return
        if self.app.busy:
            self._queue.clear()
            return

        while self._queue:
            spec = self._queue.pop(0)
            if not self._force_tour and spec.id in self.seen:
                continue
            target = self._resolve_target(spec)
            if target is None:
                continue  # anchor is not on screen; skip without marking it seen

            from wordy.tip_popup import TipPopup

            title_font, body_font = self._fonts() if self._fonts is not None else (None, None)
            self._popup = TipPopup(
                self.app,
                spec,
                target,
                on_dismiss=self._on_popup_dismissed,
                title_font=title_font,
                body_font=body_font,
            )
            self._popup.present()
            return

    def _resolve_target(self, spec: TipSpec) -> tk.Widget | None:
        try:
            target = ANCHORS[spec.anchor](self.app)
        except (KeyError, AttributeError, tk.TclError):
            return None
        if target is None:
            return None
        try:
            if not target.winfo_exists() or not target.winfo_ismapped():
                return None
        except tk.TclError:
            return None
        return target

    def _popup_exists(self) -> bool:
        try:
            return self._popup is not None and bool(self._popup.winfo_exists())
        except tk.TclError:
            return False

    def _on_popup_dismissed(self) -> None:
        popup = self._popup
        self._popup = None
        if popup is None:
            return
        self._mark_seen_ids({popup.spec.id})
        self._destroy_popup(popup)
        self._show_next()

    def _mark_seen_ids(self, tip_ids: Iterable[str]) -> None:
        new_ids = set(tip_ids) - self.seen
        if not new_ids:
            return
        self.seen.update(new_ids)
        try:
            save_seen(self.seen, self._state_file)
        except OSError as exc:
            print(f"Could not save help tip state: {exc}")

    @staticmethod
    def _destroy_popup(popup) -> None:
        try:
            if popup.winfo_exists():
                popup.destroy()
        except tk.TclError:
            pass

    def _on_app_configure(self, _event=None) -> None:
        if self._popup is not None and self._popup_exists():
            self._popup.reposition()
