"""The simulator's pretend music, radios and device, and what the core remembers."""

import json
import random

import pytest
from helpers import Clock, write_app

from shuffy.core.services import ServiceError
from shuffy.core.settings import Settings, host_name
from shuffy.manifest import load_manifest
from shuffy.sim.pretend import pretend_services


class World:
    def __init__(self, tmp_path, apps=(), **options):
        self.clock, self.waited = Clock(), []
        self.settings = Settings(tmp_path / "device")
        self.services = {s.name: s for s in pretend_services(
            self.settings, lambda: list(apps), clock=self.clock, wait=self.waited.append, rng=random.Random(1), **options)}
        self.changes = []
        for name, s in self.services.items():
            s.changed = lambda name=name: self.changes.append(name)

    def do(self, call, /, **args):
        name, _, call = call.partition(".")
        return self.services[name].calls[call].run(args)

    def state(self, name):
        return self.services[name].state()


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    for s in w.services.values():
        s.close()


# -- music -----------------------------------------------------------------------------------

def test_the_pretend_songs_cover_the_awkward_cases(world):
    songs = world.services["music"].library.songs
    assert len(songs) == 120 and len({s.file for s in songs}) == 120
    assert len({s.artist for s in songs if s.artist}) == 12
    assert any(len(s.title) >= 50 for s in songs) and any(not s.artist for s in songs) and any(not s.title for s in songs)
    assert any(s.duration is None for s in songs) and any(ord(s.title[0]) > 0x3000 for s in songs if s.title)
    assert world.do("music.list", what="playlists", first=0)["total"] == 3


# -- volume ----------------------------------------------------------------------------------

def test_volume_limits_and_outputs(world):
    assert world.state("volume") == {"percent": 30, "output": "wired"}
    world.do("volume.change", steps=1)
    assert world.state("volume")["percent"] == 32
    world.do("volume.change", steps=100)
    assert world.state("volume")["percent"] == 100
    buds = next(d for d in world.do("bluetooth.search") if d["name"] == "Pocket Buds")
    world.changes.clear()
    world.do("bluetooth.connect", id=buds["id"])
    assert world.state("volume") == {"percent": 20, "output": "bluetooth"} and {"volume", "bluetooth"} <= set(world.changes)
    world.do("volume.change", steps=-200)
    assert world.state("volume")["percent"] == 0
    world.do("bluetooth.disconnect")
    assert world.state("volume") == {"percent": 100, "output": "wired"}
    for bad in ("x", True, 1.5, None):
        with pytest.raises(ServiceError):
            world.do("volume.change", steps=bad)


# -- radios ----------------------------------------------------------------------------------

def network(w, name):
    return next(n for n in w.do("wifi.scan") if n["name"] == name)


def test_wifi(world):
    found = world.do("wifi.scan")
    assert [n["name"] for n in found] == ["Home", "Cafe", "School", "Far Away"] and world.waited == [2.0]
    assert [n["strength"] for n in found] == sorted((n["strength"] for n in found), reverse=True)
    assert not network(world, "School")["supported"] and not network(world, "Cafe")["secure"]
    home = network(world, "Home")["id"]
    for password, error in (("wrong pass", "Wrong password"), (None, "It needs a password")):
        with pytest.raises(ServiceError, match=error):
            world.do("wifi.join", id=home, password=password)
    assert world.state("wifi") == {"on": True, "name": None, "address": None, "country": "DE"}
    world.do("wifi.join", id=home, password="shuffy123")
    assert world.state("wifi")["name"] == "Home" and world.state("wifi")["address"] and network(world, "Home")["connected"]
    world.do("wifi.join", id=network(world, "Cafe")["id"])
    assert world.state("wifi")["name"] == "Cafe"
    world.do("wifi.join", id=home)                      # known by now
    world.do("wifi.forget", id=home)
    assert world.state("wifi")["name"] is None and not network(world, "Home")["known"]
    with pytest.raises(ServiceError, match="No answer"):
        world.do("wifi.join", id=network(world, "Far Away")["id"], password="shuffy123")
    with pytest.raises(ServiceError):
        world.do("wifi.join", id=network(world, "School")["id"], password="shuffy123")


