"""As slow and with as little memory as a Pi Zero 2 W."""

import asyncio
import subprocess
import sys
import time

import pytest

from shuffy_emulator import device, paths
from shuffy_emulator.device import MEMORY_MB
from shuffy_emulator.guest.layer import pi_pace
from test_device import SOFTWARE, bad, emu, log, until  # noqa: F401

LAYER = paths.PACKAGE / "guest" / "layer"


class Clock:
    """A computer that computes and sleeps exactly as told: no other program is in the way."""
    now = cpu = late = step = 0.0

    def __init__(self, monkeypatch):
        monkeypatch.setattr(pi_pace, "time", self)
        monkeypatch.setattr(pi_pace, "_meters", lambda: (lambda: self.cpu * 1000, None, None, self.hold, None))
        self.pace = pi_pace.Pace(100)       # 1000 units a second here and 100 on the Pi: ten times slower
        self.perf_counter = lambda: self.now
        self.process_time = lambda: self.cpu // self.step * self.step if self.step else self.cpu      # Windows counts in steps

    def hold(self, seconds):
        self.now += seconds + self.late

    def compute(self, seconds):
        """How long it takes altogether."""
        start = self.now
        self.now += seconds
        self.cpu += seconds
        self.pace.settle()
        return self.now - start


def test_waiting_makes_up_for_the_speed(monkeypatch):
    clock = Clock(monkeypatch)
    assert clock.compute(0.02) == pytest.approx(0.2) and clock.compute(1) == pytest.approx(10)
    clock.now += 5      # sleeping is not computing
    assert clock.compute(0) == 0
    clock.late = 0.1    # woken late: that is not given back, or the next piece of work would be free
    assert clock.compute(0.01) == pytest.approx(0.2, abs=0.003)
    assert clock.compute(0.01) == pytest.approx(0.2, abs=0.003)
    clock.late = 0
    assert sum(clock.compute(0.0001) for _ in range(1000)) == pytest.approx(1, abs=0.003)       # little by little


def test_looking_is_no_work_and_makes_none_free(monkeypatch):
    clock = Clock(monkeypatch)
    assert clock.compute(0.5) == pytest.approx(5)       # starting Python, before the first look
    for _ in range(100):
        clock.pace._own += 0.0003 * 1000                # the thread that looks has used this
        assert clock.compute(0.0003) == pytest.approx(0.0003)
        clock.pace._own += 0.0003 * 1000
        assert clock.compute(0.0033) == pytest.approx(0.03, abs=0.004)


def test_who_waits_for_the_lock_does_not_ask_all_the_time(monkeypatch):
    """Else asking counts as work on Linux, and makes the next wait longer: 20 times as slow as a Pi was seen."""
    clock, asks = Clock(monkeypatch), []
    before = sys.getswitchinterval()
    monkeypatch.setattr(clock.pace, "_hold", lambda s: (asks.append(sys.getswitchinterval()), clock.hold(s)))
    try:
        clock.compute(0.05)
        assert asks == [1] and sys.getswitchinterval() == pytest.approx(pi_pace.SWITCH_S)
    finally:
        sys.setswitchinterval(before)


def test_a_clock_with_steps_makes_no_work_free(monkeypatch):
    clock = Clock(monkeypatch)
    clock.step = 0.0156
    assert 2.98 < sum(clock.compute(0.001) for _ in range(300)) < 3.6


