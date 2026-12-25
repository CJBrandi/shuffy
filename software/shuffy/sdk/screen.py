"""What an app draws on: 128x64 pixels, each on or off."""

import unicodedata

from PIL import Image, ImageDraw, ImageFont

# the 6x11 bitmap font that comes with Pillow; older versions have it as the plain default
_FONT = getattr(ImageFont, "load_default_imagefont", ImageFont.load_default)()
CHAR_W, LINE_H = 6, 11


def _drawable(text) -> str:
    """The font only has Latin letters. Anything else becomes a question mark."""
    text = unicodedata.normalize("NFC", str(text))
    return "".join(c if c.isprintable() and ord(c) < 256 else "?" for c in text)


class Screen:
    WIDTH = 128
    HEIGHT = 64

    def __init__(self):
        self.image = Image.new("1", (self.WIDTH, self.HEIGHT))
        self._draw = ImageDraw.Draw(self.image)

    def clear(self):
        self.image.paste(0, (0, 0, self.WIDTH, self.HEIGHT))

    def text(self, x: int, y: int, text, size: int = 1, invert: bool = False):
        """Each letter is 6 wide and 11 high, times size."""
        for i, line in enumerate(str(text).split("\n")):
            line, top = _drawable(line), round(y) + i * LINE_H * size
            if not line:
                continue
            w = len(line) * CHAR_W
            mask = Image.new("1", (w, LINE_H))
            ImageDraw.Draw(mask).text((0, 0), line, fill=1, font=_FONT)
            if size > 1:
                mask = mask.resize((w * size, LINE_H * size), Image.Resampling.NEAREST)
            if invert:
                self.rect(x, top, mask.width, mask.height, fill=True)
            self.image.paste(0 if invert else 1, (round(x), top), mask)

    def text_width(self, text, size: int = 1) -> int:
        return max(len(line) for line in str(text).split("\n")) * CHAR_W * size

    def pixel(self, x: int, y: int, on: bool = True):
        self._draw.point((round(x), round(y)), fill=int(on))

    def line(self, x0: int, y0: int, x1: int, y1: int):
        self._draw.line((round(x0), round(y0), round(x1), round(y1)), fill=1)

    def rect(self, x: int, y: int, w: int, h: int, fill: bool = False, on: bool = True):
        x, y, w, h = round(x), round(y), round(w), round(h)
        if w > 0 and h > 0:
            self._draw.rectangle((x, y, x + w - 1, y + h - 1), outline=int(on), fill=int(on) if fill else None)

    def circle(self, x: int, y: int, r: int, fill: bool = False):
        x, y, r = round(x), round(y), round(r)
        if r >= 0:
            self._draw.ellipse((x - r, y - r, x + r, y + r), outline=1, fill=1 if fill else None)

    def sprite(self, x: int, y: int, rows: list[str]):
        """A small picture written as text: "#" is a lit pixel, anything else is left alone."""
        for dy, row in enumerate(rows):
            for dx, c in enumerate(row):
                if c == "#":
                    self.pixel(round(x) + dx, round(y) + dy)

    def paste(self, x: int, y: int, image: Image.Image):
        self.image.paste(image.convert("1"), (round(x), round(y)))

    def frame(self) -> bytes:
        return self.image.tobytes()
