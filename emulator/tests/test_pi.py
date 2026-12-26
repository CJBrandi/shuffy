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


@pytest.mark.parametrize("counter", [True, False] if sys.platform == "darwin" else [True])
def test_work_takes_as_long_as_on_a_pi(counter, monkeypatch):
    """And what leaves the program is not early: each burst has been waited for when settle() returns."""
    if not counter:
        monkeypatch.setenv("SHUFFY_EMU_NO_COUNTER", "1")
    code = f"""if True:
        import sys, time
        sys.path.insert(0, {str(LAYER)!r})
        import pi_pace
        pace = pi_pace.slow_down(pi_pace.measure())
        pace.settle()
        for rounds in (2000, 2000, 2000, 2000, 2000, 20000):
            time.sleep(0.1)
            start = time.perf_counter()
            pi_pace.work(rounds)
            pace.settle()
            print((time.perf_counter() - start) / (rounds / pi_pace.PI))
        used = time.process_time()
        time.sleep(1)
        print(time.process_time() - used)"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60).stdout
    *times, idle = map(float, out.split())
    print(times, idle)
    assert 0.8 < sorted(times[:5])[2] < 4 and 0.8 < times[5] < 4       # a busy test machine only makes it longer
    assert idle < 0.05


def test_a_meter_that_stands_still_ends(monkeypatch):
    monkeypatch.setattr(pi_pace, "_meters", lambda: (lambda: 0, None, None, None))
    start = time.perf_counter()
    assert pi_pace.measure() == 0 and time.perf_counter() - start < 10


def test_speed_is_chosen_and_kept(emu, tmp_path):
    emu.ask("load", source=bad(tmp_path, f"""if True:
        import sys, time
        sys.path.insert(0, {str(LAYER)!r})
        import pi_pace
        start = time.perf_counter()
        pi_pace.work(20000)
        time.sleep(0.1)
        print("took", time.perf_counter() - start)
        time.sleep(600)"""))

    def took():
        emu.ask("on")
        return float(until(lambda: [line for line in log(emu).splitlines() if line.startswith("took")][len(seen):])[0].split()[1])
    seen = []
    emu.ask("speed", pi=False)
    seen.append(took())
    assert emu.ask("status")["pi_speed"] is False and emu.ask("status")["memory"] is None
    emu.ask("speed", pi=True)
    seen.append(took())
    assert seen[1] > 20000 / pi_pace.PI * 0.8 and seen[1] > seen[0]
    assert (paths.HOME / "speed").read_text() == "pi"
    until(lambda: 3 < emu.ask("status")["memory"] < 60)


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