@pytest.mark.parametrize("counter", [True, False] if sys.platform == "darwin" else [True])
def test_never_earlier_than_a_pi(counter, monkeypatch):
    """What leaves a program is not early: when settle() returns, what the meter has counted was waited for.
    Only roughly: the looks are counted as well, and how much depends on the computer. The exact tests are those with Clock."""
    if not counter:
        monkeypatch.setenv("SHUFFY_EMU_NO_COUNTER", "1")
    code = f"""if True:
        import sys, time
        sys.path.insert(0, {str(LAYER)!r})
        import pi_pace
        second = pi_pace.measure()
        pace = pi_pace.slow_down(second)
        for rounds in (2000, 2000, 2000, 2000, 2000, 12000):
            time.sleep(0.1)
            pace.settle()
            start, before = time.perf_counter(), pace._used
            pi_pace.work(rounds)
            pace.settle()
            print(time.perf_counter() - start, (pace._used - before) / second, rounds / pi_pace.PI)
        held, hold = [0], pace._hold
        def watched(seconds):
            start = time.perf_counter()
            hold(seconds)
            held[0] += time.perf_counter() - start
        pace._hold = watched
        for _ in range(3):
            used, held[0] = time.process_time(), 0
            time.sleep(0.7)
            print((time.process_time() - used) / 0.7, held[0] / 0.7)"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60).stdout
    print(out)
    lines = [list(map(float, line.split())) for line in out.splitlines()]
    for took, counted, _ in lines[:6]:
        assert took > counted * 0.7 - 0.02
    assert 0.4 < min(counted / wanted for _, counted, wanted in lines[:6]) < 10     # the unit is right
    assert min(cost for cost, _ in lines[6:]) < 0.1     # an idle program costs next to nothing,
    assert min(held for _, held in lines[6:]) < 0.3     # and is not held up for being looked at


def test_a_meter_that_stands_still_ends(monkeypatch):
    monkeypatch.setattr(pi_pace, "_meters", lambda: (lambda: 0, None, None, None, None))
    start = time.perf_counter()
    assert pi_pace.measure() == 0 and time.perf_counter() - start < 10


def test_speed_is_chosen_and_kept(emu, tmp_path):
    emu.ask("load", source=bad(tmp_path, """if True:
        import threading, time
        print("slow:", "pi-pace" in [t.name for t in threading.enumerate()], flush=True)
        time.sleep(600)"""))

    def slow():
        before = log(emu).count("slow:")
        emu.ask("on")
        return until(lambda: [line for line in log(emu).splitlines() if line.startswith("slow:")][before:])[0]
    emu.ask("speed", pi=False)
    assert slow() == "slow: False"
    assert emu.ask("status")["pi_speed"] is False and emu.ask("status")["memory"] is None
    emu.ask("speed", pi=True)
    assert slow() == "slow: True"
    assert emu.ask("status")["pi_speed"] is True and (paths.HOME / "speed").read_text() == "pi"
    until(lambda: 3 < emu.ask("status")["memory"] < 60)


@pytest.mark.parametrize("exact, chosen, pi", [(True, None, True), (False, None, False), (False, "pi", True), (True, "full", False)])
def test_first_speed(monkeypatch, tmp_path, exact, chosen, pi):
    """Pi speed, but not where it would make the dial seem broken. What somebody has chosen counts."""
    monkeypatch.delenv("SHUFFY_EMU_SPEED", raising=False)
    monkeypatch.setattr(paths, "HOME", tmp_path)
    monkeypatch.setattr(pi_pace, "exact", lambda: exact)
    if chosen:
        (tmp_path / "speed").write_text(chosen)
    shuffy = device.Device()
    said = []
    shuffy.say = said.append
    shuffy._first_speed()
    assert shuffy.pi_speed is pi and shuffy.status()["pi_exact"] is exact and len(said) == (not exact)


def test_memory_runs_out(emu, tmp_path):
    """The biggest program ends, here one that the firmware has started. The firmware itself stays."""
    hog = "import time; x = []\nwhile True: x.append(bytes(range(256)) * 40000); time.sleep(0.03)"
    emu.ask("load", source=bad(tmp_path, f"""if True:
        import subprocess, sys, time
        code = subprocess.run([sys.executable, "-c", {hog!r}]).returncode
        print("the hog has ended:", code != 0, flush=True)
        time.sleep(600)"""))
    emu.ask("speed", pi=True)
    emu.ask("on")
    until(lambda: "the hog has ended: True" in log(emu), 60)
    assert f"a Pi has about {MEMORY_MB} MB" in log(emu)
    until(lambda: emu.ask("status")["memory"] < 60)
    assert emu.ask("status")["state"] == "running" and emu.ask("status")["starts"] == 1


def test_full_speed_when_the_computer_does_not_tell(monkeypatch):
    monkeypatch.setattr(pi_pace, "measure", lambda: 0)
    shuffy = device.Device()
    said = []
    shuffy.say = said.append
    assert asyncio.run(shuffy._slow()) == 0 and not shuffy.pi_speed and "full speed" in said[0]
    assert asyncio.run(shuffy._slow()) == 0 and len(said) == 1
