"""Music. The first part runs with the simulator's pretend music and with the real service on a pretend MPD."""

import functools
import random
import re
import threading
import time
from pathlib import Path

import pytest
from fakes import Card, FakeMPD
from helpers import Clock

from shuffy import config
from shuffy.core.protocol import encode_json
from shuffy.core.services import ServiceError
from shuffy.mpd import MPDClient
from shuffy.services.library import Song
from shuffy.services.music import MusicService
from shuffy.services.volume import CONTROLS, DEVICES, VolumeService, level
from shuffy.sim.pretend import PretendMusic

SONGS = [Song(f"{i}.mp3", f"Song {i}", "Ann" if i < 4 else "Bob", 30) for i in range(8)]


class World:
    def __init__(self, kind, songs=SONGS, playlists=None, start=lambda: None):
        self.clock, self.changes = Clock(), 0
        if kind == "pretend":
            self.music = PretendMusic(songs, playlists or {}, self.clock, random.Random(1))
        else:
            self.card = Card()
            self.volume = VolumeService(run=self.card)
            self.mpd = FakeMPD(songs, playlists, self.clock)
            self.music = MusicService(self.volume, start=start, connect=functools.partial(MPDClient, port=self.mpd.port),
                                      clock=self.clock, wait=lambda s: None, rng=random.Random(1), again_s=0.05)
        self.music.changed = self._changed

    def _changed(self):
        self.changes += 1

    def do(self, call, /, **args):
        return self.music.calls[call.removeprefix("music.")].run(args)

    def state(self, name="music"):
        return self.music.state()

    def until(self, condition):
        end = time.monotonic() + 3
        while not condition():
            assert time.monotonic() < end, "it did not happen"
            time.sleep(0.005)

    def close(self):
        self.music.close()
        if hasattr(self, "mpd"):
            self.mpd.stop()


def maker(kind):
    worlds = []

    def make(songs=SONGS, playlists=None, **options):
        worlds.append(World(kind, songs, playlists, **options))
        return worlds[-1]
    return worlds, make


@pytest.fixture(params=["pretend", "mpd"])
def small(request):
    worlds, make = maker(request.param)
    yield make
    for w in worlds:
        w.close()


@pytest.fixture
def real():
    worlds, make = maker("mpd")
    yield make
    for w in worlds:
        w.close()


def title(w):
    return w.state("music")["title"]


def test_nothing_is_loaded_at_first(small):
    world = small()
    assert world.state("music")["loaded"] is False and world.state("music")["playing"] is False
    world.do("music.toggle"), world.do("music.next"), world.do("music.previous")
    assert world.state("music")["loaded"] is False


def test_play_from_a_list_until_its_end(small):
    w = small()
    w.do("music.play", what="artist", id="Ann", at=2, shuffle=False)
    assert title(w) == "Song 2" and w.state("music")["playing"]
    w.do("music.next")
    assert title(w) == "Song 3"
    w.do("music.next")
    s = w.state("music")
    assert s["ended"] and not s["playing"] and s["loaded"]
    w.do("music.toggle")
    assert title(w) == "Song 0" and w.state("music")["playing"]


def test_the_song_counts_more_than_its_place(small):
    """The library may have changed since the list was shown."""
    w = small()
    w.do("music.play", what="songs", at=2, song="5.mp3")
    assert title(w) == "Song 5"
    with pytest.raises(ServiceError, match="That song is gone"):
        w.do("music.play", what="songs", at=2, song="gone.mp3")


def test_shuffle_plays_each_song_once(small):
    w = small()
    w.do("music.play", what="songs", shuffle=True)
    seen = [title(w)]
    while not w.state("music")["ended"]:
        w.do("music.next")
        seen.append(title(w))
    assert sorted(seen[:-1]) == [f"Song {i}" for i in range(8)] and seen[:-1] != sorted(seen[:-1])


def test_time_pause_and_previous(small):
    w = small()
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


def test_a_song_that_ends_is_followed_by_the_next(small):
    w = small()
    w.do("music.play", what="songs", at=0)
    w.clock.now += 31
    w.until(lambda: title(w) == "Song 1" and w.state("music")["elapsed"] == 1)
    w.clock.now += 1000
    w.until(lambda: w.state("music")["ended"])


