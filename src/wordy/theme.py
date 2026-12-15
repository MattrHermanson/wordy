"""UI color themes. Palette values come from the style guide in AGENTS.md."""

import customtkinter as ctk

LIGHT_PALETTE = {
    "primary": "#95271D",
    "secondary": "#60241E",
    "accent": "#E77B49",
    "background": "#F8EADC",
    "surface": "#F3D2AF",
    "text": "#1A0A08",
}

# Dark mode currently mirrors light mode. Change these values independently once a dark palette
# is designed; widgets already pick the active mode's color.
DARK_PALETTE = dict(LIGHT_PALETTE)

# Speaker accents rotate through palette roles so renaming never changes a speaker's color.
SPEAKER_ROLES = ("primary", "accent", "secondary", "text")


def _mix(color_a: str, color_b: str, ratio: float) -> str:
    """Blend two #RRGGBB colors; ratio 0 keeps color_a, 1 yields color_b."""
    a = [int(color_a[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(color_b[i : i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(x + (y - x) * ratio) for x, y in zip(a, b, strict=True)]
    return "#" + "".join(f"{channel:02X}" for channel in mixed)


def _tokens(palette: dict[str, str]) -> dict[str, str]:
    tokens = dict(palette)
    tokens.setdefault("text_hover", _mix(tokens["text"], tokens["background"], 0.4))
    return tokens


LIGHT = _tokens(LIGHT_PALETTE)
DARK = _tokens(DARK_PALETTE)
PALETTES = {"light": LIGHT, "dark": DARK}


def theme(name: str) -> tuple[str, str]:
    """Return a (light, dark) color pair for customtkinter widgets."""
    return (LIGHT[name], DARK[name])


def resolve(name: str) -> str:
    """Return the concrete color for the active appearance mode (for plain tk widgets)."""
    palette = DARK if ctk.get_appearance_mode() == "Dark" else LIGHT
    return palette[name]


def speaker_color(index: int) -> tuple[str, str]:
    """Return a (light, dark) accent pair for the speaker at `index`, cycling as needed."""
    return theme(SPEAKER_ROLES[index % len(SPEAKER_ROLES)])
