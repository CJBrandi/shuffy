import io
import random

import pytest
from PIL import Image, ImageDraw, ImageFont

from shuffy_emulator import reader
from shuffy_emulator.cli import Usage, split

FONT = getattr(ImageFont, "load_default_imagefont", ImageFont.load_default)()


def screen(*texts):
    image = Image.new("1", (128, 64))
    draw = ImageDraw.Draw(image)
    for x, y, text, size, invert in texts:
        mask = Image.new("1", (len(text) * 6, 11))
        ImageDraw.Draw(mask).text((0, 0), text, fill=1, font=FONT)
        mask = mask.resize((mask.width * size, 11 * size), Image.Resampling.NEAREST)
        if invert:
            draw.rectangle((x, y, x + mask.width - 1, y + mask.height - 1), fill=1)
        image.paste(0 if invert else 1, (x, y), mask)
    return image


def test_text_anywhere():
    assert reader.read(screen((0, 0, "Wi-Fi password", 1, False), (37, 21, "hell_", 1, False), (1, 53, "9%", 1, False)).tobytes()) \
        == ["Wi-Fi password", "hell_", "9%"]


def test_highlight_and_columns():
    assert reader.read(screen((0, 10, "ghi", 1, False), (40, 10, "mno", 1, True), (90, 10, "tuv", 1, False)).tobytes()) == ["ghi  [mno]  tuv"]


def test_large_text():
    assert reader.read(screen((4, 21, "Shuffy OS", 2, False)).tobytes()) == ["Shuffy OS"]


def test_drawings_are_no_text():
    image = screen((40, 50, "Music", 1, False))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 5, 80, 35), outline=1)
    draw.ellipse((55, 10, 75, 30), fill=1)
    assert reader.read(image.tobytes()) == ["Music"]
    assert reader.read(bytes(1024)) == [] and reader.read(b"\xff" * 1024) == []


def test_png_is_the_picture():
    data = random.Random(2).randbytes(1024)
    image = Image.open(io.BytesIO(reader.png(data, 3)))
    assert image.size == (384, 192) and image.convert("1").resize((128, 64), Image.Resampling.NEAREST).tobytes() == data


@pytest.mark.parametrize("words,steps", [
    (["on,", "turn", "-2,", "wait", "Wi-Fi, home,", "see"], [["on"], ["turn", "-2"], ["wait", "Wi-Fi, home"], ["see"]]),
    (['on, turn 3, wait "a, b", see'], [["on"], ["turn", "3"], ["wait", "a, b"], ["see"]]),
    (["on,", 'wait "Wi-Fi, home" 15,', "see"], [["on"], ["wait", "Wi-Fi, home", "15"], ["see"]]),
    (["click"], [["click"]]), ([], []), ([","], [])])
def test_split(words, steps):
    assert split(words) == steps
