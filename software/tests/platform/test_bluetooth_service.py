"""Bluetooth headphones. The first part runs with the simulator's pretend ones and with the real services on pretend programs."""

import functools
import time

import pytest
from fakes import SOUND, Buds, Card, FakeBluez, FakeLinux, FakeMPD

from shuffy.bus import BusError
from shuffy.core.services import ServiceError
from shuffy.mpd import MPDClient
from shuffy.services import bluetooth, follow
from shuffy.services.bluetooth import BluetoothService
from shuffy.services.library import Song
from shuffy.services.music import MusicService
from shuffy.services.volume import CONTROLS, VolumeService, level
from shuffy.sim.pretend import PretendBluetooth, PretendVolume

POCKET, BIG, LOST = "00:00:00:00:00:11", "00:00:00:00:00:12", "00:00:00:00:00:13"
AROUND = {POCKET: Buds("Pocket Buds"), BIG: Buds("Big Cans"), LOST: Buds("Lost Buds", answers=False)}


class World:
    def __init__(self, kind, around=AROUND, paired=(), mpd=True):
        self.changes, self.kind = 0, kind
        if kind == "pretend":
            self.volume = PretendVolume()
            self.bluetooth = PretendBluetooth(lambda s: None, self.volume)
        else:
            self.card, self.linux, self.bluez = Card(), FakeLinux(), FakeBluez(around, paired)
            self.linux.add("org.bluez", self.bluez), self.linux.add("org.bluealsa", self.bluez.alsa)
            self.mpd, self.starts = FakeMPD([Song(f"{i}.mp3", f"S{i}", "", 300) for i in range(3)]), 0
            self.volume = VolumeService(run=self.card)
            self.music = MusicService(self.volume, start=self._start, connect=functools.partial(MPDClient, port=self.mpd.port),
                                      wait=lambda s: None, again_s=0.05)
            self.bluetooth = BluetoothService(self.linux, self.volume, self.music, search_s=0.05, connect_s=0.5)
        self.bluetooth.changed = self._changed

    def _start(self):
        self.starts += 1

    def _changed(self):
        self.changes += 1

    def do(self, call, /, **args):
        return self.bluetooth.calls[call].run(args)

    def state(self):
        return self.bluetooth.state()

    def id(self, name):
        return next(d["id"] for d in self.do("search") if d["name"] == name)

    def fails(self, text, call, /, **args):
        with pytest.raises(ServiceError) as caught:
            self.do(call, **args)
        assert str(caught.value) == text

    def play(self):
        self.music.calls["play"].run({"what": "songs"})

    def until(self, condition):
        end = time.monotonic() + 3
        while not condition():
            assert time.monotonic() < end, "it did not happen"
            time.sleep(0.005)

    def close(self):
        self.bluetooth.close()
        if self.kind == "bluez":
            self.music.close(), self.linux.close(), self.mpd.stop()


def maker(*kinds):
    @pytest.fixture(params=kinds)
    def make(request):
        worlds = []

        def go(*args, **options):
            worlds.append(World(request.param, *args, **options))
            return worlds[-1]
        yield go
        for w in worlds:
            w.close()
    return make


both, real = maker("pretend", "bluez"), maker("bluez")


def test_search_connect_and_forget(both):
    w = both()
    assert w.do("known") == [] and w.state() == {"name": None}
    assert [d["name"] for d in w.do("search")] == ["Big Cans", "Lost Buds", "Pocket Buds"]
    w.fails("No answer", "connect", id=w.id("Lost Buds"))
    assert w.do("known") == []
    before = w.changes
    w.do("connect", id=w.id("Pocket Buds"))
    assert w.state() == {"name": "Pocket Buds"} and w.volume.state() == {"percent": 20, "output": "bluetooth"} and w.changes > before
    w.do("connect", id=w.id("Big Cans"))
    assert w.state() == {"name": "Big Cans"}
    assert [(d["name"], d["known"], d["connected"]) for d in w.do("known")] == [("Big Cans", True, True), ("Pocket Buds", True, False)]
    w.do("forget", id=w.id("Big Cans"))
    assert w.state() == {"name": None} and w.volume.state()["output"] == "wired"
    assert [d["name"] for d in w.do("known")] == ["Pocket Buds"]


def test_disconnect(both):
    w = both()
    w.do("connect", id=w.id("Pocket Buds"))
    w.do("disconnect")
    assert w.state() == {"name": None} and w.volume.state()["output"] == "wired"
    assert [(d["name"], d["connected"]) for d in w.do("known")] == [("Pocket Buds", False)]
    w.do("disconnect")


