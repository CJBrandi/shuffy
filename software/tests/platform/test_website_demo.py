"""The demo on the website shows Shuffy OS as it is: the same turns and clicks, on the real apps and
on the page, must give the same pixels. If this fails after a change to a screen, change
website/assets/player.js too."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import APPS, Person
from PIL import Image
from test_catalog_flow import Copy

from shuffy.core import menu as core_menu
from shuffy.core.app_service import AppService
from shuffy.installer import Installer
from shuffy.manifest import load_manifest
from shuffy.sim import pretend
from shuffy.sim.pretend import Song
from shuffy.store import Store

HERE = Path(__file__).parent
SITE = HERE.parents[2] / "website" / "assets"
pytestmark = [pytest.mark.skipif(not shutil.which("node"), reason="needs node"),
              pytest.mark.skipif(not SITE.is_dir(), reason="the website is not here")]

SONGS = [("Drift", "Blue Lamp", 194), ("Slow Rain", "Tin Roof", 227), ("The Long Way Home", "Night Bus", 251), ("Green Room", "Low Tide", 178),
         ("Harbor Lights", "Blue Lamp", 209), ("Second Cup of Coffee on the Porch", "Tin Roof", 186), ("Last Stop", "Night Bus", 233),
         ("Paper Boats", "Low Tide", 162)]
PLAYLISTS = {"Morning run": (0, 6, 3, 4), "Slow evening": (1, 2, 5, 7)}
BUSY = ("wait", 1300)       # the page pretends to search or connect for a moment


@pytest.fixture
def demo(tmp_path):
    def run(*steps) -> list[bytes]:
        picture = Image.open(SITE / "font.png").convert("RGBA")
        rows = ["".join("1" if picture.getpixel((x, y))[3] > 127 else "0" for x in range(picture.width)) for y in range(picture.height)]
        (tmp_path / "font.json").write_text(json.dumps(rows))
        done = subprocess.run(["node", HERE / "website_demo.js", SITE / "player.js", tmp_path / "font.json", json.dumps(steps)],
                              capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return [bytes.fromhex(line) for line in done.stdout.split()]
    return run


@pytest.fixture
def real(rig, tmp_path, monkeypatch, web):
    """Everything as on the page: the songs, the networks and the headphones, and the app list of this repository."""
    monkeypatch.setattr(pretend.PretendWifi, "NETWORKS", {"Home": (4, True, True), "Cafe": (3, False, True), "Library": (2, True, True)})
    monkeypatch.setattr(pretend.PretendWifi, "HIDDEN", {})
    monkeypatch.setattr(pretend.PretendWifi, "PASSWORD", "aaaaaaaa")
    monkeypatch.setattr(pretend.PretendBluetooth, "DEVICES", {"01": "Big Cans", "02": "Pocket Buds"})
    songs = [Song(f"{i}.mp3", title, artist, float(length)) for i, (title, artist, length) in enumerate(SONGS)]
    lists = {name: [f"{i}.mp3" for i in some] for name, some in PLAYLISTS.items()}
    shutil.copytree(APPS / "drop", tmp_path / "drop")       # with the page's address and code. Without Wi-Fi: as it is there
    with open(tmp_path / "drop" / "receive.py", "a") as f:
        f.write(f"""