def test_the_end_of_a_song_is_told(small):
    w = small([Song("a", "A", "", 0.1), Song("b", "B", "", 30)])
    w.clock.run()
    told = []
    w.music.changed = lambda: told.append(w.music.state()["title"])
    w.do("music.play", what="songs")
    w.until(lambda: told[-1:] == ["B"])
    assert told == sorted(told)


def test_pages_and_letters(small):
    songs = [Song(f"{i}.mp3", f"{'ÉéazZ1日 '[i % 8]}{'x' * 200} {i}", f"Artist {i % 700}", 9) for i in range(5000)]
    w = small(songs)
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


def test_lists(small):
    songs = SONGS + [Song("x/odd name.mp3", "", "", None)]
    w = small(songs, {"Mix": ["6.mp3", "gone.mp3", "1.mp3"], "Empty": []})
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


def test_no_songs(small):
    w = small([])
    with pytest.raises(ServiceError, match="No music yet"):
        w.do("music.play", what="songs", shuffle=True)
    assert w.do("music.list", what="songs", first=0) == {"total": 0, "items": []}


# -- only the real one ------------------------------------------------------------------------------

def test_volume_is_ready_before_the_first_play(real):
    w = real()
    w.do("play", what="songs")
    assert w.card.controls == {CONTROLS["wired"]: level(30, "wired")}
    w.do("toggle")
    w.card.broken = "amixer"
    w.volume._ready.clear()
    for call, args in (("toggle", {}), ("next", {}), ("play", {"what": "songs"})):
        with pytest.raises(ServiceError, match="No sound"):
            w.do(call, **args)
        assert w.mpd.state != "play"


def test_music_does_not_change_the_order_or_the_volume_of_mpd(real):
    w = real()
    w.do("play", what="songs", shuffle=True), w.do("next"), w.do("previous"), w.do("toggle")
    assert not any(c.startswith(("setvol", "random")) for c in w.mpd.log)


def test_mpd_dies_while_playing(real):
    w = real()
    w.do("play", what="songs", at=2)
    port, songs = w.mpd.port, list(w.mpd.songs.values())
    w.mpd.stop()

    def failed():
        try:
            w.state()
        except ServiceError as exc:
            return "Music" in str(exc)
    w.until(failed)
    with pytest.raises(ServiceError, match="Music"):
        w.do("play", what="songs")
    back = threading.Event()        # the news comes a moment after the state is there: wait for the news

    def changed():
        if not failed():
            back.set()
    w.music.changed = changed
    w.mpd = FakeMPD(songs, {}, w.clock, port)
    assert back.wait(3), "nobody was told that the music is back"
    assert w.state()["loaded"] is False         # it came back with an empty queue
    w.do("play", what="songs", at=3)
    assert title(w) == "Song 3" and w.state()["playing"]


def test_mpd_starts_with_the_first_use_and_not_before(real):
    started = []
    w = real(start=lambda: started.append(1))
    time.sleep(0.05)
    assert not started
    w.state(), w.do("list", what="songs")
    assert started == [1]


def test_mpd_is_not_installed(real):
    def start():
        raise OSError("no systemctl")
    w = real(start=start)
    with pytest.raises(ServiceError, match="Music") as caught:
        w.state()
    assert all(len(line) <= 21 for line in str(caught.value).split("\n"))


def test_a_song_that_mpd_plays_already(real):
    """shuffy was started again, MPD was not."""
    w = real()
    w.mpd.queue, w.mpd.state, w.mpd.at = ["3.mp3", "4.mp3"], "pause", 1
    assert title(w) == "Song 4" and w.state()["loaded"] and not w.state()["playing"]
    w.do("previous")
    assert title(w) == "Song 3" and w.state()["playing"]


def test_music_from_before_a_crash_pauses_at_once(real):
    """shuffy crashed in the middle of a song and was started again. MPD plays on, loud or in the wrong place,
    and until somebody opens Music the knob would do nothing."""
    started = []
    w = real(start=lambda: started.append(1))
    w.mpd.queue, w.mpd.outputs = ["3.mp3", "4.mp3"], {"wired": False, "bluetooth": True}
    w.mpd._go(0)
    w.music.begin()
    w.until(lambda: w.mpd.state == "pause")
    assert not started and w.mpd.outputs == {"wired": False, "bluetooth": True}
    assert title(w) == "Song 3" and not w.state()["playing"]
    w.do("toggle")
    assert w.state()["playing"] and w.card.controls == {CONTROLS["wired"]: level(30, "wired")} and w.mpd.outputs["wired"]