@pytest.mark.parametrize("args", [{}, {"id": 5}])
def test_bad_arguments(both, args):
    for call in ("connect", "forget"):
        with pytest.raises(ServiceError):
            both().do(call, **args)


def test_headphones_that_are_not_there(both):
    both().fails("No answer", "connect", id="nobody")


# -- only the real one ------------------------------------------------------------------------------

def test_music_goes_on_in_the_headphones(real):
    w = real()
    w.play()
    w.do("connect", id=w.id("Pocket Buds"))
    assert w.mpd.outputs == {"wired": False, "bluetooth": True} and w.mpd.state == "play"
    assert w.card.controls[CONTROLS["bluetooth"]] == level(20, "bluetooth")


def test_volume_is_ready_before_the_switch(real):
    w = real()
    w.play()
    seen = []
    enable = w.mpd._do_enableoutput
    w.mpd._do_enableoutput = lambda n: (seen.append(dict(w.card.controls)), enable(n))[1]
    w.do("connect", id=w.id("Pocket Buds"))
    assert seen[-1][CONTROLS["bluetooth"]] == level(20, "bluetooth")


@pytest.mark.parametrize("how", ["range", "disconnect", "forget"])
def test_lost_headphones_pause_the_music(real, how):
    """It must not go on out loud from the jack."""
    w = real()
    w.play()
    w.do("connect", id=w.id("Pocket Buds"))
    w.mpd.log.clear()
    if how == "range":
        w.bluez.lose(POCKET)
    else:
        w.do(how, id=POCKET)
    w.until(lambda: w.state() == {"name": None})
    assert w.mpd.state == "pause" and w.mpd.outputs == {"wired": True, "bluetooth": False} and w.volume.state()["output"] == "wired"
    order = [c for c in w.mpd.log if c.startswith(("pause", "enable", "play"))]
    assert order == ["pause 1", "enableoutput 0"]


def test_headphones_connect_by_themselves(real):
    w = real(paired=[POCKET])
    w.bluetooth.begin()
    w.until(lambda: w.bluez.on)
    before = w.changes
    w.bluez.arrive(POCKET)
    w.until(lambda: w.state() == {"name": "Pocket Buds"})
    assert w.volume.state()["output"] == "bluetooth" and w.changes > before
    w.bluez.lose(POCKET)
    w.until(lambda: w.state() == {"name": None})
    assert w.volume.state()["output"] == "wired"


def test_connected_already_when_shuffy_starts(real):
    w = real(paired=[POCKET])
    w.bluez.on = True
    w.bluez.arrive(POCKET)
    w.until(lambda: w.bluez.alsa.lines)
    assert w.state() == {"name": "Pocket Buds"}


def test_headphones_do_not_start_mpd(real):
    w = real()
    w.do("connect", id=w.id("Pocket Buds"))
    w.do("disconnect")
    assert w.starts == 0
    w.do("connect", id=POCKET)
    w.play()
    assert w.starts == 1 and w.mpd.outputs == {"wired": False, "bluetooth": True} and w.mpd.state == "play"


def test_headphones_while_mpd_is_dead(real):
    w = real()
    w.play()
    w.mpd.stop()
    w.do("connect", id=w.id("Pocket Buds"))
    assert w.state() == {"name": "Pocket Buds"} and w.volume.state()["output"] == "bluetooth"


def test_second_headphones_do_not_take_the_music(real):
    w = real(paired=[BIG])
    w.do("connect", id=w.id("Pocket Buds"))
    w.bluez.arrive(BIG)
    w.until(lambda: w.bluez.connected == {POCKET})
    assert w.state() == {"name": "Pocket Buds"}


def test_connecting_others_lets_the_first_go(real):
    """BlueALSA plays on those that connected last, so there may be only one."""
    w = real()
    w.do("connect", id=w.id("Pocket Buds"))
    w.do("connect", id=w.id("Big Cans"))
    assert w.bluez.connected == {BIG}


def test_music_moves_from_one_pair_to_the_other(real):
    w = real()
    w.do("connect", id=w.id("Pocket Buds"))
    w.play()
    w.mpd.log.clear()
    w.do("connect", id=w.id("Big Cans"))
    assert w.mpd.state == "play" and w.state() == {"name": "Big Cans"}
    assert [c for c in w.mpd.log if c.startswith(("pause", "enable", "disableoutput 1"))] == ["pause 1", "disableoutput 1", "enableoutput 1", "pause 0"]