def test_wifi_off_and_on(world):
    world.do("wifi.join", id=network(world, "Cafe")["id"])
    world.do("wifi.power", on=False)
    assert world.state("wifi") == {"on": False, "name": None, "address": None, "country": "DE"}
    with pytest.raises(ServiceError, match="Wi-Fi is off"):
        world.do("wifi.scan")
    world.do("wifi.power", on=True)
    assert world.state("wifi")["name"] == "Cafe"        # known networks are joined by themselves


def test_bluetooth(world):
    found = {d["name"]: d for d in world.do("bluetooth.search")}
    assert set(found) == {"Pocket Buds", "Big Cans", "Lost Buds"} and world.do("bluetooth.known") == []
    with pytest.raises(ServiceError, match="No answer"):
        world.do("bluetooth.connect", id=found["Lost Buds"]["id"])
    world.do("bluetooth.connect", id=found["Pocket Buds"]["id"])
    world.do("bluetooth.connect", id=found["Big Cans"]["id"])
    assert world.state("bluetooth") == {"name": "Big Cans"}
    assert [(d["name"], d["connected"]) for d in world.do("bluetooth.known")] == [("Big Cans", True), ("Pocket Buds", False)]
    world.do("bluetooth.forget", id=found["Big Cans"]["id"])
    assert world.state("bluetooth") == {"name": None} and world.state("volume")["output"] == "wired"
    assert [d["name"] for d in world.do("bluetooth.known")] == ["Pocket Buds"]


def test_only_our_own_apps_may_change_the_device(world):
    own = {f"{s.name}.{n}" for s in world.services.values() for n, c in s.calls.items() if c.own}
    everything = {f"{n}.{c}" for n in ("bluetooth", "system") for c in world.services[n].calls}
    assert own == everything | {"wifi.forget", "wifi.power", "wifi.countries", "wifi.set_country"}


# -- the device ------------------------------------------------------------------------------

@pytest.mark.parametrize("name, host", [("CJ's Shuffy", "cjs-shuffy"), ("Café 2", "cafe-2"), ("!!!", "shuffy"), (" -a- ", "a"),
                                        ("a  b__c", "a-b-c"), ("CJ’s", "cjs")])
def test_host_name(name, host):
    assert host_name(name) == host


def test_settings_survive_a_restart_and_a_broken_file(tmp_path):
    s = Settings(tmp_path)
    assert (s.start_app, s.device_name) == ("shuffy.music", "shuffy")
    s.start_app, s.device_name = None, "Pocket"
    s = Settings(tmp_path)
    assert (s.start_app, s.device_name) == (None, "Pocket")
    for file in tmp_path.glob("*.json"):
        for broken in ("{", "[]", json.dumps({"start_app": 5, "device_name": []})):
            file.write_text(broken)
            s = Settings(tmp_path)
            assert (s.start_app, s.device_name) == ("shuffy.music", "shuffy")


def test_system(tmp_path):
    apps = [write_app(tmp_path / n, "", name=n, app_id=i) for n, i in
            (("Settings", "shuffy.settings"), ("Pong", "test.pong"), ("Music", "shuffy.music"))]
    w = World(tmp_path, apps)
    assert w.do("system.apps") == [{"id": "shuffy.music", "name": "Music"}, {"id": "test.pong", "name": "Pong"}]
    assert w.state("system") == {"name": "shuffy", "host": "shuffy", "start_app": "shuffy.music", "start_name": "Music"}
    w.do("system.start_app", id="test.pong"), w.do("system.rename", name="  CJ's Shuffy ")
    assert w.state("system") == {"name": "CJ's Shuffy", "host": "cjs-shuffy", "start_app": "test.pong", "start_name": "Pong"}
    assert (w.settings.start_app, w.settings.device_name) == ("test.pong", "CJ's Shuffy")
    w.do("system.start_app", id=None)
    assert w.state("system")["start_name"] == "Menu" and w.settings.start_app is None
    for bad in ("", "   ", "x" * 21, "a\nb", 5):
        with pytest.raises(ServiceError):
            w.do("system.rename", name=bad)
    with pytest.raises(ServiceError):
        w.do("system.start_app", id="test.gone")
    assert set(w.do("system.about")) == {"version", "system", "storage"} and isinstance(w.do("system.check_update"), str)
