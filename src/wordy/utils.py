import customtkinter as ctk
from PIL import Image, ImageTk

from wordy.config import asset


def _recolor(image: Image.Image, color: str) -> Image.Image:
    solid = Image.new("RGBA", image.size, color)
    solid.putalpha(image.getchannel("A"))
    return solid


def _load_image(name: str, color: str) -> Image.Image:
    return _recolor(Image.open(asset(name)).convert("RGBA"), color)


def load_icon(
    name: str, size: tuple[int, int], color: str | tuple[str, str] = "#FFFFFF"
) -> ctk.CTkImage:
    light_color, dark_color = (color, color) if isinstance(color, str) else color
    return ctk.CTkImage(
        light_image=_load_image(name, light_color),
        dark_image=_load_image(name, dark_color),
        size=size,
    )


def load_photo_icon(
    name: str, size: tuple[int, int], color: str = "#FFFFFF"
) -> ImageTk.PhotoImage:
    image = _load_image(name, color).resize(size, Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(image)