def test_music_from_before_a_crash_never_moves_to_the_jack(real):
    """Also if Music asks before the service has begun."""
    w = real()
    w.mpd.queue, w.mpd.outputs = ["3.mp3"], {"wired": False, "bluetooth": True}
    w.mpd._go(0)
    assert not w.state()["playing"] and w.mpd.state == "pause"


def test_begin_does_not_stop_what_was_started_meanwhile(real):
    w = real()
    w.do("play", what="songs")
    w.music.begin()
    time.sleep(0.05)
    assert w.state()["playing"]


def lose_the_connection(w):
    """And MPD plays on."""
    old = w.music._news
    old.close()
    w.until(lambda: w.music._news not in (None, old) and w.music._seen)


def test_the_connection_breaks_and_the_music_goes_on(real):
    w = real()
    w.do("play", what="songs")
    w.card.controls[CONTROLS["wired"]] = level(90, "wired")
    w.volume._ready.clear()
    lose_the_connection(w)
    assert w.state()["playing"] and w.card.controls == {CONTROLS["wired"]: level(30, "wired")}


def test_the_connection_breaks_and_the_volume_cannot_be_set(real):
    w = real()
    w.do("play", what="songs")
    w.volume._ready.clear()
    w.card.broken = "amixer"
    lose_the_connection(w)
    assert not w.state()["playing"] and w.mpd.state == "pause"


def test_the_connection_breaks_while_the_headphones_go_away(real):
    w = real()
    w.do("play", what="songs")
    w.mpd.outputs = {"wired": False, "bluetooth": True}
    lose_the_connection(w)
    assert not w.state()["playing"] and w.mpd.state == "pause"


def test_the_connection_is_closed_between_two_looks(real):
    """By a call that had trouble. The thread that listens must live on."""
    w = real()
    closed = []

    def changed():
        if not closed:
            closed.append(1)
            w.music._leave()
    w.music.changed = changed

    def works():
        try:
            return w.do("list", what="songs")["total"] == 8
        except ServiceError:
            return False
    w.until(lambda: works() and closed)
    assert w.music._thread.is_alive()
    w.until(works)


def test_song_removed_while_the_list_is_open(real):
    w = real()
    w.state()
    del w.mpd.songs["2.mp3"]            # and MPD has not told yet
    with pytest.raises(ServiceError, match="That song is gone"):
        w.do("play", what="songs", at=2)
    assert w.mpd.state == "stop"
    w.do("play", what="songs", at=4)    # the right one, although one before it is missing
    assert title(w) == "Song 4" and len(w.mpd.queue) == 7


def test_shuffle_goes_on_without_songs_that_are_gone(real):
    w = real()
    w.state()
    w.mpd.songs = {f: s for f, s in w.mpd.songs.items() if f in ("6.mp3", "7.mp3")}
    w.do("play", what="songs", shuffle=True, at=7)
    assert w.state()["playing"] and sorted(w.mpd.queue) == ["6.mp3", "7.mp3"]
    w.mpd.songs.clear()
    with pytest.raises(ServiceError, match="That song is gone"):
        w.do("play", what="songs", shuffle=True)


def test_settings_of_mpd():
    """What this service counts on. Loud sound could come from a second volume or from starting by itself."""
    root = Path(__file__).parents[2] / "etc"
    text = re.sub("#.*", "", (root / "mpd-os.conf").read_text())
    outputs = [dict(re.findall(r'(\w+)\s+"([^"]*)"', o)) for o in re.findall(r"audio_output \{(.*?)\}", text, re.S)]
    assert [(o["name"], o["device"], o["mixer_type"], o.get("enabled", "yes")) for o in outputs] == [
        ("wired", DEVICES["wired"], "none", "yes"), ("bluetooth", DEVICES["bluetooth"], "none", "no")]
    top = dict(re.findall(r'^(\w+)\s+"([^"]*)"', text, re.M))
    assert top["restore_paused"] == "yes" and top["bind_to_address"] == "127.0.0.1" and top["port"] == str(config.MPD_PORT)
    assert top["music_directory"] == str(config.MUSIC_DIR) and top["playlist_directory"] == f"{config.MUSIC_DIR}/playlists"
    alsa = (root / "asound-os.conf").read_text()
    assert all(f"pcm.{d} {{" in alsa for d in DEVICES.values())


