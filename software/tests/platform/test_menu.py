from pathlib import Path

import pytest
from PIL import Image

from shuffy.core import icons
from shuffy.core.controls import Input
from shuffy.core.menu import POWER, Menu, countdown, menu_order, splash
from shuffy.manifest import Manifest


def app(name, app_id=None, folder=Path("/nowhere"), icon=None):
    return Manifest(id=app_id or f"test.{name.lower()}", name=name, version="1.0.0", api=1, run="main.py",
                    permissions=(), requires=(), folder=folder, icon=icon)


def pixels(frame, box=(0, 0, 128, 64)):
    x0, y0, x1, y1 = box
    image = Image.frombytes("1", (128, 64), frame)
    return {(x, y) for x in range(x0, x1) for y in range(y0, y1) if image.getpixel((x, y))}


def moved(menu, steps):
    menu.input(Input("move", steps))
    return menu


def test_order():
    apps = [app("Zebra"), app("Settings", "shuffy.settings"), app("apple"), app("Music", "shuffy.music")]
    assert [a.name for a in menu_order(apps)] == ["Music", "Settings", "apple", "Zebra"]


def test_power_is_always_last():
    menu = Menu([app("One"), app("Two")])
    assert not menu.on_power
    assert moved(menu, 2).on_power
    assert Menu([]).on_power


def test_row_has_ends():
    menu = Menu([app("One"), app("Two")])
    assert moved(menu, -100).chosen == 0
    assert moved(menu, 100).on_power
    assert moved(menu, -1).chosen == 1


def test_select_gives_the_id():
    menu = Menu([app("One"), app("Two")])
    assert menu.input(Input("select")) == "test.one"
    assert moved(menu, 1).input(Input("select")) == "test.two"


def test_other_inputs_choose_nothing():
    menu = Menu([app("One")])
    assert [menu.input(Input(n)) for n in ("back", "double", "triple")] == [None] * 3


def test_select_on_power_only_explains():
    menu = Menu([])
    assert menu.input(Input("select")) is None
    assert menu.notice == "Hold 3 s to power off"


def test_notice_goes_with_the_next_input():
    menu = Menu([app("One")])
    clean = menu.draw()
    menu.notice = "Demo stopped"
    assert menu.draw() != clean
    menu.input(Input("back"))
    assert menu.notice == "" and menu.draw() == clean


@pytest.mark.parametrize("chosen", [0, 2, 4])
def test_chosen_tile_is_in_the_middle(chosen):
    menu = moved(Menu([app(n) for n in ("One", "Two", "Three", "Four")]), chosen)
    lit = pixels(menu.draw(), (0, 0, 128, 36))
    assert {(48, 10), (49, 10), (78, 10), (79, 10)} <= lit         # the frame, 2 pixels thick


def test_neighbours_only_where_there_are_some():
    menu = Menu([app("One"), app("Two")])
    first = pixels(menu.draw(), (0, 0, 128, 36))
    last = pixels(moved(menu, 2).draw(), (0, 0, 128, 36))
    assert not any(x < 48 for x, _ in first) and any(x > 80 for x, _ in first)
    assert not any(x > 80 for x, _ in last) and any(x < 48 for x, _ in last)


def picture(folder, size=(24, 24), name="icon.png"):
    Image.new("1", size, 1).save(folder / name)
    return name


def test_icon_is_drawn(tmp_path):
    menu = Menu([app("One", folder=tmp_path, icon=picture(tmp_path))])
    assert {(x, y) for x in range(52, 76) for y in range(6, 30)} <= pixels(menu.draw())


def test_see_through_parts_of_an_icon_are_dark(tmp_path):
    Image.new("RGBA", (24, 24), (255, 255, 255, 0)).save(tmp_path / "icon.png")
    menu = Menu([app("One", folder=tmp_path, icon="icon.png")])
    assert not pixels(menu.draw(), (52, 6, 76, 30))


@pytest.mark.parametrize("kind", ["missing", "rubbish", "wrong size", "huge", "cut off"])
def test_bad_icon_shows_the_letter(tmp_path, kind):
    path = tmp_path / "icon.png"
    if kind == "rubbish":
        path.write_bytes(b"not a picture")
    elif kind == "wrong size":
        picture(tmp_path, (25, 24))
    elif kind == "huge":
        picture(tmp_path, (20000, 20000))
    elif kind == "cut off":
        Image.effect_noise((24, 24), 90).save(path)
        path.write_bytes(path.read_bytes()[:-60])
    plain = Menu([app("One", folder=tmp_path)]).draw()
    assert Menu([app("One", folder=tmp_path, icon="icon.png")]).draw() == plain
    assert pixels(plain, (52, 6, 76, 30))           # the letter


def test_power_bar_fills():
    menu = Menu([])
    empty, half, full, over = (len(pixels(menu.draw(held), (0, 50, 128, 64))) for held in (0.0, 1.5, 3.0, 5.0))
    assert empty < half < full == over


def test_no_bar_under_an_app():
    menu = Menu([app("One")])
    assert menu.draw(1.5) == menu.draw()


def test_countdown_counts_whole_seconds():
    assert countdown(3.0) == countdown(3.9) != countdown(4.0)
    assert countdown(9.0) == countdown(9.99) == countdown(10.5)     # never "0" or less


def test_splash():
    lit = pixels(splash())
    assert lit and min(x for x, _ in lit) > 5 and max(x for x, _ in lit) < 122


def test_builtin_icons_are_24_by_24():
    assert set(icons.ICONS) == {"shuffy.music", "shuffy.apps", "shuffy.settings", "shuffy.breakout", "shuffy.nearby", POWER}
    for rows in icons.ICONS.values():
        assert len(rows) == 24 and {len(r) for r in rows} == {24} and set("".join(rows)) == {"#", "."}
