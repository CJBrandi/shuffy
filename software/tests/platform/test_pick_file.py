"""app.pick_file: the core shows the list and hands over one open file."""

import os

import pytest

from helpers import on_screen, write_app
from shuffy.core.picker import Picker
from shuffy.files import Files

CODE = """
from shuffy import App
app = App()
def got(f):
    print(None if f is None else (f.read(), f.mode))
    app.quit()
@app.on("go")
def go(value): app.pick_file(".txt", got)
@app.on_draw
def draw(screen): screen.text(0, 0, "mine")
app.run()
"""


@pytest.fixture
def started(rig, tmp_path):
    shared = tmp_path / "files"
    (shared / "books").mkdir(parents=True)
    (shared / "books" / "one.TXT").write_text("once")
    (shared / "pic.png").write_text("no")
    os.symlink(tmp_path / "secret", shared / "link.txt")
    (tmp_path / "secret").write_text("secret")
    r = rig(write_app(tmp_path / "app", CODE))
    r.core.launch("test.demo")
    r.until(lambda: r.core._greeted)
    r.controls.push("go")
    r.until(lambda: r.core._pick is not None)
    return r


def test_the_chosen_file_comes_open(started):
    r = started
    assert on_screen(r.shown[-1], "books/", invert=True) and not on_screen(r.shown[-1], "pic.png")
    assert not on_screen(r.shown[-1], "link.txt")
    r.controls.push("select")
    r.until(lambda: on_screen(r.shown[-1], "one.TXT", invert=True))
    r.controls.push("select")
    r.until(lambda: r.core.front is None)
    r.until(r.said("(b'once', 'rb')"))


def test_back_goes_up_and_then_gives_nothing(started):
    r = started
    r.controls.push("select")
    r.controls.push("back")
    r.run_for(0.1)
    assert r.core._pick is not None
    r.controls.push("back")
    r.until(r.said("None"))


def test_home_closes_the_list(started):
    started.controls.push("home")
    started.until(lambda: started.core.front is None)
    assert started.core._pick is None


def test_an_empty_folder(tmp_path):
    picker = Picker(Files(tmp_path / "nothing"), ".txt")
    assert picker.select() and picker.chosen is None
