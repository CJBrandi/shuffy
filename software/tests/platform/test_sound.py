"""Sounds of apps: nothing sounds before the volume is read back, and only on the limited outputs."""

import os
import re
import subprocess
import time
import wave
from pathlib import Path

import pytest

from helpers import HELLO, write_app
from shuffy.core.core import MAX_OPEN
from shuffy.services.music import MusicService
from shuffy.core.services import Handle, ServiceError
from shuffy.manifest import load_manifest
from shuffy.services.sound import SoundService
from shuffy.services.volume import NO_SOUND, VolumeService
from shuffy.sim.pretend import PretendSound, PretendVolume

ARGS = {"rate": 22050, "channels": 1}


class Player:
    def __init__(self, ran, args, busy=False):
        ran.append(args)
        self.killed, self.busy = False, busy

    def poll(self):
        return 0 if self.killed else None

    def wait(self, timeout=None):
        if timeout is not None and not self.busy:
            raise subprocess.TimeoutExpired("aplay", timeout)

    def kill(self):
        self.killed = True


class Volume:
    def __init__(self, output="wired", broken=False, ran=None):
        self.output, self.broken, self.ran = output, broken, ran

    def state(self):
        return {"output": self.output}

    def prepare(self, output):
        if self.broken:
            raise ServiceError(NO_SOUND)
        self.ran.append("prepared " + output)


def sound(output="wired", busy=False, broken=False):
    ran, players = [], []

    def popen(args, **more):
        players.append(Player(ran, args, busy))
        return players[-1]
    return SoundService(Volume(output, broken, ran), popen=popen), ran, players


@pytest.mark.parametrize("output, device", [("wired", "shuffy_app"), ("bluetooth", "shuffy_bluetooth")])
def test_volume_first_then_the_limited_output(output, device):
    service, ran, _ = sound(output)
    handle = service.calls["open"].run(ARGS)
    os.close(handle.fd)
    assert ran[0] == "prepared " + output and ran[1][ran[1].index("-D") + 1] == device and ran[1][0] == "aplay"


def test_a_volume_that_cannot_be_set_means_no_sound():
    service, ran, players = sound(broken=True)
    with pytest.raises(ServiceError, match="No sound"):
        service.calls["open"].run(ARGS)
    assert not players


def test_with_the_real_volume_service_a_wrong_read_back_means_no_sound():
    def run(args, **more):
        out = ": values=255,255" if "cget" in args else ""     # ALSA says: at its maximum
        return subprocess.CompletedProcess(args, 0, out, "")
    started = []
    service = SoundService(VolumeService(run=run), popen=lambda args, **more: started.append(args))
    with pytest.raises(ServiceError, match="No sound"):
        service.calls["open"].run(ARGS)
    assert not started


@pytest.mark.parametrize("args", [{}, {"rate": 96000, "channels": 1}, {"rate": 22050, "channels": 6}, {"rate": "8000", "channels": 1}])
def test_nonsense_is_refused(args):
    service, _, players = sound()
    with pytest.raises(ServiceError):
        service.calls["open"].run(args)
    assert not players


def test_leaving_ends_the_sound():
    service, _, players = sound()
    os.close(service.calls["open"].run(ARGS).fd)
    service.app_gone()
    assert players[0].killed


def test_headphones_taken_by_music_is_silence_without_an_error():
    service, _, _ = sound("bluetooth", busy=True)
    assert service.calls["open"].run(ARGS) == {}


CODE = """
from shuffy import App
app = App()
@app.on("go")
def go(value):
    app.sound.tone(440, 0.05, failed=fail)
    app.sound.play("a.wav", failed=fail)
    app.sound.play("main.py", failed=fail)
    app.sound.stop()
    app.request("sound.stop", done=lambda r: (print("done"), app.quit()), failed=fail)
def fail(text):
    print(text)
@app.on_draw
def draw(screen): screen.text(0, 0, "x")
app.run()
"""


class Counting(PretendSound):
    opened = 0

    def _open(self, args):
        out = super()._open(args)
        self.opened += isinstance(out, Handle)
        return out


@pytest.mark.parametrize("permissions, said, opened", [
    (["sound"], ["shuffy plays WAV files only", "done"], 2),
    ([], ["shuffy plays WAV files only"] + ["This app needs the permission sound"] * 3, 0)])
