"""What the core itself shows: the row of app tiles, the splash and short messages."""

import math

from PIL import Image

from ..manifest import Manifest
from ..sdk.screen import CHAR_W, Screen
from .controls import HOME_S, OFF_S, Input
from .icons import ICONS, POWER, SIZE

FIRST = ("shuffy.music", "shuffy.apps", "shuffy.settings")
TILE, APART = 32, 40        # size of a tile, and from one tile to the next
TILE_Y, NAME_Y, BOTTOM_Y = 2, 38, 52


def menu_order(apps: list[Manifest]) -> list[Manifest]:
    """shuffy's own apps first, then the others by name."""
    return sorted(apps, key=lambda a: (FIRST.index(a.id) if a.id in FIRST else len(FIRST), a.name.casefold()))


def _icon(app: Manifest) -> Image.Image:
    """The app's own picture, else ours, else its first letter. Never an error: the app must stay reachable."""
    if app.icon:
        try:
            with Image.open(app.folder / app.icon, formats=["PNG"]) as picture:
                if picture.size == (SIZE, SIZE):        # known before the pixels are read
                    black = Image.new("RGBA", picture.size, "black")
                    grey = Image.alpha_composite(black, picture.convert("RGBA")).convert("L")
                    return grey.point(lambda v: 255 if v > 127 else 0).convert("1")
        except Exception:       # Pillow has many ways to say that a file is broken
            pass
    s = Screen()
    if app.id in ICONS:
        s.sprite(0, 0, ICONS[app.id])
    else:
        s.text((SIZE - 2 * CHAR_W) // 2, 1, app.name.strip()[0].upper(), size=2)
    return s.image.crop((0, 0, SIZE, SIZE))


def _power_icon() -> Image.Image:
    s = Screen()
    s.sprite(0, 0, ICONS[POWER])
    return s.image.crop((0, 0, SIZE, SIZE))


def _centred(s: Screen, y: int, text: str, size: int = 1):
    s.text((s.WIDTH - s.text_width(text, size)) // 2, y, text, size)


class Menu:
    """One row of tiles, the chosen one in the middle. The last one is always Power."""

    def __init__(self, apps: list[Manifest]):
        self._ids = [a.id for a in apps]
        self._tiles = [(a.name, _icon(a)) for a in apps] + [("Power", _power_icon())]
        self.chosen = 0
        self.notice = ""        # one line at the bottom, gone with the next input

    @property
    def on_power(self) -> bool:
        return self.chosen == len(self._ids)

    def input(self, event: Input) -> str | None:
        """Returns the id of the app to start, if one was chosen."""
        self.notice = ""
        if event.name == "move":
            self.chosen = max(0, min(len(self._ids), self.chosen + event.value))
        elif event.name == "select":
            if not self.on_power:
                return self._ids[self.chosen]
            self.notice = "Hold 3 s to power off"
        return None

    def draw(self, held: float = 0.0) -> bytes:
        """`held`: how long the button has been held on Power, for the bar below it."""
        s = Screen()
        for i in range(max(0, self.chosen - 2), min(len(self._tiles), self.chosen + 3)):
            x = (s.WIDTH - TILE) // 2 + (i - self.chosen) * APART
            s.paste(x + (TILE - SIZE) // 2, TILE_Y + (TILE - SIZE) // 2, self._tiles[i][1])
            s.rect(x, TILE_Y, TILE, TILE)
            if i == self.chosen:
                s.rect(x + 1, TILE_Y + 1, TILE - 2, TILE - 2)
        _centred(s, NAME_Y, self._tiles[self.chosen][0])
        if self.on_power and held > 0:
            s.rect(24, BOTTOM_Y, 80, 8)
            s.rect(24, BOTTOM_Y, 80 * min(1.0, held / HOME_S), 8, fill=True)
        elif self.notice:
            _centred(s, BOTTOM_Y, self.notice)
        return s.frame()


def message(text: str) -> bytes:
    s = Screen()
    _centred(s, 26, text)
    return s.frame()


def splash() -> bytes:
    s = Screen()
    _centred(s, 21, "Shuffy OS", size=2)
    return s.frame()


def countdown(held: float) -> bytes:
    s = Screen()
    _centred(s, 12, "Keep holding:")
    _centred(s, 28, f"off in {max(1, math.ceil(OFF_S - held))}", size=2)
    return s.frame()
