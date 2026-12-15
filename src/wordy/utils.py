import customtkinter as ctk
from PIL import Image

from wordy.config import asset


def _recolor(image: Image.Image, color: str) -> Image.Image:
    solid = Image.new("RGBA", image.size, color)
    solid.putalpha(image.getchannel("A"))
    return solid


def load_icon(
    name: str, size: tuple[int, int], color: str | tuple[str, str] = "#FFFFFF"
) -> ctk.CTkImage:
    img = Image.open(asset(name)).convert("RGBA")
    light_color, dark_color = (color, color) if isinstance(color, str) else color
    return ctk.CTkImage(
        light_image=_recolor(img, light_color),
        dark_image=_recolor(img, dark_color),
        size=size,
    )
