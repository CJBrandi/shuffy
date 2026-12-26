"""The core on real parts. The parts are pretend, everything between them and the apps is not."""

import functools
import os
import shutil
import signal
import tempfile
import threading
import time
from pathlib import Path

import pytest

from fakes import Card, FakeLinux, FakeMPD
from helpers import HELLO, Clock, on_screen, write_app
from shuffy import hw
from shuffy.core import __main__ as start
from shuffy.core.command import ask
from shuffy.core.controls import HOME_S, Input
from shuffy.mpd import MPDClient
from shuffy.services.library import Song
from shuffy.services.music import MusicService
from shuffy.services import real_services
from shuffy.services.system import SystemService
from shuffy.services.volume import CONTROLS, VolumeService, level
from shuffy.store import Store, own_apps


class Pins:
    def __init__(self, pressed=False):
        self.pressed = pressed

    def button_pressed(self):
        if isinstance(self.pressed, Exception):
            raise self.pressed
        return self.pressed

    def oled_pins(self):
        return None


# -- the knob ------------------------------------------------------------------
def knob(pressed=False):
    clock, pins = Clock(), Pins(pressed)
    return start.RealKnob(pins, clock), pins, clock


def set_button(k, pins, pressed):
    pins.pressed = pressed
    assert k.look()


def test_a_click_and_turns_arrive_in_order():
    k, pins, clock = knob()
    k.encoder_turned(1)
    k.encoder_turned(1)
    set_button(k, pins, True)
    clock.now += 0.1
    set_button(k, pins, False)
    k.encoder_turned(-1)
    assert k.poll(clock()) == [Input("move", 2), Input("select"), Input("move", -1)]


def test_a_late_core_still_sees_how_long_the_press_was():
    k, pins, clock = knob()
    set_button(k, pins, True)
    clock.now += 0.1
    set_button(k, pins, False)
    clock.now += 20         # the core was busy
    assert k.poll(clock()) == [Input("select")]


def test_the_press_that_switched_on_is_no_input():
    k, pins, clock = knob(pressed=True)
    clock.now += 12
    assert k.look() and k.poll(clock()) == []
    set_button(k, pins, False)
    assert k.poll(clock()) == []
    set_button(k, pins, True)
    set_button(k, pins, False)
    assert k.poll(clock()) == [Input("select")]


@pytest.mark.parametrize("seen", [(1, 1, 1), (0, 1, 1)])    # what one look can meet while the contacts chatter
def test_chatter_is_one_click(seen):
    k, pins, clock = knob()
    for pressed in (*seen, *(not s for s in seen)):
        set_button(k, pins, bool(pressed))
        clock.now += start.LOOK_S
    assert k.poll(clock()) == [Input("select")]


def test_a_button_that_cannot_be_read_ends_the_program():
    k, pins, clock = knob()
    woken = []
    k.on_change = lambda: woken.append(1)
    pins.pressed = OSError("gone")
    assert not k.look() and woken
    with pytest.raises(OSError, match="gone"):
        k.poll(clock())


# -- apps ------------------------------------------------------------------------
def test_broken_and_double_apps_are_left_out(tmp_path, caplog):
    write_app(tmp_path / "a", "", name="A", app_id="test.a")
    write_app(tmp_path / "b", "", name="B", app_id="test.a")
    write_app(tmp_path / "c", "")
    (tmp_path / "c" / "shuffy.toml").write_text("name = ")
    (tmp_path / "notes").mkdir()
    assert [a.name for a in own_apps(tmp_path)] == ["A"]
    assert "app b left out" in caplog.text and "app c left out" in caplog.text
    assert own_apps(tmp_path / "nothing") == []


# -- the whole program -------------------------------------------------------------
class Surface:
    def __init__(self):
        self.frames, self.kept = [], False

    def show_frame(self, frame):
        self.frames.append(frame)

    def keep_picture(self):
        self.kept = True


