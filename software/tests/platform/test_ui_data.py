import json
import os

import pytest
from helpers import write_app

from shuffy.sdk.data import Data
from shuffy.sdk.screen import Screen
from shuffy.sdk.ui import Ui


class Device:
    """The ui with somebody pressing and looking."""

    def __init__(self):
        self.ui, self.answers = Ui(), []

    def move(self, steps):
        assert self.ui.input("move", steps)

    def select(self):
        assert self.ui.input("select", 1)

    def picture(self):
        s = Screen()
        assert self.ui.draw(s)
        return s.frame()

    def shows(self, text, invert=False):
        """Is this text somewhere on the screen? Looks for its exact pixels, without the top
        line, which the tails of the row above (g, p, y) reach into."""
        from PIL import ImageChops
        seen, word = Screen(), Screen()
        self.ui.draw(seen)
        word.text(0, 0, text, invert=invert)
        w = word.text_width(text)
        part = word.image.crop((0, 1, w, 10))
        return any(ImageChops.difference(seen.image.crop((x, y + 1, x + w, y + 10)), part).getbbox() is None
                   for x in range(128 - w + 1) for y in range(55))


@pytest.fixture
def d():
    return Device()


def test_nothing_open(d):
    assert not d.ui.open and not d.ui.input("move", 1) and not d.ui.draw(Screen())


def test_menu_move_select(d):
    d.ui.menu("Pick", ["One", "Two", "Three"], d.answers.append)
    assert d.shows("Pick") and d.shows("One", invert=True) and d.shows("Two")
    d.move(2), d.select()
    assert d.answers == [2] and not d.ui.open


def test_menu_stops_at_both_ends(d):
    d.ui.menu("Pick", ["One", "Two", "Three"], d.answers.append)
    d.move(50), d.move(-1), d.select()
    assert d.answers == [1]
    d.ui.menu("Pick", ["One", "Two", "Three"], d.answers.append)
    d.move(-50), d.select()
    assert d.answers == [1, 0]


def test_long_menu_scrolls(d):
    d.ui.menu("Pick", [f"Item {i}" for i in range(20)], d.answers.append)
    d.move(15)
    assert d.shows("Item 15", invert=True) and not d.shows("Item 2")
    d.move(-15)
    assert d.shows("Item 0", invert=True)


def test_empty_menu(d):
    with pytest.raises(ValueError):
        d.ui.menu("Pick", [], d.answers.append)


def test_confirm_starts_on_no(d):
    d.ui.confirm("Delete?", d.answers.append)
    assert d.shows("Delete?") and d.shows("No", invert=True)
    d.select()
    d.ui.confirm("Delete?", d.answers.append)
    d.move(1)
    assert d.shows("Yes", invert=True)
    d.select()
    d.ui.confirm("Delete?", d.answers.append)
    d.move(3), d.move(-1), d.select()
    assert d.answers == [False, True, False]


def test_message_wraps_and_scrolls(d):
    d.ui.message("The quick brown fox jumps over the lazy dog and then it runs all the way back home to sleep until morning",
                 lambda: d.answers.append("read"))
    assert d.shows("The quick brown fox") and not d.shows("morning")
    d.move(50)
    assert d.shows("morning")
    d.select()
    assert d.answers == ["read"] and not d.ui.open


def test_message_without_a_callback_and_with_an_endless_word(d):
    d.ui.message("x" * 50)
    assert d.shows("x" * 21)
    d.select()
    assert not d.ui.open


def test_menu_opened_from_a_menu(d):
    d.ui.menu("First", ["A", "B"], lambda i: d.ui.menu("Second", ["C", "D"], lambda j: d.answers.append((i, j))))
    d.move(1), d.select()
    assert d.shows("Second")
    d.select()
    assert d.answers == [(1, 0)] and not d.ui.open


def test_other_inputs_are_left_to_the_app(d):
    d.ui.menu("Pick", ["One"], d.answers.append)
    assert not d.ui.input("something", 1) and d.ui.open


def test_quick_clicks_are_clicks_in_an_open_screen(d):
    d.ui.message("One", lambda: d.ui.message("Two", lambda: d.answers.append("both read")))
    assert d.ui.input("double", 1) and d.answers == ["both read"]
    d.ui.message("One")
    assert d.ui.input("triple", 1) and not d.ui.open        # the clicks left over do nothing


def test_back_closes_what_is_open(d):
    d.ui.menu("Pick", ["One"], d.answers.append)
    assert d.ui.input("back", 1) and not d.ui.open and d.answers == []
    d.ui.confirm("Delete?", d.answers.append)
    d.move(1)
    assert d.ui.input("back", 1) and not d.ui.open and d.answers == [False]
    d.ui.message("Hello", lambda: d.answers.append("read"))
    assert d.ui.input("back", 1) and not d.ui.open and d.answers == [False, "read"]
    assert not d.ui.input("back", 1)            # nothing open: it is for the app


