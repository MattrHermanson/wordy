import customtkinter as ctk
from PIL import Image

from wordy.config import asset


def load_icon(name: str, size: tuple[int, int], color: str = "#FFFFFF") -> ctk.CTkImage:
    img = Image.open(asset(name)).convert("RGBA")
    solid = Image.new("RGBA", img.size, color)
    solid.putalpha(img.getchannel("A"))
    return ctk.CTkImage(light_image=solid, dark_image=solid, size=size)