def test_connected_but_no_sound_connection(real):
    w = real({POCKET: Buds("Pocket Buds", sound=False)})
    w.fails("No answer", "connect", id=w.id("Pocket Buds"))
    assert not w.bluez.connected and w.do("known") == [] and w.volume.state()["output"] == "wired"


def test_known_headphones_that_do_not_answer_stay_known(real):
    w = real({LOST: Buds("Lost Buds", answers=False)}, paired=[LOST])
    w.fails("No answer", "connect", id=LOST)
    assert [d["name"] for d in w.do("known")] == ["Lost Buds"]


def test_volume_cannot_be_set_in_the_headphones(real):
    w = real()
    w.play()
    w.card.broken = "shuffy_bluetooth"
    w.fails("No sound: the volume cannot be set", "connect", id=w.id("Pocket Buds"))
    assert w.state() == {"name": None} and not w.bluez.connected and w.volume.state()["output"] == "wired"


@pytest.mark.parametrize("broken", ["aplay", "amixer"])
def test_other_headphones_never_get_the_loud_setting_of_the_first(real, broken):
    w = real()
    w.play()
    w.do("connect", id=w.id("Pocket Buds"))
    w.volume.calls["change"].run({"steps": 30})
    assert w.volume.state()["percent"] == 80
    w.card.broken = broken
    w.fails("No sound: the volume cannot be set", "connect", id=BIG)
    assert BIG not in w.bluez.connected and w.mpd.state == "pause" and w.volume.state()["percent"] == 20
    if broken == "aplay":
        assert w.card.controls[CONTROLS["bluetooth"]] == level(20, "bluetooth")
    w.card.broken = ""
    w.do("connect", id=BIG)
    w.play()
    assert w.volume.state() == {"percent": 20, "output": "bluetooth"} and w.card.controls[CONTROLS["bluetooth"]] == level(20, "bluetooth")


def does_not_answer_for_a_moment(w):
    """And then it is fine again, but says nothing."""
    w.state()
    objects, w.linux.objects = w.linux.objects, None

    def gone(service):
        raise BusError("timeout")
    w.linux.objects = gone
    w.bluetooth.look_again()
    with pytest.raises(ServiceError):
        w.state()
    w.linux.objects = objects


def test_a_look_that_failed_is_repeated_when_somebody_asks(real):
    w = real()
    does_not_answer_for_a_moment(w)

    def works():
        try:
            return w.do("known") == []
        except ServiceError:
            return False
    w.until(works)


def test_a_look_that_failed_is_repeated_by_itself(real, monkeypatch):
    monkeypatch.setattr(follow, "AGAIN_S", 0.05, raising=False)
    w = real()
    does_not_answer_for_a_moment(w)
    before = w.changes
    w.until(lambda: w.changes > before)     # somebody only watches
    assert w.state() == {"name": None}


def test_only_things_that_play_sound_are_listed(real):
    w = real({POCKET: Buds("Pocket Buds"), BIG: Buds("Keyboard", ("00001124-0000-1000-8000-00805f9b34fb",), kind=0x002540),
              LOST: Buds("New Buds", ()), "00:00:00:00:00:14": Buds("", (SOUND,)), "00:00:00:00:00:15": Buds("Phone", (), kind=0x5A020C)})
    assert [d["name"] for d in w.do("search")] == ["New Buds", "Pocket Buds"]      # a new one may not say yet what it can do, but its class does


def test_headphones_that_say_only_a_part_of_what_they_can_do(real):
    handsfree = "0000111e-0000-1000-8000-00805f9b34fb"
    w = real({POCKET: Buds("Pocket Buds", (handsfree,)), BIG: Buds("Phone", (handsfree,), kind=0x5A020C)})
    assert [d["name"] for d in w.do("search")] == ["Pocket Buds"]


def test_the_radio_inside_is_used_and_not_another_one(real):
    w = real()
    w.bluez.stick = True
    assert len(w.do("search")) == 3 and w.bluez.on


def test_forgotten_only_when_bluez_has_really_forgotten(real):
    """It may say so and still know them, when they have just connected by themselves. Seen with BlueZ 5.82."""
    w = real(paired=[POCKET])
    w.bluez.keeps = 2
    w.do("forget", id=POCKET)
    assert w.do("known") == [] and w.bluez.keeps == 0