@pytest.fixture
def machine(monkeypatch):
    class Machine:
        pins, surface, offs, told, turn = Pins(), Surface(), [], [], None

        def run(self, user, *argv):
            """Run the program while `user` works the knob from another thread."""
            failed = []

            def work():
                try:
                    until(lambda: "READY=1" in self.told)
                    user()
                except BaseException as exc:
                    failed.append(exc)
                finally:
                    if not self.offs:
                        os.kill(os.getpid(), signal.SIGTERM)

            thread = threading.Thread(target=work)
            thread.start()
            try:
                start.main([str(a) for a in argv])
            finally:
                thread.join()
            if failed:
                raise failed[0]

        def new_picture(self, count):
            """Wait until there were this many. 1 is the splash, 2 the menu."""
            until(lambda: len(self.surface.frames) >= count)

        def hold_until_off(self):
            self.pins.pressed = True
            until(lambda: self.offs)

    m = Machine()
    m.card, m.mpd = Card(), FakeMPD([Song("a.mp3", "A", "Ann", 300), Song("b.mp3", "B", "Bob", 300)])

    def services(settings, apps):         # never the sound of the computer that runs the tests
        volume = VolumeService(run=m.card)
        return [volume, MusicService(volume, start=lambda: None, connect=functools.partial(MPDClient, port=m.mpd.port)),
                SystemService(settings, apps, FakeLinux())]

    monkeypatch.setattr(start, "real_services", services)

    def encoder(on_turn):
        m.turn = on_turn

    monkeypatch.setattr(hw, "Pins", lambda: m.pins)
    monkeypatch.setattr(hw, "OledSurface", lambda pins: m.surface)
    monkeypatch.setattr(hw, "Encoder", encoder)
    monkeypatch.setattr(hw, "systemd_poweroff", lambda: m.offs.append(True))
    monkeypatch.setattr(start.sdnotify, "notify", m.told.append)
    before = signal.getsignal(signal.SIGTERM)
    yield m
    m.mpd.stop()
    signal.signal(signal.SIGTERM, before)


