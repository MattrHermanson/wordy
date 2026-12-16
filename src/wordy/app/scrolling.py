"""Shared Tk 9 precise-scroll (touchpad) support and pointer hit-testing helpers.

ChatView and SettingsWindow both scroll a canvas from <TouchpadScroll> events; the
helpers here keep the Tk-version quirks in one place.
"""

import tkinter as tk


def bind_precise_scroll(widget: tk.Misc, target: str, on_scroll) -> str | None:
    """Bind <TouchpadScroll> (Tk 9) to on_scroll(x_root, y_root, packed_deltas).

    `target` is the Tk bind target: a widget path or "all". Returns the registered Tcl
    command name (for deletecommand), or None on Tk 8.6, which lacks the event.
    """
    command = widget.register(on_scroll)
    try:
        widget.tk.call("bind", target, "<TouchpadScroll>", f"+{command} %X %Y %D")
    except tk.TclError:
        return None
    return command


def precise_scroll_dy(widget: tk.Misc, packed: str) -> int:
    """Vertical pixel delta from tk::PreciseScrollDeltas' packed %D value."""
    _dx, dy = (
        int(float(value))
        for value in widget.tk.splitlist(widget.tk.call("tk::PreciseScrollDeltas", packed))
    )
    return dy


def scroll_canvas_by_pixels(canvas: tk.Canvas, dy: int) -> None:
    """Scroll a canvas window up by dy pixels (the view moves by -dy, like Tk's own
    bindings), clamped to its scrollregion."""
    bbox = canvas.bbox("all")
    if not dy or not bbox:
        return
    total = bbox[3] - bbox[1]
    if total <= canvas.winfo_height():
        return
    canvas.yview_moveto(canvas.yview()[0] - dy / total)


def widget_contains(ancestor: tk.Misc, widget: tk.Misc | None) -> bool:
    """Whether `widget` is `ancestor` or one of its Tk descendants."""
    while widget is not None:
        if widget is ancestor:
            return True
        widget = getattr(widget, "master", None)
    return False


def widget_at_pointer(widget: tk.Misc, x_root: int, y_root: int) -> tk.Widget | None:
    """The widget under the pointer, or None if it cannot be determined."""
    try:
        return widget.winfo_containing(x_root, y_root)
    except KeyError, tk.TclError:
        return None


def pointer_over(widget: tk.Misc, x_root: int, y_root: int) -> bool:
    """Whether the pointer is over `widget` or one of its descendants."""
    return widget_contains(widget, widget_at_pointer(widget, x_root, y_root))
