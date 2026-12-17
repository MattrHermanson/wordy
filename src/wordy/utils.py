import json
import os
import tempfile
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageChops, ImageTk

from wordy.config import asset


def fmt(seconds: float) -> str:
    """Format a duration as MM:SS."""
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes:02d}:{secs:02d}"


def fmt_duration(seconds: float) -> str:
    """Format a running duration compactly: M:SS, or H:MM:SS once an hour or more."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def write_json_atomic(path: Path, payload: object, *, prefix: str, compact: bool = False) -> None:
    """Write JSON to a temp file in the target directory, then replace `path` atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=prefix, suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            if compact:
                json.dump(payload, handle, separators=(",", ":"), ensure_ascii=False)
            else:
                json.dump(payload, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
        os.replace(temp_path, path)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def _load_image(name: str, color: str) -> Image.Image:
    """Load a bundled icon and recolor it using its alpha channel."""
    image = Image.open(asset(name)).convert("RGBA")
    solid = Image.new("RGBA", image.size, color)
    solid.putalpha(image.getchannel("A"))
    return solid


def load_icon(name: str, size: tuple[int, int], color: str | tuple[str, str]) -> ctk.CTkImage:
    light_color, dark_color = (color, color) if isinstance(color, str) else color
    light_image = _cached_load_image(name, light_color)
    # One decode when both modes want the same color; CTkImage copies on resize, so the
    # source image is safe to share between the light and dark slots.
    dark_image = light_image if dark_color == light_color else _cached_load_image(name, dark_color)
    return ctk.CTkImage(light_image=light_image, dark_image=dark_image, size=size)


_IMAGE_CACHE: dict[tuple[str, str], Image.Image] = {}


def _cached_load_image(name: str, color: str) -> Image.Image:
    """_load_image with a process-wide decode cache; icons are tiny and the (name, color)
    key space is the static theme palette, so the cache stays small and bounded."""
    key = (name, color)
    image = _IMAGE_CACHE.get(key)
    if image is None:
        image = _load_image(name, color)
        _IMAGE_CACHE[key] = image
    return image


def _recolor_image(image: Image.Image, mapping: dict[str, str]) -> Image.Image:
    """Replace exact RGB colors while preserving each pixel's alpha. Channel masks keep the
    per-color work in C: a Python-level per-pixel pass over the wordmark costs ~150 ms and a
    ~130 MB transient list; this is a few milliseconds."""
    red, green, blue = image.split()[:3]
    out = image.copy()
    alpha = image.getchannel("A")
    for old, new in mapping.items():
        o = tuple(int(old[i : i + 2], 16) for i in (1, 3, 5))
        mask = ImageChops.multiply(
            red.point(lambda v, t=o[0]: 255 if v == t else 0),
            ImageChops.multiply(
                green.point(lambda v, t=o[1]: 255 if v == t else 0),
                blue.point(lambda v, t=o[2]: 255 if v == t else 0),
            ),
        )
        solid = Image.new("RGBA", image.size, new)
        solid.putalpha(alpha)
        out.paste(solid, mask=mask)
    return out


def load_image(
    name: str,
    size: tuple[int, int],
    dark_recolor: dict[str, str] | None = None,
) -> ctk.CTkImage:
    """Load a bundled image, optionally recoloring exact colors for dark mode."""
    image = Image.open(asset(name)).convert("RGBA")
    dark_image = _recolor_image(image, dark_recolor) if dark_recolor else image.copy()
    return ctk.CTkImage(light_image=image, dark_image=dark_image, size=size)


def load_photo_icon(name: str, size: tuple[int, int], color: str) -> ImageTk.PhotoImage:
    image = _load_image(name, color).resize(size, Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(image)


_PHOTO_ICON_CACHE: dict[tuple[str, tuple[int, int], str], ImageTk.PhotoImage] = {}


def cached_photo_icon(name: str, size: tuple[int, int], color: str) -> ImageTk.PhotoImage:
    """load_photo_icon with a process-wide cache: identical icons are decoded once and
    shared, instead of once per calling widget. The cache keeps the PhotoImage alive."""
    key = (name, size, color)
    icon = _PHOTO_ICON_CACHE.get(key)
    if icon is None:
        icon = load_photo_icon(name, size, color)
        _PHOTO_ICON_CACHE[key] = icon
    return icon
