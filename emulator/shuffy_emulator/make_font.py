"""Writes font.py from the bitmap font inside Pillow, the one apps for shuffy are drawn with."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

font = getattr(ImageFont, "load_default_imagefont", ImageFont.load_default)()
glyphs = {}
for code in [*range(33, 127), *range(161, 256)]:
    image = Image.new("1", (6, 11))
    ImageDraw.Draw(image).text((0, 0), chr(code), fill=1, font=font)
    rows = tuple(sum(bool(image.getpixel((x, y))) << (4 - x) for x in range(5)) for y in range(11))
    if any(rows):       # the sixth column can hold the beginning of the next letter
        if glyphs.setdefault(rows, chr(code)) != chr(code):
            print(f"{chr(code)!r} looks like {glyphs[rows]!r}")
lines = "\n".join(f"    {bytes(rows)!r}: {letter!r}," for rows, letter in glyphs.items())
Path(__file__).with_name("font.py").write_text(
    f'"""Made by make_font.py. 11 rows of the first 5 pixels, one byte each -> letter."""\n\nGLYPHS = {{\n{lines}\n}}\n', encoding="utf-8")
print(len(glyphs), "letters")
