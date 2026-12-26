"""Sounds of apps: nothing sounds before the volume is read back, and only on the limited outputs."""

import os
import subprocess
import wave

import pytest

from helpers import write_app
from shuffy.core.services import Handle, ServiceError
from shuffy.manifest import load_manifest
from shuffy.services.sound import AT_ONCE, SoundService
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


@pytest.mark.parametrize("output, device", [("wired", "shuffy"), ("bluetooth", "shuffy_bluetooth")])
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


def test_one_more_than_fits_ends_the_oldest_and_leaving_ends_all():
    service, _, players = sound()
    for _ in range(AT_ONCE + 1):
        os.close(service.calls["open"].run(ARGS).fd)
    assert [p.killed for p in players] == [True] + [False] * AT_ONCE
    service.app_gone()
    assert all(p.killed for p in players)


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
