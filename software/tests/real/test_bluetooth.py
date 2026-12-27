"""Real BlueZ, BlueALSA and MPD, and a headset that exists only in this computer: btvirt makes two radios
that hear each other. shuffy has the first (hci0), the headset is the second (hci1). What arrives in the
headset is recorded and measured."""

import math
import subprocess
import tempfile
import time
from array import array
from contextlib import contextmanager
from pathlib import Path

import pytest
from conftest import empty, run, until
from sound import loudest, tone

from shuffy.bus import Bus, BusError
from shuffy.core.services import ServiceError
from shuffy.services.bluetooth import AGENT, AGENT_PATH, BluetoothService
from shuffy.services.music import MusicService
from shuffy.services.volume import VolumeService

BLUEZ, HEADSET = "org.bluez", "/org/bluez/hci1"


class Headset:
    def __init__(self):
        self.bus, self.sound, self.programs = Bus(), None, []

    def on(self):
        if self.sound:
            self.sound.kill(), self.sound.wait()
        self.sound = subprocess.Popen(["bluealsa", "-B", "buds", "-i", "hci1", "-p", "a2dp-sink"], stderr=subprocess.DEVNULL)
        time.sleep(0.7)
        for name, signature, value in (("Powered", "b", True), ("Alias", "s", "Pocket Buds"), ("Discoverable", "b", True), ("Pairable", "b", True)):
            self.bus.set(BLUEZ, HEADSET, BLUEZ + ".Adapter1", name, signature, value)

    def off(self):
        """The battery is empty."""
        self.bus.set(BLUEZ, HEADSET, BLUEZ + ".Adapter1", "Powered", "b", False)
        self.sound.kill(), self.sound.wait()
        self.sound = None

    def radios_are_alive(self):
        if any(p.poll() is not None for p in self.programs):
            pytest.fail("btvirt has crashed, which it does about once in a hundred pairings: run this again")

    def shuffy(self):
        """Path of our device, as the headset sees it."""
        return next(p for p, o in self.bus.objects(BLUEZ).items() if p.startswith(HEADSET + "/") and BLUEZ + ".Device1" in o)

    def forgets(self):
        """As if somebody holds its button until it blinks: ready for a new pair."""
        for path, o in self.bus.objects(BLUEZ).items():
            if path.startswith(HEADSET + "/") and BLUEZ + ".Device1" in o:
                self.bus.call(BLUEZ, HEADSET, BLUEZ + ".Adapter1", "RemoveDevice", "o", (path,))

    def calls(self):
        """It connects by itself, as headphones do when they are switched on. Like them, it tries again."""
        for left in (2, 1, 0):
            try:
                return self.bus.call(BLUEZ, self.shuffy(), BLUEZ + ".Device1", "Connect", timeout=20)
            except BusError:
                if not left:
                    raise
                time.sleep(1)

    @contextmanager
    def record(self):
        """What arrives, in an array that is filled at the end. In a file: a full pipe would hold up the sound."""
        line = next(iter(self.bus.call("org.bluealsa.buds", "/org/bluealsa", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]))
        samples = array("h")
        with tempfile.TemporaryFile() as file:
            program = subprocess.Popen(["bluealsa-cli", "-B", "buds", "open", line], stdin=subprocess.DEVNULL, stdout=file, stderr=subprocess.DEVNULL)
            yield samples
            program.terminate(), program.wait(5)
            file.seek(0)
            data = file.read()
        samples.frombytes(data[: len(data) // 2 * 2])

    def hears(self) -> float | None:
        """The loudest sound of half a second, in dB below full. None is silence."""
        with self.record() as samples:
            time.sleep(1.2)
        peak = max(map(abs, samples[len(samples) // 2:]), default=0)
        return 20 * math.log10(peak / 2**15) if peak > 3 else None


@pytest.fixture(scope="module")
def headset(card):
    empty(Path("/srv/music"))
    tone(Path("/srv/music/a.wav"), 120), tone(Path("/srv/music/b.wav"), 120)
    Path("/etc/dbus-1/system.d/buds.conf").write_text("""<busconfig><policy user="root"><allow own="org.bluealsa.buds"/>
        <allow send_destination="org.bluealsa.buds"/></policy></busconfig>""")
    run("systemctl", "reload", "dbus")
    run("modprobe", "hci_uart")
    programs = [subprocess.Popen(["btvirt", "-s"], stdout=subprocess.DEVNULL)]
    until(lambda: Path("/tmp/bt-server-bredrle").exists())
    for i in range(2):
        programs.append(subprocess.Popen(["socat", f"PTY,raw,echo=0,link=/tmp/hci{i}", "UNIX-CONNECT:/tmp/bt-server-bredrle"]))
        until(lambda: Path(f"/tmp/hci{i}").exists())
        programs.append(subprocess.Popen(["btattach", "-B", f"/tmp/hci{i}", "-P", "h4"], stdout=subprocess.DEVNULL))
        until(lambda: Path(f"/sys/class/bluetooth/hci{i}").exists())
    # hci0 only: the unit of Debian takes every radio
    Path("/etc/systemd/system/bluealsa.service.d").mkdir(parents=True, exist_ok=True)
    Path("/etc/systemd/system/bluealsa.service.d/test.conf").write_text("[Service]\nExecStart=\nExecStart=/usr/bin/bluealsa -i hci0 -p a2dp-source\n")
    run("systemctl", "daemon-reload"), run("systemctl", "start", "bluetooth", "bluealsa")
    time.sleep(1)
    h = Headset()
    h.programs = programs
    h.on()
    yield h
    for p in programs:
        p.kill()


class World:
    def __init__(self, headset):
        self.headset, self.bus, self.volume = headset, Bus(), VolumeService()
        self.music = MusicService(self.volume)
        self.bluetooth = BluetoothService(self.bus, self.volume, self.music)

        def asked(member, args):        # there is one BlueZ for both ends, so our agent is asked by the headset too
            if not (args and str(args[0]).startswith(HEADSET)):
                self.bluetooth._asked(member, args)
        self.bus.provide(AGENT_PATH, AGENT, asked)
        tell = self.bluetooth._tell

        def watched(path, interface, method, *args, **options):
            try:
                tell(path, interface, method, *args, **options)
            except BusError as exc:
                self.pair_hung = self.pair_hung or (method == "Pair" and exc.name == "timeout")
                raise
        self.bluetooth._tell, self.pair_hung = watched, False
        self.told = []
        self.bluetooth.changed = lambda: self.told.append(self.name())

    def name(self):
        try:
            return self.bluetooth.state()["name"]
        except ServiceError as exc:
            return exc

    def do(self, call, **args):
        return self.bluetooth.calls[call].run(args)

    def play(self):
        until(lambda: self.music.calls["list"].run({"what": "songs"})["total"] >= 2)
        self.music.calls["play"].run({"what": "songs"})

    def connect(self, again=True):
        """btvirt sometimes tells the end of the pairing to the wrong side, and BlueZ waits for it for ever. A radio must
        answer the side that asked (Authentication Complete), so this is not for shuffy to mend."""
        self.pair_hung = False
        buds = next((d for d in self.do("known") if d["name"] == "Pocket Buds"), None)
        buds = buds or next(d for d in self.do("search") if d["name"] == "Pocket Buds")
        try:
            self.do("connect", id=buds["id"])
        except ServiceError:
            self.headset.radios_are_alive()
            if not self.pair_hung:
                raise
            print("btvirt did not answer the pairing, once more")
            self.headset.forgets()
            return self.connect(again=False) if again else pytest.fail("btvirt did not answer the pairing twice")
        return buds["id"]

    def close(self):
        self.bluetooth.close(), self.music.close(), self.bus.close()


@pytest.fixture
def world(headset):
    w = World(headset)
    yield w
    for forget in (lambda: [w.do("forget", id=d["id"]) for d in w.do("known")], headset.forgets):
        try:
            forget()
        except (ServiceError, BusError) as exc:
            print("not forgotten:", exc)
    w.close()


def test_search_pair_play_and_forget(world):
    assert world.do("known") == []
    world.play()
    found = [d for d in world.do("search") if d["name"] == "Pocket Buds"]
    assert len(found) == 1 and not found[0]["known"]
    world.do("connect", id=found[0]["id"])
    assert world.name() == "Pocket Buds" and world.volume.state() == {"percent": 20, "output": "bluetooth"}
    assert world.music.state()["playing"]
    level = world.headset.hears()
    assert level is not None and abs(level - -36.5) < 1.5       # 20 %. SBC changes a sine a little
    assert loudest(0.3) is None                                 # nothing from the jack
    world.volume.calls["change"].run({"steps": 40})             # 100 %
    time.sleep(1.5)
    assert abs(world.headset.hears() - -9.0) < 1.0
    world.do("forget", id=found[0]["id"])
    assert world.name() is None and world.do("known") == [] and not world.music.state()["playing"]
    assert loudest(0.3) is None


def test_turned_down_it_is_soon_quieter(world):
    """What was sent already is still heard. That must not be long."""
    world.play()
    world.connect()
    world.volume.calls["change"].run({"steps": 40})
    time.sleep(1.5)
    with world.headset.record() as samples:
        time.sleep(1)
        begin = time.monotonic()
        world.volume.calls["change"].run({"steps": -40})
        took = time.monotonic() - begin
        time.sleep(1.5)
        end = time.monotonic()
    peaks = [max(map(abs, samples[i:i + 960])) for i in range(0, len(samples) - 960, 960)]     # of 10 ms each
    loud = [i for i, p in enumerate(peaks) if p > 2**15 * 10 ** (-12 / 20)]
    late = (end - begin) - (len(peaks) - loud[-1]) / 100
    print(f"loudness changed after {late:.2f} s, the call took {took:.2f} s")
    assert abs(20 * math.log10(peaks[-1] / 2**15) - -36.5) < 1.5 and late < 0.8


def test_the_battery_is_empty_while_music_plays(world):
    world.play()
    world.connect()
    before = world.music.state()["elapsed"]
    recorder = subprocess.Popen(["arecord", "-q", "-D", "hw:sndrpihifiberry,1,0", "-f", "S32_LE", "-r", "48000", "-c", "2", "-t", "raw", "-d", "8"],
                                stdout=subprocess.PIPE)
    world.headset.off()
    until(lambda: world.name() is None, 10)
    until(lambda: not world.music.state()["playing"])
    out = recorder.communicate(timeout=15)[0]
    assert max(map(abs, array("i", out)), default=0) == 0       # not a sound from the jack, at any time
    assert world.volume.state()["output"] == "wired" and before <= world.music.state()["elapsed"] < before + 8
    world.music.calls["toggle"].run({})
    assert world.music.state()["playing"] and abs(loudest(0.3) - -33.8) < 0.3      # a click, and it goes on there
    world.headset.on()


def test_they_connect_by_themselves(world):
    world.connect()
    world.do("disconnect")
    assert world.name() is None and [d["connected"] for d in world.do("known")] == [False]
    world.play()
    world.headset.calls()
    until(lambda: world.name() == "Pocket Buds", 15)
    assert world.volume.state()["output"] == "bluetooth" and world.headset.hears() is not None


def test_others_stay_out_while_a_pair_is_in_use(world, monkeypatch):
    """There is one headset here, so it is the second pair, and the first one is only said to be there."""
    world.connect()
    world.do("disconnect")
    service, first = world.bluetooth, "/org/bluez/hci0/dev_00_00_00_00_00_99"
    lines = service._lines
    monkeypatch.setattr(service, "_lines", lambda: lines() | {first})
    service._using = first
    service.look()
    came = []
    try:
        world.headset.calls()
        for _ in range(30):
            came += lines()
            time.sleep(0.1)
    except BusError as exc:
        print("refused:", exc)
    assert not came
    monkeypatch.undo()
    service._using = ""
    service.look()
    world.headset.calls()
    until(lambda: world.name() == "Pocket Buds", 15)


@pytest.mark.parametrize("playing", [False, True])
def test_shuffy_is_started_again_with_headphones_connected(world, playing):
    world.connect()
    if playing:
        world.play()
        world.volume.calls["change"].run({"steps": 40})
    world.bluetooth.close(), world.music._closed.set()          # it crashed. The next one starts
    again = World(world.headset)
    try:
        again.music.begin(), again.bluetooth.begin()
        until(lambda: again.name() == "Pocket Buds")
        assert again.volume.state() == {"percent": 20, "output": "bluetooth"}
        time.sleep(1)
        assert again.headset.hears() is None and loudest(0.3) is None
        again.play()
        time.sleep(1.5)
        assert abs(again.headset.hears() - -36.5) < 1.5 and loudest(0.3) is None
    finally:
        again.close()


def test_not_there(world):
    address = world.connect()
    world.headset.off()
    until(lambda: world.name() is None, 10)
    begin = time.monotonic()
    with pytest.raises(ServiceError, match="No answer"):
        world.do("connect", id=address)
    assert time.monotonic() - begin < 40 and [d["name"] for d in world.do("known")] == ["Pocket Buds"]
    world.headset.on()


@pytest.mark.parametrize("program", ["bluealsa", "bluetooth"])
def test_a_program_dies_and_comes_back(world, program):
    world.play()
    world.connect()
    run("systemctl", "stop", program)
    until(lambda: isinstance(world.name(), ServiceError))
    until(lambda: not world.music.state()["playing"])
    assert world.volume.state()["output"] == "wired"
    run("systemctl", "start", "bluetooth", "bluealsa")
    until(lambda: not isinstance(world.name(), ServiceError), 15)
    if program == "bluetooth":
        world.headset.on()          # it is in the same computer


def test_another_program_has_the_headphones(world):
    world.connect()
    other = subprocess.Popen(["aplay", "-q", "-D", "shuffy_bluetooth", "/srv/music/a.wav"])
    try:
        time.sleep(1)
        assert other.poll() is None
        until(lambda: world.music.calls["list"].run({"what": "songs"})["total"] >= 2)
        with pytest.raises(ServiceError, match="Another app is using the headphones"):
            world.music.calls["play"].run({"what": "songs"})
    finally:
        other.kill(), other.wait()
    time.sleep(0.5)
    world.play()
    assert world.music.state()["playing"]
