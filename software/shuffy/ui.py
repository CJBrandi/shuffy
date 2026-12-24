"""Screens for the 128x64 OLED. Drawing goes through a small Surface interface.

Surface:
  text(x, y, s)              draw a string, top-left corner at (x, y)
  rect(x0, y0, x1, y1)       filled rectangle, inclusive corners
  clear()                    blank the screen

The hardware adapter (hw.py) wraps luma.oled. Tests pass a recording surface.
The hardware adapter turns the picture if needed (config.OLED_ROTATE), so the
drawing code below uses normal, unrotated coordinates.
"""

WIDTH = 128
HEIGHT = 64
CHARS_PER_LINE = 21   # default PIL font, about 6 px per character


def clip(s: str, n: int = CHARS_PER_LINE) -> str:
    return s if len(s) <= n else s[: n - 1] + "~"


def render_player(surface, *, title: str, volume: int, playing: bool):
    surface.clear()
    surface.text(0, 0, "shuffy")
    surface.text(0, 16, (title or "(nothing playing)")[:CHARS_PER_LINE])   # the rest goes on line 2, so nothing is cut here
    surface.text(0, 28, clip(title[CHARS_PER_LINE:].lstrip()))
    surface.text(0, 44, "playing" if playing else "paused")
    surface.text(WIDTH - 6 * 4 - 1, 44, f"{volume:>3d}%")
    bar_w = int((WIDTH - 2) * max(0, min(100, volume)) / 100)
    surface.rect(0, 58, bar_w, 61)


def render_message(surface, *, title: str, detail: str = ""):
    surface.clear()
    surface.text(0, 20, clip(title))
    if detail:
        surface.text(0, 34, clip(detail))