def test_bluez_never_forgets(real, monkeypatch):
    monkeypatch.setattr(bluetooth, "FORGET_S", 0.1)
    w = real(paired=[POCKET])
    w.bluez.keeps = 10**6
    w.fails("No answer", "forget", id=POCKET)
    assert [d["name"] for d in w.do("known")] == ["Pocket Buds"]


def test_radio_is_off_until_it_is_needed(real):
    w = real()
    w.state()
    assert not w.bluez.on
    w.do("search")
    assert w.bluez.on and not w.bluez.searching
    w.do("connect", id=POCKET)
    w.do("forget", id=POCKET)
    w.until(lambda: not w.bluez.on)


def test_search_while_the_radio_is_already_being_switched_on(real):
    """By the other thread, that has just looked. Seen with BlueZ 5.82."""
    w = real()
    w.state()
    w.bluez.switch_s = 0.1
    w.bluetooth._on_until = time.monotonic() + 60
    w.bluetooth._news.set()
    w.until(w.bluez.switching.locked)
    assert len(w.do("search")) == 3 and w.bluez.on


def test_somebody_else_is_switching_the_radio(real):
    w = real()
    w.state()
    w.bluez.busy = 2
    assert len(w.do("search")) == 3 and w.bluez.on


def test_radio_goes_on_for_known_headphones(real):
    w = real(paired=[POCKET])
    w.state()
    w.until(lambda: w.bluez.on)


@pytest.mark.parametrize("missing", ["org.bluez", "org.bluealsa"])
def test_a_program_is_missing_and_comes_back(real, missing):
    w = real()
    w.play()
    w.do("connect", id=w.id("Pocket Buds"))
    program = w.linux.programs[missing]
    w.linux.remove(missing)

    def gone():
        try:
            w.state()
        except ServiceError as exc:
            return str(exc) == "Bluetooth is not\navailable"
    w.until(gone)
    w.until(lambda: w.mpd.state == "pause" and w.volume.state()["output"] == "wired")
    for call, args in (("search", {}), ("connect", {"id": POCKET}), ("known", {}), ("forget", {"id": POCKET})):
        w.fails("Bluetooth is not\navailable", call, **args)
    w.linux.add(missing, program)
    w.until(lambda: not gone())


def test_no_radio(real):
    w = real()
    w.bluez.radio = False
    with pytest.raises(ServiceError, match="Bluetooth is not\navailable"):
        w.state()


def test_others_stay_out_while_a_pair_is_in_use(real):
    """They would get the sound at the volume that was chosen for the first pair."""
    w = real(paired=[POCKET, BIG])
    w.state()
    assert w.bluez.calls(BIG)
    w.until(lambda: w.state()["name"] == "Big Cans" and w.bluez.trusted == {BIG})
    w.play()
    assert not w.bluez.calls(POCKET) and w.bluez.alsa.lines == [w.bluez.path(BIG)]
    w.do("connect", id=POCKET)          # but whoever chooses them gets them
    w.until(lambda: w.state()["name"] == "Pocket Buds" and w.bluez.trusted == {POCKET})
    assert w.volume.state() == {"percent": 20, "output": "bluetooth"}
    w.do("disconnect")
    w.until(lambda: w.bluez.trusted == {POCKET, BIG})
    assert w.bluez.calls(BIG)


def test_agent(real):
    w = real(paired=[POCKET])
    w.state()
    handler = w.linux.handlers["/shuffy/agent", "org.bluez.Agent1"]
    handler("RequestAuthorization", (w.bluez.path(POCKET),)), handler("AuthorizeService", (w.bluez.path(POCKET), SOUND))
    handler("Cancel", ()), handler("Release", ())
    with pytest.raises(Exception, match="Rejected"):
        handler("AuthorizeService", (w.bluez.path(BIG), SOUND))         # nobody asked for these
    with pytest.raises(Exception, match="Rejected"):
        handler("RequestPinCode", (w.bluez.path(POCKET),))


def test_disconnect_only_the_requested_headphones(both):
    w = both()
    pocket, big = w.id("Pocket Buds"), w.id("Big Cans")
    w.do("connect", id=pocket)
    w.do("connect", id=big)
    w.do("disconnect", id=pocket)
    assert w.state()["name"] == "Big Cans"
    assert w.volume.state()["output"] == "bluetooth"
    w.do("disconnect", id=big)
    assert w.state()["name"] is None
