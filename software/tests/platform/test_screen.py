from PIL import Image

from shuffy.sdk.screen import Screen


def lit(screen):
    return {(x, y) for x in range(128) for y in range(64) if screen.image.getpixel((x, y))}


def test_frame_layout():
    s = Screen()
    s.pixel(0, 0), s.pixel(127, 63)
    assert len(s.frame()) == 1024
    assert s.frame()[0] == 0x80 and s.frame()[-1] == 0x01 and sum(s.frame()) == 0x81


def test_rect_uses_width_and_height():
    s = Screen()
    s.rect(10, 10, 3, 2, fill=True)
    assert lit(s) == {(x, y) for x in (10, 11, 12) for y in (10, 11)}


def test_outline_and_erase():
    s = Screen()
    s.rect(0, 0, 5, 5)
    assert len(lit(s)) == 16
    s.rect(0, 0, 5, 5, fill=True, on=False)
    assert lit(s) == set()


def test_empty_rect_draws_nothing():
    s = Screen()
    s.rect(5, 5, 0, 3, fill=True), s.rect(5, 5, -2, 3)
    assert lit(s) == set()


def test_drawing_off_screen_is_harmless():
    s = Screen()
    s.pixel(-1, 500), s.line(-50, -50, 300, 300), s.rect(120, 60, 50, 50), s.circle(-5, 70, 20, fill=True)
    s.text(-40, -5, "hello"), s.text(1000, 1000, "hello"), s.sprite(126, 62, ["####", "####"])
    s.paste(-3, 60, Image.new("1", (10, 10), 1))
    assert len(s.frame()) == 1024


def test_line_circle_sprite_paste():
    s = Screen()
    s.line(0, 0, 3, 0)
    assert lit(s) == {(0, 0), (1, 0), (2, 0), (3, 0)}
    s.clear()
    s.sprite(5, 6, ["#.#", ".#."])
    assert lit(s) == {(5, 6), (7, 6), (6, 7)}
    s.clear()
    s.circle(20, 20, 4)
    assert (16, 20) in lit(s) and (24, 20) in lit(s) and (20, 20) not in lit(s)
    s.clear()
    s.paste(2, 3, Image.new("L", (2, 1), 255))
    assert lit(s) == {(2, 3), (3, 3)}


def test_text_size_and_width():
    s = Screen()
    assert s.text_width("abcd") == 24 and s.text_width("abcd", size=2) == 48 and s.text_width("") == 0
    s.text(0, 0, "H")
    small = len(lit(s))
    s.clear()
    s.text(0, 0, "H", size=2)
    assert small > 0 and len(lit(s)) == 4 * small


def test_inverted_text_is_dark_on_light():
    s = Screen()
    s.text(0, 0, "H", invert=True)
    assert (0, 0) in lit(s) and 0 < len(lit(s)) < 6 * 11


def test_text_the_font_cannot_draw():
    s, plain = Screen(), Screen()
    s.text(0, 0, "é 漢 🎮 \x07"), plain.text(0, 0, "é ? ? ?")
    assert s.frame() == plain.frame() and lit(s)


def test_text_accepts_numbers_and_line_breaks():
    s, plain = Screen(), Screen()
    s.text(0, 0, 42), s.text(0, 11, "a\nb")
    plain.text(0, 0, "42"), plain.text(0, 11, "a"), plain.text(0, 22, "b")
    assert s.frame() == plain.frame()
