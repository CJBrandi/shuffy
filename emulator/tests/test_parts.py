"""Display chip, power circuit and pretend MPD."""

import random
from pathlib import Path

import pytest
from PIL import Image

from shuffy_emulator.board import BUTTON, LATCH, Board
from shuffy_emulator.mpd import MpdError, PretendMpd
from shuffy_emulator.oled import DARK, SH1106


class Wire:
    """luma's serial interface, connected straight to the chip."""

    def __init__(self, chip): self.chip = chip
    def command(self, *c): self.chip.write(0, bytes(c))
    def data(self, d): self.chip.write(1, bytes(d))
    def cleanup(self): pass


def noise():
    return Image.frombytes("1", (128, 64), random.Random(1).randbytes(1024))


def test_picture_from_luma_is_upright_when_turned():
    from luma.oled.device import sh1106
    chip = SH1106()
    sh1106(Wire(chip), rotate=2).display(noise())
    assert chip.picture() == noise().tobytes()


def test_firmware_that_forgets_to_turn_it_is_upside_down():
    from luma.oled.device import sh1106
    chip = SH1106()
    sh1106(Wire(chip), rotate=0).display(noise())
    assert chip.picture() == noise().rotate(180).tobytes()


def test_wrong_driver_does_not_look_right():
    from luma.oled.device import ssd1306
    chip = SH1106()
    ssd1306(Wire(chip), rotate=2).display(noise())
    assert chip.picture() != noise().tobytes()


def test_dark_until_switched_on_and_after_reset():
    chip = SH1106()
    chip.write(1, b"\xff" * 132)
    assert chip.picture() == DARK
    chip.write(0, b"\xaf")
    assert chip.picture() != DARK
    chip.write(0, b"\xa7")          # inverted
    assert chip.picture()[-1] == 0xFF
    chip.reset()
    assert chip.picture() == DARK


def test_too_much_data_does_not_break_the_chip():
    chip = SH1106()
    chip.write(0, b"\x0f\x1f\xaf")
    chip.write(1, bytes(5000))
    assert len(chip.picture()) == 1024


def board():
    power, said = [], []
    return Board(power.append, said.append), power, said


def test_letting_go_too_early_switches_off():
    b, power, _ = board()
    b.set_knob(True)
    b.set_knob(False)
    assert power == [True, False]


def test_latch_holds_and_releases():
    b, power, said = board()
    b.set_knob(True)
    b.set_pin(LATCH, "out", 1, "config.txt")
    b.set_knob(False)
    assert b.powered and not said
    b.set_knob(True)
    b.set_pin(LATCH, "out", 0, "shutdown hook")
    assert b.powered                # the knob still holds it
    b.set_knob(False)
    assert power == [True, False]


@pytest.mark.parametrize("mode,level", [("in", 0), ("out", 0)])
def test_firmware_that_takes_the_latch_loses_power(mode, level):
    b, power, said = board()
    b.set_knob(True)
    b.set_pin(LATCH, "out", 1, "config.txt")
    b.set_knob(False)
    b.set_pin(LATCH, mode, level, "firmware")
    assert power == [True, False] and "GPIO24" in said[0]


def test_battery_out_and_in():
    b, power, _ = board()
    b.set_knob(True)
    b.set_pin(LATCH, "out", 1, "config.txt")
    b.set_knob(False)
    b.set_battery(False)
    b.set_battery(True)
    assert power == [True, False]   # does not start by itself
    b.set_pin(BUTTON, "in", 0, "firmware")
    assert b.pins == {}


def test_mpd_songs_go_on():
    now = [0.0]
    m = PretendMpd(lambda: now[0])
    m.command('add "demo/untitled.wav"')
    m.command('add "demo/night bus.wav"')
    m.command("play")
    assert "state: play" in m.command("status")
    now[0] = 13
    assert m.title() == "Night Bus" and m.elapsed() == 1
    m.command("pause 1")
    now[0] = 500
    assert m.elapsed() == 1
    m.command("play")
    now[0] = 5000
    assert "state: stop" in m.command("status") and m.command("currentsong") == []


@pytest.mark.parametrize("line", ["nonsense", "setvol 101", "setvol x", "play 9", 'add "no such"', 'add "open', "next 1 2"])
def test_mpd_refuses(line):
    with pytest.raises(MpdError):
        PretendMpd().command(line)


def test_switching_on_waits_for_a_slow_computer(tmp_path, monkeypatch):
    """The knob is held until GPIO24 has taken over, however long the card takes to get ready."""
    import asyncio
    import time

    from shuffy_emulator import device, firmware, paths
    for name, value in {"HOME": tmp_path, "FIRMWARE": tmp_path / "firmware", "CARD": tmp_path / "card", "RUN": tmp_path / "run"}.items():
        monkeypatch.setattr(paths, name, value)
    monkeypatch.setattr(device, "prepare_card", lambda: time.sleep(0.6))

    async def on():
        d = device.Device()
        d.version = firmware.install(str(Path(__file__).resolve().parents[2] / "software"))
        monkeypatch.setattr(d, "_start_linux", lambda root: asyncio.sleep(60))
        await d.switch_on()
        assert d.board.powered and "--- power off" not in d.log, list(d.log)
        d.board.set_battery(False)
    asyncio.run(on())


def test_a_dial_that_nobody_reads_does_not_stop_the_others(monkeypatch):
    """Shuffy opens the dial once just for its name, and never reads that one. After some 250 steps, knob and button were dead."""
    import importlib.util
    import sys
    import threading
    from types import SimpleNamespace

    from shuffy_emulator import paths
    link = SimpleNamespace(link=SimpleNamespace(encoder=True, on_turn=[]))
    monkeypatch.setitem(sys.modules, "link", link)
    spec = importlib.util.spec_from_file_location("pretend_evdev", paths.PACKAGE / "guest" / "pi" / "evdev.py")
    evdev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(evdev)
    only_the_name, dial = evdev.InputDevice(evdev.PATH), evdev.InputDevice(evdev.PATH)
    seen = []

    def turn():
        for _ in range(3000):
            for fn in link.link.on_turn:
                fn(-1)
            seen.extend(e.value for e in dial.read() if e.type == evdev.ecodes.EV_REL)
    turning = threading.Thread(target=turn, daemon=True)
    turning.start()
    turning.join(10)
    assert not turning.is_alive() and seen == [-1] * 3000
    assert dial.read_one() is None and len(list(only_the_name.read())) == evdev.KEPT
    with pytest.raises(BlockingIOError):
        only_the_name.read()
    dial.close()
    only_the_name.close()