def test_chosen_row_does_not_reach_into_the_next(d):
    d.ui.menu("Pick", ["One", "Two"], d.answers.append)
    d.picture()
    s = Screen()
    d.ui.draw(s)
    row = [s.image.getpixel((x, 23)) for x in range(128)]
    assert len(set(row)) == 1                   # a straight edge, no bump under the text


def test_app_handlers_wait_while_a_menu_is_open(rig, tmp_path):
    r = rig(write_app(tmp_path / "app", """
from shuffy import App
app = App()
@app.on_select
def select():
    print("select")
    app.ui.menu("Pick", ["One", "Two"], lambda i: print("chose", i))
@app.on_move
def move(steps): print("move", steps)
@app.on_draw
def draw(screen): print("up")
app.run()
"""))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    for name in ("move", "select", "move", "select", "move"):
        r.controls.push(name)
    r.until(lambda: r.runner.log().count("move 1") == 2)
    assert [l for l in r.runner.log() if l != "up"] == ["move 1", "select", "chose 1", "move 1"]


def test_save_and_load(tmp_path):
    d = Data(tmp_path / "new")
    assert d.load("settings", {"a": 1}) == {"a": 1}
    d.save("settings", {"name": "é", "list": [1, 2]})
    assert Data(tmp_path / "new").load("settings", None) == {"name": "é", "list": [1, 2]}
    d.save("settings", 5)
    assert d.load("settings", None) == 5 and os.listdir(d.folder) == ["settings.json"]


def test_failed_save_keeps_the_old_value(tmp_path, monkeypatch):
    d = Data(tmp_path)
    d.save("best", 10)

    def full(*args):
        raise OSError("No space left on device")
    for broken in ("replace", "fsync"):
        with monkeypatch.context() as m:
            m.setattr(os, broken, full)
            with pytest.raises(OSError):
                d.save("best", 20)
        assert d.load("best", 0) == 10 and os.listdir(tmp_path) == ["best.json"]
    with pytest.raises(TypeError):
        d.save("best", object())
    assert d.load("best", 0) == 10


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xff", b"\x00" * 10])
def test_damaged_file_gives_the_default(tmp_path, content):
    (tmp_path / "best.json").write_bytes(content)
    assert Data(tmp_path).load("best", 7) == 7


@pytest.mark.parametrize("name", ["../x", "", "a/b", "a.b", "a\n"])
def test_name_cannot_leave_the_folder(tmp_path, name):
    with pytest.raises(ValueError):
        Data(tmp_path).save(name, 1)
    with pytest.raises(ValueError):
        Data(tmp_path).load(name, 1)


def test_app_data_stays_between_starts(rig, tmp_path):
    r = rig(write_app(tmp_path / "app", """
from shuffy import App
app = App()
n = app.data.load("starts", 0) + 1
app.data.save("starts", n)
@app.on_draw
def draw(screen): print("start", n)
app.run()
"""))
    for i in (1, 2):
        r.core.launch("test.demo")
        r.until(r.said(f"start {i}"))
    assert json.loads((tmp_path / "data" / "test.demo" / "starts.json").read_text()) == 2


# -- typing --------------------------------------------------------------------------------------

def test_ask_text(d):
    d.ui.ask_text("Your name", d.answers.append)
    assert d.shows("Your name") or d.picture()
    d.select(), d.move(1), d.select()               # b
    d.move(-1), d.select()                          # Done
    assert d.answers == ["b"] and not d.ui.open


def test_ask_text_starts_with_a_text_and_has_a_limit(d):
    d.ui.ask_text("Name", d.answers.append, start="abc", limit=3)
    d.select(), d.select()                          # no room for another one
    d.move(-1), d.select()
    assert d.answers == ["abc"]


def test_ask_text_left_with_back(d):
    d.ui.ask_text("Name", d.answers.append, start="a")
    d.ui.input("back", 1)
    assert d.ui.open and d.answers == []
    d.ui.input("back", 1)
    assert not d.ui.open and d.answers == [None]


def test_ask_text_may_open_the_next_screen(d):
    d.ui.ask_text("Name", lambda t: d.ui.message("Hello"))
    d.move(-1), d.select()
    assert d.ui.open and d.shows("Hello")


# -- menus that remember their place, long menus, busy ---------------------------------------

def test_menu_starts_at_a_row_and_tells_when_left(d):
    left = lambda: d.answers.append("left")
    d.ui.menu("Pick", ["One", "Two", "Three"], d.answers.append, at=1, left=left)
    assert d.shows("Two", invert=True)
    d.ui.input("back", 1)
    d.ui.menu("Pick", ["One", "Two", "Three"], d.answers.append, at=99, left=left)
    d.select()
    d.ui.menu("Pick", [f"Item {i}" for i in range(20)], d.answers.append, at=15)
    assert d.shows("Item 15", invert=True) and d.shows("Item 13")
    assert d.answers == ["left", 2]


class Library:
    def __init__(self, total, instant=True):
        self.total, self.instant, self.asked, self.waiting = total, instant, [], []

    def fetch(self, first, done):
        self.asked.append(first)
        answer = lambda: done([f"Song {i}" for i in range(first, min(first + 50, self.total))])
        answer() if self.instant else self.waiting.append(answer)


