"""The volume: one per output, never above its limit, and set before anything sounds."""

import re
import subprocess
from pathlib import Path

import pytest

from shuffy import config
from shuffy.core.services import ServiceError
from shuffy.services.volume import CARD, CONTROLS, FLOOR_DB, LIMIT_DB, STEPS, VolumeService, level

CONF = Path(__file__).parents[2] / "etc/asound-os.conf"


class Card:
    """ALSA as far as shuffy uses it: a control appears with the first sound, at its maximum."""

    def __init__(self):
        self.controls, self.said, self.broken = {}, [], ""

    def __call__(self, args, **options):
        assert not options.get("shell") and options["timeout"] and options["env"]["LC_ALL"] == "C"
        self.said.append(args)
        out, name = "", None
        if self.broken and self.broken in " ".join(args):
            return subprocess.CompletedProcess(args, 1, "", "broken")
        if args[0] == "aplay":
            device = args[args.index("-D") + 1]
            assert options["input"] == bytes(8)
            self.controls.setdefault(CONTROLS["bluetooth" if "bluetooth" in device else "wired"], 255)
        else:
            name = args[-2 if "cset" in args else -1]
            name = re.fullmatch("name='(.*)'", name)[1]
            if name not in self.controls:
                return subprocess.CompletedProcess(args, 1, "", "no such control")
            if "cset" in args:
                self.controls[name] = int(args[-1])
            else:
                out = f"numid=1,iface=MIXER,name='{name}'\n  ; type=INTEGER,min=0,max=255\n  : values={self.controls[name]},{self.controls[name]}\n"
        return subprocess.CompletedProcess(args, 0, out, "")


@pytest.fixture
def card():
    return Card()


@pytest.fixture
def volume(card):
    return VolumeService(run=card)


def change(volume, steps):
    volume.calls["change"].run({"steps": steps})


def decibel(value):
    return FLOOR_DB + (LIMIT_DB["wired"] - FLOOR_DB) * value / STEPS


def test_curve():
    values = [level(p, "wired") for p in range(101)]
    assert values[0] == 0 and values[1] >= 1 and values[100] == STEPS == 255
    assert values == sorted(values)
    for percent, db in ((10, -43.7), (30, -31.3), (50, -23.7), (100, -9.0)):      # as MPD did it so far
        assert abs(decibel(level(percent, "wired")) - db) <= 0.2


def test_the_limits_are_what_the_design_says_and_what_alsa_is_told():
    assert LIMIT_DB == {"wired": -9.0, "bluetooth": -9.0}
    text = re.sub("#.*", "", CONF.read_text())
    assert [float(x) for x in re.findall(r"max_dB\s+(\S+)", text)] == list(LIMIT_DB.values())
    assert [float(x) for x in re.findall(r"min_dB\s+(\S+)", text)] == [FLOOR_DB] * 2
    assert re.findall(r"resolution\s+(\d+)", text) == [str(STEPS + 1)] * 2
    assert re.findall(r'name "([^"]+)"', text) == list(CONTROLS.values())
    assert CARD in text and "shuffy_dmix" in text


def test_nothing_is_asked_of_alsa_before_it_is_needed(volume, card):
    assert volume.state() == {"percent": config.VOLUME_START, "output": "wired"}
    change(volume, 1)
    assert volume.state()["percent"] == 32 and not card.said


def test_silent_sample_then_volume_then_read_back(volume, card):
    volume.prepare("wired")
    assert [a[0] for a in card.said] == ["aplay", "amixer", "amixer"]
    assert "cset" in card.said[1] and "cget" in card.said[2]
    assert card.controls == {CONTROLS["wired"]: level(30, "wired")}
    volume.prepare("wired")
    assert len(card.said) == 3          # it stays as it is, as long as the card is there
    change(volume, 2)
    assert card.controls[CONTROLS["wired"]] == level(34, "wired")


@pytest.mark.parametrize("broken", ["aplay", "cset", "cget"])
def test_without_a_volume_there_is_no_sound(volume, card, broken):
    card.broken = broken
    with pytest.raises(ServiceError, match="No sound"):
        volume.prepare("wired")
    card.broken = ""
    volume.prepare("wired")             # and it is tried again


def test_a_volume_that_did_not_arrive_is_no_volume(volume, card):
    real = card.__call__

    def forgetful(args, **options):
        result = real(args, **options)
        if "cset" in args:
            card.controls[CONTROLS["wired"]] = 255
        return result
    volume._run = forgetful
    with pytest.raises(ServiceError, match="No sound"):
        volume.prepare("wired")


@pytest.mark.parametrize("exc", [FileNotFoundError("aplay"), subprocess.TimeoutExpired("aplay", 5)])
def test_alsa_is_missing_or_hangs(exc):
    def run(*args, **options):
        raise exc
    with pytest.raises(ServiceError, match="No sound"):
        VolumeService(run=run).prepare("wired")


def test_a_failed_change_is_not_shown_as_done(volume, card):
    volume.prepare("wired")
    card.broken = "cset"
    with pytest.raises(ServiceError):
        change(volume, 5)
    assert volume.state()["percent"] == 30
    card.broken = ""
    card.controls.clear()               # the card was gone for a moment, and ALSA starts at the maximum again
    volume.prepare("wired")
    assert card.controls == {CONTROLS["wired"]: level(30, "wired")}


def test_outputs_keep_their_own_percent(volume, card):
    told = []
    volume.changed = lambda: told.append(volume.state())
    volume.use("wired")
    change(volume, 10)
    volume.use("bluetooth", "01")
    assert volume.state() == {"percent": 20, "output": "bluetooth"} == told[-1]
    assert card.controls == {CONTROLS["wired"]: level(50, "wired"), CONTROLS["bluetooth"]: level(20, "bluetooth")}
    change(volume, -200)
    assert volume.state()["percent"] == 0 and card.controls[CONTROLS["bluetooth"]] == 0
    volume.use("wired")
    assert volume.state() == {"percent": 50, "output": "wired"}


def test_same_headphones_keep_their_percent(volume):
    volume.use("bluetooth", "01")
    change(volume, 20)
    volume.use("wired"), volume.use("bluetooth", "01")
    assert volume.state()["percent"] == 60


@pytest.mark.parametrize("before, after", [(20, 20), (-5, 10)])
def test_other_headphones_are_never_louder(volume, card, before, after):
    volume.use("bluetooth", "01")
    change(volume, before)
    volume.use("wired")
    card.said.clear()
    volume.use("bluetooth", "02")
    assert volume.state()["percent"] == after
    assert card.controls[CONTROLS["bluetooth"]] == level(after, "bluetooth")
    volume.use("bluetooth", "01")
    assert volume.state()["percent"] == after       # and it does not jump back either


def test_a_failed_switch_changes_nothing(volume, card):
    volume.use("wired")
    card.broken = "shuffy_bluetooth"
    with pytest.raises(ServiceError):
        volume.use("bluetooth", "01")
    assert volume.state() == {"percent": 30, "output": "wired"}


@pytest.mark.parametrize("steps", ["x", True, 1.5, None])
def test_bad_steps(volume, steps):
    with pytest.raises(ServiceError):
        change(volume, steps)
