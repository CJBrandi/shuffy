"""The simulator's pretend music, radios and device, and what the core remembers."""

import json
import random

import pytest
from helpers import Clock, write_app

from shuffy.core.protocol import encode_json
from shuffy.core.services import ServiceError
from shuffy.core.settings import Settings, host_name
from shuffy.manifest import load_manifest
from shuffy.sim.pretend import Song, pretend_services


class World:
    def __init__(self, tmp_path, apps=(), **options):
        self.clock, self.waited = Clock(), []
        self.settings = Settings(tmp_path / "device")
        self.services = {s.name: s for s in pretend_services(
            self.settings, list(apps), clock=self.clock, wait=self.waited.append, rng=random.Random(1), **options)}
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


SONGS = [Song(f"{i}.mp3", f"Song {i}", "Ann" if i < 4 else "Bob", 30) for i in range(8)]


def small(tmp_path, songs=SONGS, playlists=None):
    return World(tmp_path, songs=songs, playlists=playlists or {})


def title(w):
    return w.state("music")["title"]


# -- music -----------------------------------------------------------------------------------

def test_nothing_is_loaded_at_first(world):
    assert world.state("music")["loaded"] is False and world.state("music")["playing"] is False
    world.do("music.toggle"), world.do("music.next"), world.do("music.previous")
    assert world.state("music")["loaded"] is False


def test_play_from_a_list_until_its_end(tmp_path):
    w = small(tmp_path)
    w.do("music.play", what="artist", id="Ann", at=2, shuffle=False)
    assert title(w) == "Song 2" and w.state("music")["playing"]
    w.do("music.next")
    assert title(w) == "Song 3"
    w.do("music.next")
    s = w.state("music")
    assert s["ended"] and not s["playing"] and s["loaded"]
    w.do("music.toggle")
    assert title(w) == "Song 0" and w.state("music")["playing"]


def test_the_song_counts_more_than_its_place(tmp_path):
    """The library may have changed since the list was shown."""
    w = small(tmp_path)
    w.do("music.play", what="songs", at=2, song="5.mp3")
    assert title(w) == "Song 5"
    with pytest.raises(ServiceError, match="That song is gone"):
        w.do("music.play", what="songs", at=2, song="gone.mp3")


def test_shuffle_plays_each_song_once(tmp_path):
    w = small(tmp_path)
    w.do("music.play", what="songs", shuffle=True)
    seen = [title(w)]
    while not w.state("music")["ended"]:
        w.do("music.next")
        seen.append(title(w))
    assert sorted(seen[:-1]) == [f"Song {i}" for i in range(8)] and seen[:-1] != sorted(seen[:-1])


def test_time_pause_and_previous(tmp_path):
    w = small(tmp_path)
    w.do("music.play", what="songs", at=0)
    w.clock.now += 10
    assert w.state("music")["elapsed"] == 10
    w.do("music.toggle")
    w.clock.now += 50
    assert w.state("music")["elapsed"] == 10 and not w.state("music")["playing"]
    w.do("music.next"), w.do("music.previous")
    assert title(w) == "Song 0"
    w.clock.now += 5
    w.do("music.previous")
    assert title(w) == "Song 0" and w.state("music")["elapsed"] == 0


def test_a_song_that_ends_is_followed_by_the_next(tmp_path):
    w = small(tmp_path)
    w.do("music.play", what="songs", at=0)
    w.changes.clear()
    w.clock.now += 31
    assert title(w) == "Song 1" and w.state("music")["elapsed"] == 1
    w.clock.now += 1000
    assert w.state("music")["ended"]


def test_the_end_of_a_song_is_told(tmp_path):
    import time
    told = []
    songs = [Song("a", "A", "", 0.2), Song("b", "B", "", 30)]
    music = {s.name: s for s in pretend_services(Settings(tmp_path / "d"), [], songs=songs, playlists={})}["music"]
    music.changed = lambda: told.append(music.state()["title"])
    music.calls["play"].run({"what": "songs"})
    end = time.monotonic() + 3
    while told[-1:] != ["B"] and time.monotonic() < end:
        time.sleep(0.02)
    music.close()
    assert told == ["A", "B"]


def test_pages_and_letters(tmp_path):
    songs = [Song(f"{i}.mp3", f"{'ÉéazZ1日 '[i % 8]}{'x' * 200} {i}", f"Artist {i % 700}", 9) for i in range(5000)]
    w = small(tmp_path, songs)
    seen, first = [], 0
    while first < 5000:
        page = w.do("music.list", what="songs", first=first)
        encode_json({"type": "reply", "id": 1, "ok": True, "result": page})
        assert page["total"] == 5000 and 0 < len(page["items"]) <= 50
        seen += [i["id"] for i in page["items"]]
        first += len(page["items"])
    assert len(set(seen)) == 5000
    letters = w.do("music.letters", what="songs")
    assert [x["letter"] for x in letters] == ["A", "E", "Z", "#"] and sum(x["count"] for x in letters) == 5000
    for x in letters:
        text = w.do("music.list", what="songs", first=x["first"])["items"][0]["text"]
        assert text[0] in {"A": "aA", "E": "éÉ", "Z": "zZ", "#": "1日 "}[x["letter"]]
    assert w.do("music.list", what="songs", first=9999)["items"] == []


def test_lists(tmp_path):
    songs = SONGS + [Song("x/odd name.mp3", "", "", None)]
    w = small(tmp_path, songs, {"Mix": ["6.mp3", "gone.mp3", "1.mp3"], "Empty": []})
    texts = lambda **a: [i["text"] for i in w.do("music.list", first=0, **a)["items"]]
    assert texts(what="playlists") == ["Empty", "Mix"] and texts(what="artists") == ["Ann", "Bob", "Unknown artist"]
    assert texts(what="playlist", id="Mix") == ["Song 6", "Song 1"]
    assert texts(what="artist", id="") == ["odd name"]
    with pytest.raises(ServiceError, match="This playlist is empty"):
        w.do("music.play", what="playlist", id="Empty")
    for bad in ({"what": "playlist", "id": "No"}, {"what": "nonsense"}, {"what": 5}, {"what": "songs", "first": "x"},
                {"what": "songs", "first": -1}, {}):
        with pytest.raises(ServiceError):
            w.do("music.list", **bad)
    with pytest.raises(ServiceError):
        w.do("music.play", what="songs", at=99)


def test_no_songs(tmp_path):
    w = small(tmp_path, [])
    with pytest.raises(ServiceError, match="No music yet"):
        w.do("music.play", what="songs", shuffle=True)
    assert w.do("music.list", what="songs", first=0) == {"total": 0, "items": []}


def test_the_pretend_songs_cover_the_awkward_cases(world):
    songs = world.services["music"].songs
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
    assert world.state("wifi") == {"on": True, "name": None, "address": None}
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
    assert world.state("wifi") == {"on": False, "name": None, "address": None}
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
    assert own == everything | {"wifi.forget", "wifi.power"}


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
