"""Single source of truth for Wordy's visual customization.

Palette, semantic colour tokens, typography, icons, radii, and component sizing live here.
Other modules should consume these values instead of defining their own colours, fonts, or
asset names. Values follow STYLE.md.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
import tkinter.font as tkfont
from pathlib import Path

import customtkinter as ctk

from wordy.config import asset

# ---------------------------------------------------------------------------
# Colour
# ---------------------------------------------------------------------------

LIGHT_PALETTE = {
    "primary": "#95271D",
    "secondary": "#60241E",
    "accent": "#E77B49",
    "background": "#F8EADC",
    "surface": "#D7BC9C",
    "text": "#1A0A08",
}

DARK_PALETTE = {
    "primary": "#E77B49",
    "secondary": "#D4A88E",
    "accent": "#AE5430",
    "background": "#1A0A08",
    "surface": "#2E1B15",
    "text": "#F8EADC",
}

# Wordmark ink maps from the light palette to the dark palette.
WORDMARK_DARK_RECOLOR = {
    LIGHT_PALETTE["text"]: DARK_PALETTE["text"],
    LIGHT_PALETTE["primary"]: DARK_PALETTE["primary"],
}

SPEAKER_COLOR = "primary"


def _mix(color_a: str, color_b: str, ratio: float) -> str:
    """Blend two #RRGGBB colors; ratio 0 keeps color_a, 1 yields color_b."""
    a = [int(color_a[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(color_b[i : i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(x + (y - x) * ratio) for x, y in zip(a, b, strict=True)]
    return "#" + "".join(f"{channel:02X}" for channel in mixed)


def _tokens(palette: dict[str, str], *, dark: bool = False) -> dict[str, str]:
    tokens = dict(palette)
    tokens["text_hover"] = _mix(tokens["text"], tokens["background"], 0.4)
    tokens["surface_hover"] = _mix(tokens["surface"], tokens["text"], 0.08)
    if dark:
        tokens["rule_on_surface"] = _mix(tokens["surface"], tokens["text"], 0.14)
        tokens["speaker_hover"] = _mix(tokens[SPEAKER_COLOR], tokens["text"], 0.35)
    else:
        tokens["rule_on_surface"] = _mix(tokens["text"], tokens["surface"], 0.14)
        tokens["speaker_hover"] = _mix(tokens[SPEAKER_COLOR], tokens["background"], 0.35)
    tokens["selection_bg"] = tokens["primary"]
    tokens["selection_fg"] = tokens["background"]
    tokens["progress"] = tokens["primary"]
    tokens["playhead"] = tokens["accent"]
    tokens["control_hover"] = tokens["surface"]
    tokens["tip_border"] = tokens["rule_on_surface"]
    tokens["shortcut_hint"] = _mix(tokens["secondary"], tokens["background"], 0.45)
    tokens["scrollbar_track"] = tokens["background"]
    tokens["scrollbar_thumb"] = tokens["surface"]
    tokens["scrollbar_thumb_hover"] = tokens["secondary"]
    tokens["skeleton_surface"] = _mix(tokens["surface"], tokens["background"], 0.55)
    return tokens


LIGHT = _tokens(LIGHT_PALETTE)
DARK = _tokens(DARK_PALETTE, dark=True)


def theme(name: str) -> tuple[str, str]:
    """Return a (light, dark) color pair for customtkinter widgets."""
    return (LIGHT[name], DARK[name])


def resolve(name: str) -> str:
    """Return the concrete color for the active appearance mode (for plain tk widgets)."""
    palette = DARK if ctk.get_appearance_mode() == "Dark" else LIGHT
    return palette[name]


def mix_color(color_a: str, color_b: str, ratio: float) -> str:
    """Blend two #RRGGBB colors; ratio 0 keeps color_a, 1 yields color_b. Used for fades."""
    return _mix(color_a, color_b, ratio)


# ---------------------------------------------------------------------------
# Assets
# ---------------------------------------------------------------------------

APP_ICON_ASSET = "app-icon-press-seal.png"
WORDMARK_ASSET = "wordmark-record-period.png"
ICON_ASSETS = {
    "copy": "copy-regular-full.png",
    "play": "icons/play.png",
    "pause": "icons/pause.png",
    "dismiss": "icons/dismiss.png",
    "open_file": "icons/open-audio-file.png",
    "offline_seal": "icons/offline-seal.png",
    "settings": "icons/settings-sliders.png",
    "command": "icons/command-symbol-svgrepo-com.png",
}

# ---------------------------------------------------------------------------
# Shape, spacing, and component sizing
# ---------------------------------------------------------------------------

RADIUS_CONTROL = 4
RADIUS_CARD = 4
HAIRLINE_WIDTH = 1

WORDMARK_SIZE = (220, 65)
ICON_SIZES = {
    "compact": (16, 16),
    "shortcut": (12, 12),
    "inline": (20, 20),
    "transport": (24, 24),
}

TIP_WIDTH = 288
TIP_PADDING = 14
TIP_MARGIN = 8
TIP_TITLE_GAP = 4
TIP_ICON_GAP = 8

TRANSPORT_BUTTON_SIZE = 36
SCRUBBER_HEIGHT = 48

COPY_BUTTON_SIZE = 24
COPY_BUTTON_INSET = 6
COPY_HEADER_RESERVE = COPY_BUTTON_SIZE + COPY_BUTTON_INSET + 8

# Skeleton bubbles: faint empty cards shown while the worker processes audio. They stretch
# to fill their lane (like real bubbles) and keep a one-line height.
SKELETON_BUBBLE_HEIGHT = 64
SKELETON_FADE_MS = 225

STATUS_BAR_PROGRESS_HEIGHT = 10
SCRUBBER_TRACK_HEIGHT = 3
SCRUBBER_TRACK_RADIUS = 2
SCRUBBER_PLAYHEAD_SIZE = (4, 14)
SCRUBBER_PLAYHEAD_RADIUS = 2

SCROLLBAR_WIDTH = 12
SCROLLBAR_RADIUS = RADIUS_CONTROL
SCROLLBAR_BORDER_SPACING = 2

# ---------------------------------------------------------------------------
# Typography
# ---------------------------------------------------------------------------

_FONTS_DIR = "fonts"
_FONT_FILES = (
    "DM_Sans/static/DMSans-Regular.ttf",
    "DM_Sans/static/DMSans-Bold.ttf",
    "DM_Serif_Display/DMSerifDisplay-Regular.ttf",
    "Newsreader/static/Newsreader_14pt-Regular.ttf",
    "Newsreader/static/Newsreader_14pt-SemiBold.ttf",
    "Newsreader/static/Newsreader_9pt-SemiBold.ttf",
)

# role -> (registered family, fallback family, weight)
_FONT_FAMILIES = {
    "heading": ("DM Serif Display", "Georgia", "normal"),
    "speaker": ("DM Serif Display", "Georgia", "normal"),
    "body": ("DM Sans", "Georgia", "normal"),
    "ui": ("DM Sans", "Georgia", "normal"),
    "ui_strong": ("DM Sans", "Georgia", "bold"),
    "meta": ("DM Sans", "Georgia", "normal"),
    "tagline": ("Newsreader 14pt", "Georgia", "normal"),
}

FONT_SIZE_PRESETS = {
    "small": {
        "heading": 22,
        "speaker": 14,
        "body": 14,
        "ui": 14,
        "ui_strong": 14,
        "meta": 11,
        "tagline": 14,
    },
    "medium": {
        "heading": 26,
        "speaker": 16,
        "body": 16,
        "ui": 15,
        "ui_strong": 15,
        "meta": 12,
        "tagline": 16,
    },
    "large": {
        "heading": 30,
        "speaker": 18,
        "body": 18,
        "ui": 17,
        "ui_strong": 17,
        "meta": 13,
        "tagline": 18,
    },
}

_FONTS: dict[str, ctk.CTkFont] = {}
_FONTS_REGISTERED = False


def _register_font_file(path: Path) -> bool:
    """Register one font file for the current process only."""
    try:
        if sys.platform == "darwin":
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            ct = ctypes.CDLL("/System/Library/Frameworks/CoreText.framework/CoreText")
            cf.CFURLCreateFromFileSystemRepresentation.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_long,
                ctypes.c_bool,
            ]
            cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
            cf.CFRelease.argtypes = [ctypes.c_void_p]
            ct.CTFontManagerRegisterFontsForURL.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_void_p,
            ]
            ct.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
            data = os.fsencode(str(path))
            url = cf.CFURLCreateFromFileSystemRepresentation(None, data, len(data), False)
            if not url:
                return False
            try:
                return bool(ct.CTFontManagerRegisterFontsForURL(url, 1, None))
            finally:
                cf.CFRelease(url)
        if sys.platform == "win32":
            from ctypes import wintypes

            gdi = ctypes.WinDLL("gdi32")
            gdi.AddFontResourceExW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                ctypes.c_void_p,
            ]
            gdi.AddFontResourceExW.restype = ctypes.c_int
            return bool(gdi.AddFontResourceExW(str(path), 0x10, None))
        library = ctypes.util.find_library("fontconfig")
        if not library:
            return False
        fc = ctypes.CDLL(library)
        fc.FcConfigGetCurrent.restype = ctypes.c_void_p
        fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        fc.FcConfigAppFontAddFile.restype = ctypes.c_int
        return bool(fc.FcConfigAppFontAddFile(fc.FcConfigGetCurrent(), os.fsencode(path)))
    except OSError, AttributeError:
        return False


def _register_fonts() -> None:
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return
    for relative in _FONT_FILES:
        _register_font_file(asset(str(Path(_FONTS_DIR) / relative)))
    _FONTS_REGISTERED = True


def register_fonts() -> None:
    """Register bundled fonts before creating the Tk root so Tk sees them in its family cache."""
    _register_fonts()


def init_fonts(text_size: str = "medium") -> None:
    """Register bundled fonts and create the shared role fonts. Call once after Tk exists."""
    _register_fonts()
    available = set(tkfont.families())
    default_family = tkfont.nametofont("TkDefaultFont").cget("family")
    sizes = FONT_SIZE_PRESETS.get(text_size, FONT_SIZE_PRESETS["medium"])
    for role, (family, fallback, weight) in _FONT_FAMILIES.items():
        resolved = family if family in available else fallback
        if resolved not in available:
            resolved = default_family
        _FONTS[role] = ctk.CTkFont(family=resolved, size=sizes[role], weight=weight)


def set_text_size(text_size: str) -> None:
    """Resize the shared role fonts so every widget using them updates in place."""
    sizes = FONT_SIZE_PRESETS.get(text_size, FONT_SIZE_PRESETS["medium"])
    for role, font in _FONTS.items():
        font.configure(size=sizes[role])


def font(role: str) -> ctk.CTkFont:
    """Return the shared CTkFont for a typography role."""
    if role not in _FONTS:
        raise RuntimeError("Call theme.init_fonts() after creating the Tk root first")
    return _FONTS[role]