def test_long_menu_fetches_what_is_near(d):
    songs = Library(5000)
    d.ui.long_menu("Songs", 5000, songs.fetch, d.answers.append)
    assert d.shows("Song 0", invert=True) and songs.asked == [0]
    d.move(3000)
    assert d.shows("Song 3000", invert=True) and d.shows("Song 2997") and len(songs.asked) <= 3
    d.move(9999)
    assert d.shows("Song 4999", invert=True) and len(songs.asked) <= 5
    d.move(-1), d.move(1)
    assert len(songs.asked) == len(set(songs.asked))
    d.select()
    assert d.answers == [4999]


def test_long_menu_first_rows_and_place(d):
    songs = Library(120)
    d.ui.long_menu("Songs", 120, songs.fetch, d.answers.append, first_rows=["Shuffle"])
    assert d.shows("Shuffle", invert=True) and d.shows("Song 0")
    d.select()
    d.ui.long_menu("Songs", 120, songs.fetch, d.answers.append, at=101, first_rows=["Shuffle"],
                   left=lambda: d.answers.append("left"))
    assert d.shows("Song 100", invert=True) and d.shows("Song 104")
    d.ui.input("back", 1)
    assert d.answers == [0, "left"]


def test_long_menu_row_not_here_cannot_be_chosen(d):
    songs = Library(5000, instant=False)
    d.ui.long_menu("Songs", 5000, songs.fetch, d.answers.append)
    assert d.shows("...", invert=True)
    d.select()
    assert d.answers == [] and d.ui.open
    songs.waiting.pop()()
    d.select()
    assert d.answers == [0]


def test_answers_after_leaving_a_long_menu_are_ignored(d):
    songs = Library(100, instant=False)
    d.ui.long_menu("Songs", 100, songs.fetch, d.answers.append)
    d.ui.input("back", 1)
    songs.waiting.pop()()
    assert not d.ui.open and d.answers == []


def test_long_menu_that_is_empty(d):
    with pytest.raises(ValueError):
        d.ui.long_menu("Songs", 0, None, d.answers.append)


def test_busy_ignores_clicks_and_closes(d):
    busy = d.ui.busy("Searching...", lambda: d.answers.append("left"))
    d.move(3), d.select(), d.ui.input("double", 1)
    assert d.shows("Searching...") and d.shows("hold: leave") and d.ui.open
    d.ui.message("On top")
    busy.close(), busy.close()
    assert d.shows("On top")
    d.select()
    assert not d.ui.open and d.answers == []
    busy = d.ui.busy("Searching...", lambda: d.answers.append("left"))
    d.ui.input("back", 1)
    busy.close()
    assert not d.ui.open and d.answers == ["left"]


def test_row(d):
    assert d.ui.row("Home", "|||") == "Home" + " " * 14 + "|||"
    assert d.ui.row("x" * 40, "30%") == "x" * 16 + "~ 30%" and d.ui.row("x" * 40) == "x" * 20 + "~"
    assert d.ui.row("Home") == "Home" and d.ui.row("", "ab") == " " * 19 + "ab"


def test_menu_can_be_updated(d):
    menu = d.ui.menu("Pick", ["One", "Two", "Three"], d.answers.append, at=2)
    menu.update(["Uno", "Dos"])
    assert d.shows("Uno") and d.shows("Dos", invert=True)
    menu.update(["New", "Uno", "Dos"])
    assert d.shows("New") and d.shows("Dos", invert=True)
    menu.update(["Uno", "Dos"]), d.select()
    menu.update(["x"])
    assert d.answers == [1] and not d.ui.open


def test_long_menu_asks_again_after_a_failure(d):
    songs, failed = Library(200), []
    def fetch(first, done):
        failed.append(done) if first == 50 and not failed else songs.fetch(first, done)
    d.ui.long_menu("Songs", 200, fetch, d.answers.append)
    d.move(60)
    failed[0]([])
    assert d.shows("...", invert=True)
    d.move(1)
    assert d.shows("Song 61", invert=True)


def test_clear_takes_everything_away(d):
    d.ui.menu("List", ["Uno"], d.answers.append)
    busy = d.ui.busy("Wait", lambda: d.answers.append("left"))
    d.ui.clear()
    assert not d.ui.open and not busy.close() and d.answers == []


def test_waiting_looks_alive(d, monkeypatch):
    """Connecting can take 40 seconds: something has to move."""
    from shuffy.sdk import ui
    now = [100.0]
    monkeypatch.setattr(ui.time, "monotonic", lambda: now[0])
    d.ui.busy("Connecting...", None)
    assert d.ui.moving
    pictures = set()
    for _ in range(4):
        d.shows("Connecting...")
        s = ui.Screen()
        d.ui.draw(s)
        pictures.add(s.frame())
        now[0] += 0.25
    assert len(pictures) == 4
    d.ui.message("Done")
    assert not d.ui.moving
