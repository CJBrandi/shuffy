from shuffy import ui
from shuffy.mpd import parse_pairs, quote


class Rec:
    def __init__(self):
        self.ops = []

    def clear(self):
        self.ops.append(("clear",))

    def text(self, x, y, s):
        self.ops.append(("text", x, y, s))

    def rect(self, x0, y0, x1, y1):
        self.ops.append(("rect", x0, y0, x1, y1))

    def show(self):
        self.ops.append(("show",))


def texts(rec):
    return [op[3] for op in rec.ops if op[0] == "text"]


def test_player_screen_shows_title_and_volume():
    r = Rec()
    ui.render_player(r, title="Hello", volume=30, playing=True)
    assert texts(r) == ["shuffy", "Hello", "", "playing", " 30%"]


def test_long_titles_are_clipped_to_two_lines():
    r = Rec()
    ui.render_player(r, title="a" * 60, volume=10, playing=True)
    assert all(len(s) <= ui.CHARS_PER_LINE for s in texts(r))


def test_volume_bar_is_proportional_and_bounded():
    r = Rec()
    ui.render_player(r, title="", volume=250, playing=False)
    rect = [op for op in r.ops if op[0] == "rect"][0]
    assert rect[3] <= ui.WIDTH - 2


def test_mpd_quote_escapes_quotes_and_backslashes():
    assert quote('a"b\\c') == '"a\\"b\\\\c"'


def test_mpd_parse_pairs_first_value_wins():
    assert parse_pairs(["Title: One", "Title: Two", "file: a/b.mp3"]) == {"Title": "One", "file": "a/b.mp3"}


def test_long_title_loses_no_letter_between_the_lines():
    lines = {}

    class S:
        def clear(self): lines.clear()
        def rect(self, *a): pass
        def text(self, x, y, s): lines[y, x] = s

    title = "Artist - Song title that is long"
    ui.render_player(S(), title=title, volume=50, playing=True)
    assert (lines[16, 0] + lines[28, 0]).replace(" ", "") == title.replace(" ", "")
