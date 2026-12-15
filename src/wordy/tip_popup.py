"""Anchored coach-mark popup. Owns layout only; knows nothing about which tips exist."""

import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageTk

from wordy.config import ICON_SIZE, asset
from wordy.help_tips import TipSpec
from wordy.theme import resolve, theme


class TipPopup(ctk.CTkFrame):
    """Floating coach mark placed inside the App window near a target widget."""

    WIDTH = 288
    PADDING = 14
    MARGIN = 8
    DISMISS_ICON = "xmark-solid-full.png"  # placeholder until a close icon is chosen
    DISMISS_SIZE = (ICON_SIZE[0] // 2, ICON_SIZE[1] // 2)  # half the Scrubber icon size

    def __init__(
        self,
        app,
        spec: TipSpec,
        target: tk.Widget,
        on_dismiss,
        *,
        title_font=None,
        body_font=None,
    ) -> None:
        super().__init__(
            app,
            width=self.WIDTH,
            corner_radius=10,
            border_width=1,
            fg_color=theme("surface"),
            border_color=theme("accent"),
        )
        self.app = app
        self.spec = spec
        self._target = target
        self._on_dismiss = on_dismiss
        self._place_job: str | None = None
        self._dismissed = False
        self._placed = False
        self._last_geometry: tuple | None = None

        # CTkFrame is fixed-size by default; let the packed content drive the height.
        self.pack_propagate(True)
        inner_width = self.WIDTH - 2 * self.PADDING
        if title_font is None:
            title_font = ctk.CTkFont(family="Arial", size=16)
        if body_font is None:
            body_font = ctk.CTkFont(family="Arial", size=12)

        button_width, button_height = self.DISMISS_SIZE
        title_width = inner_width - button_width - 8
        self._title_label = ctk.CTkLabel(
            self,
            text=spec.title,
            width=title_width,
            wraplength=title_width,
            anchor="w",
            justify="left",
            font=title_font,
            text_color=theme("primary"),
        )
        self._title_label.pack(anchor="w", padx=(self.PADDING, 0), pady=(self.PADDING, 4))

        self._body_label = ctk.CTkLabel(
            self,
            text=spec.body,
            width=inner_width,
            wraplength=inner_width,
            anchor="w",
            justify="left",
            font=body_font,
            text_color=theme("text"),
        )
        self._body_label.pack(fill="x", padx=self.PADDING, pady=(0, self.PADDING))

        self._dismiss_icon = self._load_dismiss_icon()
        # A plain Label gives exact pixel dimensions; CTkButton enforces a larger minimum size.
        self._button = tk.Label(
            self,
            image=self._dismiss_icon,
            width=button_width,
            height=button_height,
            bd=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            bg=resolve("primary"),
            cursor="hand2",
        )
        self._button.bind("<Button-1>", self._on_dismiss_click)
        self._button.bind("<Enter>", lambda _event: self._button.configure(bg=resolve("secondary")))
        self._button.bind("<Leave>", lambda _event: self._button.configure(bg=resolve("primary")))
        self._button.place(relx=1.0, x=-self.PADDING, y=self.PADDING, anchor="ne")

        self.bind("<Configure>", self._on_configure, add="+")

    def present(self) -> None:
        """Size and place the popup at its anchor, then follow later layout changes."""
        self.update_idletasks()
        self._place_now(initial=True)

    def reposition(self) -> None:
        """Coalesce layout updates into one placement pass."""
        if self._dismissed or self._place_job is not None:
            return
        self._place_job = self.after_idle(self._run_reposition)

    def _run_reposition(self) -> None:
        self._place_job = None
        self._place_now()

    def _on_configure(self, _event=None) -> None:
        self.reposition()

    def _cancel_reposition(self) -> None:
        if self._place_job is None:
            return
        try:
            self.after_cancel(self._place_job)
        except tk.TclError:
            pass
        self._place_job = None

    def _load_dismiss_icon(self) -> ImageTk.PhotoImage:
        image = Image.open(asset(self.DISMISS_ICON)).convert("RGBA")
        image = image.resize(self.DISMISS_SIZE, Image.Resampling.LANCZOS)
        solid = Image.new("RGBA", image.size, resolve("background"))
        solid.putalpha(image.getchannel("A"))
        return ImageTk.PhotoImage(solid)

    def _on_dismiss_click(self, _event=None) -> str:
        self._handle_dismiss()
        return "break"

    def _handle_dismiss(self) -> None:
        if self._dismissed:
            return
        self._dismissed = True
        self._cancel_reposition()
        callback = self._on_dismiss
        self._on_dismiss = None
        if callback is not None:
            callback()
        else:
            self.destroy()

    def destroy(self) -> None:
        self._cancel_reposition()
        super().destroy()

    def _target_is_ready(self) -> bool:
        try:
            return bool(self._target.winfo_exists()) and bool(self._target.winfo_ismapped())
        except tk.TclError:
            return False

    def _place_now(self, initial: bool = False) -> None:
        if self._dismissed:
            return
        if not self._target_is_ready():
            if self._placed:
                self.place_forget()
                self._placed = False
            return

        app_width = self.app.winfo_width()
        app_height = self.app.winfo_height()
        if app_width <= 1 or app_height <= 1:
            return

        if initial:
            popup_width = self.winfo_reqwidth()
            popup_height = self.winfo_reqheight()
        else:
            popup_width = self.winfo_width()
            popup_height = self.winfo_height()
            if popup_width <= 1 or popup_height <= 1:
                popup_width = self.winfo_reqwidth()
                popup_height = self.winfo_reqheight()

        try:
            target_x = self._target.winfo_rootx() - self.app.winfo_rootx()
            target_y = self._target.winfo_rooty() - self.app.winfo_rooty()
            target_width = self._target.winfo_width()
            target_height = self._target.winfo_height()
        except tk.TclError:
            return

        geometry = (
            target_x,
            target_y,
            target_width,
            target_height,
            popup_width,
            popup_height,
            app_width,
            app_height,
            self.spec.side,
            self.spec.dx,
            self.spec.dy,
        )
        if geometry == self._last_geometry and self._placed:
            return

        gap_x = self.spec.dx
        gap_y = self.spec.dy
        if self.spec.side == "above":
            x = target_x + target_width / 2 - popup_width / 2 + gap_x
            y = target_y - popup_height - gap_y
        elif self.spec.side == "left":
            x = target_x - popup_width - gap_x
            y = target_y + target_height / 2 - popup_height / 2 + gap_y
        elif self.spec.side == "right":
            x = target_x + target_width + gap_x
            y = target_y + target_height / 2 - popup_height / 2 + gap_y
        else:  # below
            x = target_x + target_width / 2 - popup_width / 2 + gap_x
            y = target_y + target_height + gap_y

        max_x = max(self.MARGIN, app_width - popup_width - self.MARGIN)
        max_y = max(self.MARGIN, app_height - popup_height - self.MARGIN)
        x = max(self.MARGIN, min(x, max_x))
        y = max(self.MARGIN, min(y, max_y))

        self.place(x=round(x), y=round(y))
        self.lift()
        self._placed = True
        self._last_geometry = geometry
