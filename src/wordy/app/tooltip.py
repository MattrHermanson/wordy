"""Lightweight hover tooltip for Tk widgets."""

import tkinter as tk

from wordy.app.theme import (
    TOOLTIP_DELAY_MS,
    TOOLTIP_OFFSET_Y,
    TOOLTIP_PADDING,
    TOOLTIP_PADDING_Y,
    resolve,
)


class HoverTooltip:
    """Show a themed hint below a widget after a short hover delay."""

    def __init__(self, widget: tk.Widget, text: str, *, font=None) -> None:
        self.widget = widget
        self.text = text
        self.font = font
        self._job: str | None = None
        self._window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._on_enter, add="+")
        widget.bind("<Leave>", self._on_leave, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def _on_enter(self, _event=None) -> None:
        if self._job is None and self._window is None:
            self._job = self.widget.after(TOOLTIP_DELAY_MS, self._show)

    def _on_leave(self, _event=None) -> None:
        self.hide()

    def _on_destroy(self, event) -> None:
        if event.widget is self.widget:
            self.hide()

    def hide(self, _event=None) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        window = self._window
        self._window = None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass

    def _show(self) -> None:
        self._job = None
        if self._window is not None:
            return
        try:
            if not self.widget.winfo_exists() or not self.widget.winfo_ismapped():
                return
            x = self.widget.winfo_rootx()
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + TOOLTIP_OFFSET_Y
            window = tk.Toplevel(self.widget)
            window.withdraw()
            window.overrideredirect(True)
            try:
                window.attributes("-topmost", True)
            except tk.TclError:
                pass
            tk.Label(
                window,
                text=self.text,
                font=self.font,
                bg=resolve("primary"),
                fg=resolve("background"),
                padx=TOOLTIP_PADDING,
                pady=TOOLTIP_PADDING_Y,
                bd=0,
            ).pack()
            window.update_idletasks()
            width = window.winfo_reqwidth()
            height = window.winfo_reqheight()
            x = max(0, min(x, window.winfo_screenwidth() - width))
            y = max(0, min(y, window.winfo_screenheight() - height))
            window.geometry(f"+{x}+{y}")
            window.deiconify()
            self._window = window
        except tk.TclError:
            pass
