"""Settings window generated from the declarative pages and settings in wordy.settings."""

import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox

import customtkinter as ctk

from wordy.app.theme import (
    ICON_ASSETS,
    ICON_SIZES,
    RADIUS_CONTROL,
    SCROLLBAR_BORDER_SPACING,
    SCROLLBAR_RADIUS,
    SCROLLBAR_WIDTH,
    font,
    theme,
)
from wordy.playback import output_device_choices
from wordy.settings import PAGES, SETTINGS, Setting, SettingsStore
from wordy.utils import load_icon


class SettingsWindow(ctk.CTkToplevel):
    """Sidebar of pages plus auto-generated rows for the selected page's settings."""

    def __init__(
        self,
        parent,
        settings: SettingsStore,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color=theme("background"))
        self._settings = settings
        self._on_close = on_close
        self._current_page: str | None = None
        self._content: ctk.CTkFrame | None = None
        self._nav_buttons: dict[str, ctk.CTkButton] = {}

        self.title("Settings")
        self.geometry("780x500")
        self.minsize(640, 420)
        self.transient(parent)
        self.columnconfigure(0, weight=0, minsize=170)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_content()
        self._bind_touchpad()

        self.bind("<Escape>", lambda _event: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

        if PAGES:
            self._show_page(PAGES[0].id)
        self.lift()

    def _build_sidebar(self) -> None:
        sidebar = ctk.CTkFrame(self, corner_radius=0, fg_color=theme("surface"))
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.columnconfigure(0, weight=1)

        header = ctk.CTkFrame(sidebar, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 8))
        ctk.CTkLabel(
            header,
            text="",
            image=load_icon(ICON_ASSETS["settings"], ICON_SIZES["inline"], theme("text")),
            fg_color="transparent",
        ).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(
            header,
            text="Settings",
            font=font("heading"),
            anchor="w",
            text_color=theme("text"),
        ).pack(side="left")

        for row, page in enumerate(PAGES, start=1):
            button = ctk.CTkButton(
                sidebar,
                text=page.title,
                font=font("ui"),
                anchor="w",
                height=34,
                corner_radius=RADIUS_CONTROL,
                fg_color="transparent",
                hover_color=theme("background"),
                text_color=theme("text"),
                command=lambda page_id=page.id: self._show_page(page_id),
            )
            button.grid(row=row, column=0, sticky="ew", padx=8, pady=1)
            self._nav_buttons[page.id] = button

    def _build_content(self) -> None:
        self._body = ctk.CTkScrollableFrame(
            self,
            corner_radius=0,
            fg_color=theme("background"),
            scrollbar_fg_color=theme("scrollbar_track"),
            scrollbar_button_color=theme("scrollbar_thumb"),
            scrollbar_button_hover_color=theme("scrollbar_thumb_hover"),
        )
        self._body._scrollbar.configure(
            width=SCROLLBAR_WIDTH,
            corner_radius=SCROLLBAR_RADIUS,
            border_spacing=SCROLLBAR_BORDER_SPACING,
        )
        self._body.grid(row=0, column=1, sticky="nsew")
        self._body.columnconfigure(0, weight=1)

    def _bind_touchpad(self) -> None:
        """Tk 9 sends trackpad scrolling as <TouchpadScroll>, not <MouseWheel>."""
        self._touchpad_command = self.register(self._on_touchpad)
        try:
            self.tk.call(
                "bind",
                str(self),
                "<TouchpadScroll>",
                f"+{self._touchpad_command} %X %Y %D",
            )
        except tk.TclError:
            pass  # Tk 8.6 doesn't know this event; CTkScrollableFrame handles MouseWheel

    def _pointer_over_scroll_area(self, x_root: int, y_root: int) -> bool:
        try:
            widget = self.winfo_containing(x_root, y_root)
        except KeyError, tk.TclError:
            return False
        area = self._body._parent_frame
        while widget is not None:
            if widget is area:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _on_touchpad(self, x_root, y_root, packed) -> None:
        if not self._pointer_over_scroll_area(int(x_root), int(y_root)):
            return
        _dx, dy = (
            int(float(value))
            for value in self.tk.splitlist(self.tk.call("tk::PreciseScrollDeltas", packed))
        )
        self._scroll_by_pixels(dy)

    def _scroll_by_pixels(self, dy: int) -> None:
        canvas = self._body._parent_canvas
        bbox = canvas.bbox("all")
        if not dy or not bbox:
            return
        total = bbox[3] - bbox[1]
        if total <= canvas.winfo_height():
            return
        canvas.yview_moveto(canvas.yview()[0] - dy / total)

    def _show_page(self, page_id: str) -> None:
        page = next((page for page in PAGES if page.id == page_id), None)
        if page is None:
            return
        self._current_page = page_id
        for pid, button in self._nav_buttons.items():
            active = pid == page_id
            button.configure(
                fg_color=theme("primary") if active else "transparent",
                hover_color=theme("secondary") if active else theme("background"),
                text_color=theme("background") if active else theme("text"),
            )

        if self._content is not None:
            self._content.destroy()
        content = ctk.CTkFrame(self._body, fg_color="transparent")
        content.grid(row=0, column=0, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=0, minsize=210)
        self._content = content

        heading = ctk.CTkLabel(
            content,
            text=page.title,
            font=font("heading"),
            anchor="w",
            text_color=theme("text"),
        )
        heading.grid(row=0, column=0, columnspan=2, sticky="ew", padx=24, pady=(14, 8))

        page_settings = [setting for setting in SETTINGS if setting.page == page_id]
        if not page_settings:
            empty = ctk.CTkLabel(
                content,
                text="No settings on this page.",
                font=font("body"),
                text_color=theme("secondary"),
                anchor="w",
            )
            empty.grid(row=1, column=0, columnspan=2, sticky="ew", padx=24, pady=6)
        for row, setting in enumerate(page_settings, start=1):
            self._build_setting_row(content, row, setting)

    def _build_setting_row(self, parent, row: int, setting: Setting) -> None:
        labels = ctk.CTkFrame(parent, fg_color="transparent")
        labels.grid(row=row, column=0, sticky="ew", padx=(24, 16), pady=6)
        labels.columnconfigure(0, weight=1)

        name = ctk.CTkLabel(
            labels,
            text=setting.label,
            font=font("ui_strong"),
            text_color=theme("text"),
            anchor="w",
            justify="left",
        )
        name.grid(row=0, column=0, sticky="w")

        description = ctk.CTkLabel(
            labels,
            text=setting.description,
            font=font("body"),
            text_color=theme("secondary"),
            anchor="w",
            justify="left",
            wraplength=340,
        )
        description.grid(row=1, column=0, sticky="w", pady=(2, 0))

        field = self._make_field(parent, setting)
        field.grid(row=row, column=1, sticky="e", padx=(0, 24), pady=6)

    def _make_field(self, parent, setting: Setting) -> ctk.CTkBaseClass:
        if setting.kind == "choice":
            options = [(choice.label, choice.value) for choice in setting.choices]
            return self._make_choice_field(parent, setting, options)

        if setting.kind == "output_device":
            return self._make_choice_field(parent, setting, output_device_choices())

        if setting.kind == "bool":
            variable = tk.BooleanVar(master=self, value=self._settings.get(setting.key))
            switch = ctk.CTkSwitch(
                parent,
                text="Yes" if variable.get() else "No",
                variable=variable,
                fg_color=theme("surface"),
                progress_color=theme("accent"),
                button_color=theme("text"),
                button_hover_color=theme("text"),
                font=font("ui"),
                text_color=theme("text"),
            )

            def on_toggle(s=setting, var=variable, sw=switch) -> None:
                value = bool(var.get())
                sw.configure(text="Yes" if value else "No")
                self._change_setting(s, value)

            switch.configure(command=on_toggle)
            return switch

        raise ValueError(f"Unsupported field kind {setting.kind!r} for setting {setting.key!r}")

    def _make_choice_field(
        self, parent, setting: Setting, options: list[tuple[str, str]]
    ) -> ctk.CTkOptionMenu:
        value_to_label = {value: label for label, value in options}
        saved = self._settings.get(setting.key)
        if saved not in value_to_label:
            value_to_label[saved] = f"{saved} (unavailable)"
        label_to_value = {label: value for value, label in value_to_label.items()}
        variable = tk.StringVar(master=self, value=value_to_label[saved])
        return ctk.CTkOptionMenu(
            parent,
            values=list(value_to_label.values()),
            variable=variable,
            width=180,
            corner_radius=RADIUS_CONTROL,
            font=font("ui"),
            fg_color=theme("surface"),
            button_color=theme("accent"),
            button_hover_color=theme("background"),
            text_color=theme("text"),
            dropdown_fg_color=theme("surface"),
            dropdown_hover_color=theme("accent"),
            dropdown_text_color=theme("text"),
            dropdown_font=font("ui"),
            command=lambda label, s=setting, mapping=label_to_value: self._change_setting(
                s, mapping[label]
            ),
        )

    def _change_setting(self, setting: Setting, value) -> None:
        try:
            self._settings.set(setting.key, value)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not save setting", str(exc), parent=self)
            self._show_page(setting.page)  # rebuild fields from the stored value

    def close(self) -> None:
        callback = self._on_close
        self._on_close = None
        if callback is not None:
            callback()
        command = getattr(self, "_touchpad_command", None)
        if command is not None:
            try:
                self.deletecommand(command)
            except tk.TclError:
                pass
            self._touchpad_command = None
        self.destroy()