local_address = lambda: "192.168.1.23" if __import__("os").path.exists({str(tmp_path / "joined")!r}) else None
Receiver.start = lambda self: setattr(self, "port", 8080)
secrets.randbelow = lambda n: 500000
""")
    apps = core_menu.menu_order([load_manifest(tmp_path / "drop" if a == "drop" else APPS / a)
                                 for a in ("music", "apps", "settings", "breakout", "drop", "nearby")])
    Copy(tmp_path, web)
    installer = Installer(Store(tmp_path / "root"), tmp_path / "system", tmp_path / "data", catalog=f"{web.url}/index.json")
    return Person(rig, tmp_path, "music", *apps[1:], songs=songs, playlists=lists, more=[AppService(installer)])


def rows(frame: bytes) -> str:
    picture = Image.frombytes("1", (128, 64), frame)
    return "\n".join("".join(" #"[bool(picture.getpixel((x, y)))] for x in range(128)) for y in range(64))


def compare(real, demo, *steps):
    """Do the steps on both and look at each picture."""
    frames = demo(*steps)[1:]
    for n, ((what, *value), page) in enumerate(zip(steps, frames)):
        if what == "turn":
            real.turn(value[0])
        elif what == "click":
            real.click()
        elif what == "hold":
            real.push("back" if value[0] < 3000 else "home")
        if steps[n + 1:n + 2] == (BUSY,):       # on the page, the search has only begun
            continue
        try:
            real.r.until(lambda: real.r.shown[-1] == page, 3)
        except AssertionError:
            raise AssertionError(f"after {steps[:n + 1]}: the page shows\n{rows(page)}\nshuffy shows\n{rows(real.r.shown[-1])}\n{real.r.runner.log()[-5:]}") from None


BACK, MENU = ("hold", 700), ("hold", 3100)
FROM_START = (BACK, MENU)       # the page opens in the middle of a song, a real shuffy on the list


def in_menu(real, demo, *steps):
    real.click()                # Shuffle all: from here on, "Now playing" is the first row, as on the page
    real.push("home")
    frames = demo(*FROM_START, *steps)
    compare(real, lambda *_: [b"", *frames[2:]], ("wait", 0), *steps)


def test_menu(real, demo):
    in_menu(real, demo, *[("turn", 1)] * 6, ("click",), ("turn", 1), ("turn", -9))


def test_music_lists(real, demo):
    in_menu(real, demo, ("click",), ("turn", 2), ("click",), ("turn", 1), ("click",), ("turn", 4), ("turn", -1), BACK, BACK, ("turn", 1), ("click",),
            ("turn", 3), ("click",), BACK, BACK, ("turn", 1), ("click",), ("turn", 5), ("turn", 2), ("turn", -5), BACK, BACK)


@pytest.mark.parametrize("song", range(1, 9))
def test_playing_screen(real, demo, song):
    in_menu(real, demo, ("click",), ("turn", 4), ("click",), ("turn", song), ("click",), ("turn", 3), ("click",), ("turn", -20))


def test_settings(real, demo):
    in_menu(real, demo, ("turn", 2), ("click",), ("turn", 2), ("click",), ("turn", 4), ("turn", 50), ("click",), ("turn", 1), ("click",), ("turn", 2),
            ("click",), ("turn", 2), ("turn", -3))


def test_device_name(real, demo):
    in_menu(real, demo, ("turn", 2), ("click",), ("turn", 4), ("click",), BACK, ("turn", 1), ("click",), ("turn", 1), ("click",), ("turn", 9), ("click",),
            ("turn", 1), ("click",), ("turn", -10), ("click",), ("turn", 1), ("click",), ("turn", 1), ("click",), ("click",), ("turn", 1), ("click",),
            ("turn", 1), ("turn", 8), ("click",), ("turn", 6), ("turn", -9), ("turn", -1), ("click",), ("turn", 1), ("turn", -1), ("turn", 1), ("click",))


def test_empty_device_name(real, demo):
    in_menu(real, demo, ("turn", 2), ("click",), ("turn", 4), ("click",), *[BACK] * 6, ("turn", -1), ("click",), ("click",), BACK)


def test_wifi(real, demo):
    letter = (("click",), ("click",))
    in_menu(real, demo, ("turn", 2), ("click",), ("turn", 1), ("click",), BUSY, ("click",), *letter, ("turn", -1), ("click",), ("click",), ("turn", 1),
            *letter * 7, ("turn", -1), ("click",), BUSY, ("click",), ("click",), BACK, ("turn", 1), ("click",), ("turn", 1), ("click",), BUSY, ("click",),
            ("turn", -1), ("click",), BACK, ("turn", 9), ("click",), ("turn", 1), ("click",), BACK, ("turn", -9))


LETTER, DONE = (("click",), ("click",)), (("turn", -1), ("click",))
TO_WIFI = (("turn", 2), ("click",), ("turn", 1), ("click",), BUSY)


def test_network_that_is_not_in_the_list(real, demo):
    """There is no answer, and what was typed is still there. Without a password, with a short one, with a long one."""
    in_menu(real, demo, *TO_WIFI, ("turn", 3), ("click",), *LETTER, *DONE, *DONE, BUSY, ("click",), *DONE, *LETTER, *DONE, ("click",), *LETTER * 7,
            *DONE, BUSY, ("click",), *DONE, BACK, *LETTER, *DONE, BUSY, ("click",), BACK, BACK)


def test_forgotten_network_asks_again(real, demo):
    in_menu(real, demo, *TO_WIFI, ("click",), *LETTER * 8, *DONE, BUSY, ("click",), ("turn", 3), ("click",), *LETTER, *DONE, ("click",), ("click",),
            *LETTER, *DONE, ("turn", 1), ("click",), BACK, ("turn", -3), ("click",), ("click",), ("turn", 1), ("click",), ("click",), *DONE)


def test_bluetooth(real, demo):
    in_menu(real, demo, ("turn", 2), ("click",), ("click",), ("click",), BUSY, ("turn", 1), ("click",), BUSY, ("click",), BACK, ("turn", 2), ("click",),
            ("turn", 3), ("click",), ("turn", -2), ("click",), ("click",), ("click",), ("click",), ("turn", 1), ("click",), ("turn", 1), ("click",))


def test_apps(real, demo):
    in_menu(real, demo, ("turn", 1), ("click",), ("turn", 2), ("click",), BACK, ("turn", -1), ("click",), BUSY, ("click",), BACK)


def test_get_apps(real, demo):
    in_menu(real, demo, ("turn", 1), ("click",), ("click",), BUSY, ("click",), BUSY, ("turn", 1), ("click",), ("turn", 1), ("turn", 9), ("click",),
            ("turn", -1), ("click",), BACK, BACK, ("turn", 1), ("click",), BUSY, ("turn", 1), ("click",), ("turn", 2), ("turn", 9), ("turn", -1), BACK,
            ("turn", -1), ("click",), ("click",), ("turn", 1), ("turn", -1), ("click",), BACK, BACK)


def test_drop(real, demo, tmp_path):
    in_menu(real, demo, ("turn", 4), ("click",), ("turn", 1), ("click",), BACK)


def test_drop_with_wifi(real, demo, tmp_path):
    (tmp_path / "joined").touch()
    in_menu(real, demo, *TO_WIFI, ("turn", 1), ("click",), BUSY, ("click",), MENU, ("turn", 2), ("click",), ("turn", 1))


def test_nearby(real, demo):
    in_menu(real, demo, ("turn", 5), ("click",), BUSY, ("turn", 1), ("click",), BACK, ("turn", 1), ("turn", -9), ("click",), BACK, BACK)


def test_nearby_without_wifi(real, demo):
    in_menu(real, demo, *TO_WIFI, ("turn", 9), ("click",), ("turn", 1), ("click",), MENU, ("turn", 3), ("click",), ("turn", 1), BACK)


def test_breakout_before_the_start(real, demo):
    in_menu(real, demo, ("turn", 3), ("click",), ("turn", 5), ("turn", -20), ("turn", 40))


def test_splash_and_switching_off(demo):
    frames = demo(BACK, MENU, ("turn", 9), ("press", 1500), ("wait", 1600), ("wait", 1600), ("release",), ("press", 2100), ("wait", 800))
    dark = bytes(1024)
    assert frames[5] == core_menu.message("Powering off") and frames[6] == dark
    assert frames[9] == core_menu.splash()
    frames = demo(BACK, ("press", 7050), ("wait", 3000))
    assert frames[2] == core_menu.countdown(7.05) and frames[3] == core_menu.message("Powering off")


def test_after_switching_off_the_song_waits(real, demo):
    """As with MPD's state file (restore_paused in etc/mpd-os.conf): the same songs, paused where they were."""
    frames = demo(("click",), BACK, ("wait", 0), ("click",), ("hold", 10100), ("wait", 5000), ("hold", 2100), ("wait", 3000), ("click",), ("wait", 500))
    assert frames[8] == frames[2], "Music, with Now playing first"
    assert frames[10] == frames[1], "the song, paused where it was"