def until(condition, seconds=10.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


SAVES = HELLO + """
frame(0x55)
for m in messages():
    if m["type"] == "close":
        open(os.environ["SHUFFY_DATA"] + "/saved", "w").write("yes")
        break
"""


def test_open_an_app_and_stop_the_service(machine, tmp_path):
    """The app draws, and may save when systemd stops the program. That does not switch shuffy off."""
    write_app(tmp_path / "apps" / "demo", SAVES)

    def user():
        machine.new_picture(2)
        machine.pins.pressed = True
        time.sleep(0.1)
        machine.pins.pressed = False
        until(lambda: machine.surface.frames[-1] == b"\x55" * 1024)

    machine.run(user, "--apps", tmp_path / "apps", "--data", tmp_path / "data")
    assert (tmp_path / "data" / "data" / "test.demo" / "saved").read_text() == "yes"
    assert not machine.offs and not machine.surface.kept


def test_switch_off_with_the_power_tile(machine, tmp_path):
    write_app(tmp_path / "apps" / "demo", SAVES)

    def user():
        machine.new_picture(2)
        machine.turn(1)
        machine.new_picture(3)
        machine.hold_until_off()

    machine.run(user, "--apps", tmp_path / "apps", "--data", tmp_path / "data")
    assert machine.offs == [True] and machine.surface.kept


def test_without_screen_dial_and_apps_it_still_switches_off(machine, monkeypatch, tmp_path):
    def missing(*args, **options):
        raise OSError("not there")

    monkeypatch.setattr(hw, "OledSurface", missing)
    monkeypatch.setattr(hw, "Encoder", missing)

    def user():
        time.sleep(start.WATCHDOG_S + 1)    # nothing shows when the splash has gone
        machine.hold_until_off()            # Power is the only tile

    machine.run(user, "--apps", tmp_path / "none", "--data", tmp_path / "data")
    assert machine.offs == [True]
    assert 1 <= machine.told.count("WATCHDOG=1") <= 3       # about 9 s


def test_music_opens_after_the_splash(machine, tmp_path):
    write_app(tmp_path / "apps" / "music", SAVES, name="Music", app_id="shuffy.music")
    machine.run(lambda: until(lambda: machine.surface.frames[-1] == b"\x55" * 1024),
                "--apps", tmp_path / "apps", "--data", tmp_path / "data")


def test_from_the_knob_to_the_music_and_to_silence(machine, tmp_path):
    def user():
        until(lambda: on_screen(machine.surface.frames[-1], "Shuffle all", True))
        machine.pins.pressed = True
        time.sleep(0.1)
        machine.pins.pressed = False
        until(lambda: machine.mpd.state == "play")
        assert machine.card.controls == {CONTROLS["wired"]: level(30, "wired")}
        until(lambda: on_screen(machine.surface.frames[-1], "30%"))
        machine.turn(2)
        until(lambda: machine.card.controls == {CONTROLS["wired"]: level(34, "wired")})
        machine.pins.pressed = True         # in an app, a hold of 3 s leads to the menu
        time.sleep(HOME_S + 0.3)
        machine.pins.pressed = False
        time.sleep(0.1)
        machine.turn(20)                    # Power is the last tile
        until(lambda: on_screen(machine.surface.frames[-1], "Power"))
        assert machine.mpd.state == "play"      # it goes on in the menu
        machine.hold_until_off()

    machine.run(user, "--data", tmp_path / "data")
    assert machine.offs == [True] and machine.mpd.state == "pause"


def test_the_music_program_dies_while_music_is_open(machine, tmp_path):
    def user():
        until(lambda: on_screen(machine.surface.frames[-1], "Shuffle all", True))
        machine.mpd.stop()
        until(lambda: on_screen(machine.surface.frames[-1], "Music is not"))
        machine.mpd = FakeMPD([Song("a.mp3", "A", "Ann", 300)], port=machine.mpd.port)
        until(lambda: on_screen(machine.surface.frames[-1], "Shuffle all", True))

    machine.run(user, "--data", tmp_path / "data")


def test_settings_open_although_every_part_of_linux_is_missing(machine, monkeypatch, tmp_path):
    monkeypatch.setattr(start, "real_services", lambda settings, apps: real_services(settings, apps, FakeLinux()))
    shutil.copytree(start.APPS / "settings", tmp_path / "apps" / "settings")

    def user():
        until(lambda: on_screen(machine.surface.frames[-1], "Settings"))
        machine.pins.pressed = True
        time.sleep(0.1)
        machine.pins.pressed = False
        until(lambda: on_screen(machine.surface.frames[-1], "unavailable"))
        machine.pins.pressed = True
        time.sleep(HOME_S + 0.3)
        machine.pins.pressed = False
        time.sleep(0.1)
        machine.turn(20)
        until(lambda: on_screen(machine.surface.frames[-1], "Power"))
        machine.hold_until_off()

    machine.run(user, "--apps", tmp_path / "apps", "--data", tmp_path / "data")
    assert machine.offs == [True]


def test_installed_apps_and_commands(machine, tmp_path):
    """Installed on the running shuffy, opened, and its data is not inside the installed version."""
    root = Path(tempfile.mkdtemp(prefix="shf", dir="/tmp"))       # short, because of the socket
    store = Store(root)

    def user():
        machine.new_picture(2)
        with store.changing():
            place = store.new_place()
            write_app(place / "app", SAVES, app_id="test.new")
            store.switch(place, "file")
        assert ask(root / "command.sock", "apps_changed")["ok"]
        assert ask(root / "command.sock", "run", "test.new")["ok"]
        until(lambda: bytes([0x55]) * 1024 in machine.surface.frames)

    try:
        machine.run(user, "--apps", tmp_path / "own", "--data", root)
        assert (root / "data" / "test.new" / "saved").read_text() == "yes"
        assert not list((root / "store").rglob("saved")) and not (root / "command.sock").exists()
    finally:
        shutil.rmtree(root)