def test_new_songs_are_found(real):
    w = real()
    assert w.do("list", what="songs")["total"] == 8 and "update" in w.mpd.log
    w.mpd.songs["new.mp3"] = Song("new.mp3", "New", "Ann", 9)
    w.mpd.tell("database")
    w.until(lambda: w.do("list", what="songs")["total"] == 9)
    w.mpd.playlists["Late"] = ["new.mp3"]       # MPD tells nothing about these
    assert [i["text"] for i in w.do("list", what="playlists")["items"]] == ["Late"]
    assert w.do("list", what="playlist", id="Late")["total"] == 1


def test_without_a_folder_for_playlists(real):
    """The one of a new shuffy. MPD answers with an error then."""
    w = real()
    w.mpd.playlists = None
    assert w.do("list", what="songs")["total"] == 8 and w.do("list", what="playlists")["total"] == 0
    w.do("play", what="songs")
    assert w.state()["playing"]


def test_first_search_for_music_is_still_going_on(real):
    w = real([])
    w.mpd.updating = True
    with pytest.raises(ServiceError, match="Still looking"):
        w.do("play", what="songs")


def test_10000_songs_in_time(real):
    songs = [Song(f"{i % 100}/{i}.mp3", f"Title {i * 7919 % 10000}", f"Artist {i % 900}", 200) for i in range(10000)]
    w = real(songs)
    w.state()
    begin = time.monotonic()
    w.do("list", what="songs", first=5000), w.do("list", what="artists", first=800), w.do("letters", what="songs")
    assert time.monotonic() - begin < 0.15
    w.do("play", what="songs", shuffle=True)
    assert len(w.mpd.queue) == 10000


def test_odd_names(real):
    names = ['quo"te.mp3', "back\\slash.mp3", "sp ace's.mp3", "さくら.mp3", "file: x.mp3", "a: b.mp3"]
    w = real([Song(n, "", "", None) for n in names], {'my "best" list': names})
    page = w.do("list", what="playlist", id='my "best" list')
    assert [i["id"] for i in page["items"]] == names
    w.do("play", what="playlist", id='my "best" list')
    assert w.mpd.queue == names and w.state()["title"] == 'quo"te' and w.state()["duration"] is None


@pytest.mark.parametrize("output, text", [("wired", "No sound"), ("bluetooth", "Another app is using the headphones")])
def test_the_output_cannot_be_opened(real, output, text):
    w = real()
    w.music.switch(output, "01")
    w.mpd.no_output = True
    with pytest.raises(ServiceError, match=text):
        w.do("play", what="songs")
    assert not w.state()["playing"]
    w.mpd.no_output = False
    w.do("toggle")
    assert w.state()["playing"] and not w.mpd.error


def test_switching_the_output(real):
    w = real()
    w.do("play", what="songs")
    w.mpd.log.clear()
    w.music.switch("bluetooth", "01")
    assert w.mpd.outputs == {"wired": False, "bluetooth": True} and w.volume.state()["output"] == "bluetooth"
    assert w.state()["playing"]         # it goes on there
    order = [c for c in w.mpd.log if c.startswith(("pause", "enable", "disable"))]
    assert order == ["pause 1", "enableoutput 1", "disableoutput 0", "pause 0"]
    w.music.switch("wired", go_on=False)
    assert w.mpd.outputs == {"wired": True, "bluetooth": False} and not w.state()["playing"]


def test_volume_fails_while_switching(real):
    w = real()
    w.do("play", what="songs")
    w.card.broken = "shuffy_bluetooth"
    with pytest.raises(ServiceError, match="No sound"):
        w.music.switch("bluetooth", "01")
    assert w.mpd.outputs == {"wired": True, "bluetooth": False} and w.volume.state()["output"] == "wired"


def test_mpd_remembers_an_output_that_is_not_there_any_more(real):
    w = real()
    w.mpd.outputs.update(wired=False, bluetooth=True)
    w.state()
    assert w.mpd.outputs == {"wired": True, "bluetooth": False}


def test_music_stops_when_shuffy_goes_off(real):
    w = real()
    w.do("play", what="songs")
    w.music._lock.acquire()             # another thread is in the middle of something long
    try:
        done = threading.Thread(target=w.music.close)
        done.start()
        done.join(1.5)
        assert not done.is_alive() and w.mpd.state == "pause"
    finally:
        w.music._lock.release()


def test_closing_without_any_music(real):
    begin = time.monotonic()
    real().music.close()
    assert time.monotonic() - begin < 0.2
