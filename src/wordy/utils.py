import json
import os
import tempfile
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageTk

from wordy.config import asset


def fmt(seconds: float) -> str:
    """Format a duration as MM:SS."""
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes:02d}:{secs:02d}"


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


def load_icon(
    name: str, size: tuple[int, int], color: str | tuple[str, str]
) -> ctk.CTkImage:
    light_color, dark_color = (color, color) if isinstance(color, str) else color
    return ctk.CTkImage(
        light_image=_load_image(name, light_color),
        dark_image=_load_image(name, dark_color),
        size=size,
    )


def load_image(name: str, size: tuple[int, int]) -> ctk.CTkImage:
    """Load a bundled image while keeping its original colors."""
    image = Image.open(asset(name)).convert("RGBA")
    return ctk.CTkImage(light_image=image, dark_image=image.copy(), size=size)


def load_photo_icon(name: str, size: tuple[int, int], color: str) -> ImageTk.PhotoImage:
    image = _load_image(name, color).resize(size, Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(image)