def test_through_library_and_core(rig, tmp_path, permissions, said, opened):
    write_app(tmp_path / "app", CODE)
    toml = tmp_path / "app" / "shuffy.toml"
    toml.write_text(toml.read_text() + f"permissions = {permissions}\n")
    with wave.open(str(tmp_path / "app" / "a.wav"), "wb") as w:
        w.setnchannels(2), w.setsampwidth(1), w.setframerate(8000), w.writeframes(bytes(200000))
    service = Counting(PretendVolume())
    r = rig(load_manifest(tmp_path / "app"), services=[service])
    r.core.launch("test.demo")
    r.until(lambda: r.core._greeted)
    r.controls.push("go")
    if permissions:
        r.until(r.said("done"))
    r.until(lambda: len(r.runner.log()) >= len(said))
    assert r.runner.log() == said and service.opened == opened


# -- the limit holds for the sum, and when the output changes ---------------------------------------------

def test_one_sound_at_a_time_on_the_apps_own_path():
    service, ran, players = sound()
    os.close(service.calls["open"].run(ARGS).fd)
    start = time.monotonic()
    os.close(service.calls["open"].run(ARGS).fd)
    assert [p.killed for p in players] == [True, False]
    assert time.monotonic() - start >= 0.2       # what the first left in the mixer has been played
    assert ran[1][ran[1].index("-D") + 1] == "shuffy_app"


def test_the_two_ways_to_the_jack_share_the_limit():
    text = (Path(__file__).parents[2] / "etc/asound-os.conf").read_text()
    shares = [float(x) for x in re.findall(r"ttable\.0\.0 ([0-9.]+)", text)]
    assert sorted(shares) == [0.25, 0.75]


def headphones_connect(volume):
    volume.use("bluetooth", "AA:BB")


def real_volume():
    def run(args, **more):
        out = ""
        if "cset" in args:
            run.value = args[-1]
        if "cget" in args:
            out = f": values={run.value},{run.value}"
        return subprocess.CompletedProcess(args, 0, out, "")
    return VolumeService(run=run)


def test_a_change_of_output_ends_the_sound():
    volume, players = real_volume(), []
    service = SoundService(volume, popen=lambda args, **more: players.append(Player([], args)) or players[-1])
    os.close(service.calls["open"].run(ARGS).fd)
    headphones_connect(volume)
    assert players[0].killed


def test_a_sound_started_while_the_output_changes_is_ended():
    volume, players = real_volume(), []

    def popen(args, **more):
        players.append(Player([], args))
        headphones_connect(volume)
        return players[-1]
    service = SoundService(volume, popen=popen)
    assert service.calls["open"].run(ARGS) == {} and players[0].killed


def test_music_takes_the_headphones_from_an_app():
    volume, players = real_volume(), []
    service = SoundService(volume, popen=lambda args, **more: players.append(Player([], args)) or players[-1])
    headphones_connect(volume)
    os.close(service.calls["open"].run(ARGS).fd)
    volume.end_other_sounds()
    assert players[0].killed
    assert service.calls["open"].run(ARGS) == {} and len(players) == 1     # not while MPD opens them


class Mpd:
    def __init__(self, fails):
        self.fails, self.sent, self.failed = fails, [], False

    def command(self, text):
        if text != "clearerror":
            self.sent.append(text)
            self.failed = len(self.sent) <= self.fails

    def status(self):
        return {"state": "pause", "error": "busy"} if self.failed else {"state": "play", "elapsed": "1"}


@pytest.mark.parametrize("fails, works", [(1, True), (2, False)])
def test_music_tries_once_more_on_busy_headphones(fails, works):
    volume = real_volume()
    headphones_connect(volume)
    ended = []
    volume.moved = lambda claim=False: ended.append(claim)
    music, mpd = MusicService(volume), Mpd(fails)
    if works:
        music._sound(mpd, "pause 0")
    else:
        with pytest.raises(ServiceError):
            music._sound(mpd, "pause 0")
    assert mpd.sent == ["pause 0"] * 2 and len(ended) == 2


FLOOD = """
import time
for i in range(1200):
    send(type="request", id=i, do="sound.open", args={"rate": 8000, "channels": 1})
    time.sleep(0.002)
say("sent")
time.sleep(30)
"""


def test_an_app_that_never_reads_does_not_pile_up_open_files(rig, tmp_path):
    write_app(tmp_path / "app", HELLO + FLOOD)
    toml = tmp_path / "app" / "shuffy.toml"
    toml.write_text(toml.read_text() + 'permissions = ["sound"]\n')
    r = rig(load_manifest(tmp_path / "app"), services=[PretendSound(PretendVolume())])
    r.core.launch("test.demo")
    most = 0

    def look():
        nonlocal most
        most = max(most, len(r.core._files))
        return "sent" in r.runner.log() or r.core.front is None
    r.until(look, 30)
    assert most <= MAX_OPEN, most
