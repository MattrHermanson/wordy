# Theme, Styling, and Assets

`src/wordy/app/theme.py` is the single source of truth for visual customization: palette
and semantic colour tokens, typography, asset/icon paths, radii, spacing, and component
sizing. UI modules must consume it (`theme("...")`, `resolve("...")`, `font("...")`,
`ICON_ASSETS`, `ICON_SIZES`, and the exported size constants) instead of hardcoding hex
colours, font families/sizes, asset filenames, or shared component dimensions. Change the
look in `theme.py`, not in individual widgets. `scripts/check_rules.py` enforces the
mechanical literal checks for colours, font families, and asset filenames.

`STYLE.md` (local-only, gitignored) is the design authority for brand voice, palette
ratios, typography rules, iconography, and tactile paper styling. After style-related
changes, verify the landing screen, bubbles, scrubber/status bar, settings, and tips at
each text-size preset.

## Colour

Core palette values in `theme.py:LIGHT_PALETTE` mirror `STYLE.md`. Derived/semantic tokens
(`rule_on_surface`, `selection_bg`, `progress`, `playhead`, `tip_border`, etc.) are built
in `_tokens()`; add a semantic token there before using it. Dark mode currently mirrors
light mode (`DARK_PALETTE = dict(LIGHT_PALETTE)`) because no dark palette has been
designed. Never introduce pure white/black; the guide forbids them.

**Color Palette:**

- primary: #95271D
- secondary: #60241E
- accent: #E77B49
- background: #F8EADC
- surface: #D7BC9C
- text: #1A0A08

## Typography

Typography lives in three tables in `theme.py`: `_FONT_FILES` (bundled TTF registration),
`_FONT_FAMILIES` (role → family/fallback/weight), and `FONT_SIZE_PRESETS` (role sizes for
small/medium/large). `App.__init__` calls `theme.register_fonts()` **before**
`super().__init__()` creates the Tk root, because Tk caches its font-family list on first
query; registering afterward works in dev but can leave bundled fonts falling back to
Georgia in the packaged app. `theme.init_fonts()` then creates the shared role fonts after
Tk exists; `set_text_size()` reconfigures them in place so widgets update live. Use
`font("body")`, `font("speaker")`, `font("meta")`, etc. When adding or changing a role,
update all three tables and verify registration; the fallback is Georgia. Do not create
standalone `CTkFont` objects in UI modules unless they are `tk.Text` fonts derived from a
role (as in `Bubble`).

## Assets

Bundled assets live under `src/wordy/app/assets/` and are declared in `theme.py`
(`ICON_ASSETS`, `WORDMARK_ASSET`, `APP_ICON_ASSET`). Mono icons are recoloured from their
alpha channel by `utils.load_icon` / `utils.load_photo_icon`; full-colour art (the wordmark)
uses `utils.load_image`. When adding or swapping an icon, add/move its file under `assets/`
and register it in `theme.py`—do not hardcode paths or sizes in widgets. Used brand SVGs and
their PNG renders live together; unused concept SVGs remain under the ignored `brand/`
directory (see `STYLE.md` §8).

`config.asset()` is the way to resolve bundled assets (`src/wordy/app/assets/`). Bundled
fonts are registered from `src/wordy/app/assets/fonts/` by `theme.py`; only if native
registration is unavailable does typography fall back to Georgia. Do not reintroduce Arial
or add font paths outside `theme.py`.

## Tunables

Reusable visual tunables belong in `theme.py` (for example `TIP_WIDTH`, `TIP_PADDING`,
`TIP_MARGIN`, `COPY_BUTTON_SIZE`, `COPY_BUTTON_INSET`, `COPY_HEADER_RESERVE`, `SCRUBBER_*`,
`TRANSPORT_BUTTON_SIZE`). Avoid reintroducing local styled constants such as old
`TipPopup.WIDTH`/`PADDING`/`DISMISS_ICON` or `Scrubber.BUTTON_SIZE`.
