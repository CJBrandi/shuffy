"""Today's real firmware, and small bad ones, in a real device process."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from shuffy_emulator import client, firmware, paths
from shuffy_emulator.oled import DARK

SOFTWARE = Path(__file__).resolve().parents[2] / "software"


@pytest.fixture(params=["plain", "layer"] if sys.platform != "win32" else ["layer"])
def emu(monkeypatch, request):
    # not in tmp_path: a Mac allows 103 letters for the path of a socket, and that one is long
    home = Path(tempfile.mkdtemp(prefix="emu")).resolve()
    monkeypatch.setenv("SHUFFY_EMU_HOME", str(home))
    if request.param == "layer":
        monkeypatch.setenv("SHUFFY_EMU_LAYER", "1")
    for name, value in {"HOME": home, "FIRMWARE": home / "firmware", "CARD": home / "card", "RUN": home / "run", "FLAGS": home / "flags",
                        "DEVICE": home / "device.json", "LOG": home / "log.txt"}.items():
        monkeypatch.setattr(paths, name, value)
    client.start()
    c = client.Client()
    yield c
    print("the emulator's log:\n" + log(c))        # pytest shows it when a test fails
    c.ask("stop")
    c.close()
    until(lambda: not paths.DEVICE.exists())
    shutil.rmtree(home, ignore_errors=True)


def until(condition, seconds=20.0):
    end = time.monotonic() + seconds
    while not (value := condition()):
        assert time.monotonic() < end, "timed out"
        time.sleep(0.03)
    return value


def log(c):
    return "\n".join(c.ask("log", lines=1000)["lines"])


def bad(tmp_path, code, unit=""):
    """Today's firmware with another program in it, and no Shuffy OS to start instead. MPD runs from the start."""
    folder = tmp_path / "bad"
    shutil.copytree(SOFTWARE, folder, ignore=shutil.ignore_patterns("__pycache__", ".venv", "tests", "core"))
    (folder / "shuffy" / "app.py").write_text(code)
    file = folder / firmware.UNIT
    file.write_text(file.read_text().replace(f"-m {firmware.OS}", f"-m {firmware.PLAYER}").replace("[Unit]", "[Unit]\nWants=mpd.service", 1) + unit)
    return str(folder)


def alive(pid):
    if sys.platform == "win32":
        return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    try:
        os.kill(pid, 0)
        return "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    except ProcessLookupError:
        return False


def test_todays_player_from_power_on_to_power_off(emu):
    emu.ask("load", source=str(SOFTWARE))
    emu.ask("boot", player=True)
    assert emu.ask("status")["state"] == "off" and emu.picture()[1] == DARK
    emu.ask("on")
    until(lambda: emu.ask("status")["music"] == "play")
    assert until(lambda: emu.picture()[1] != DARK)
    volume = emu.ask("status")["volume"]
    emu.ask("turn", steps=10)
    until(lambda: emu.ask("status")["volume"] > volume)
    emu.ask("knob", pressed=True)
    time.sleep(0.6)     # it looks at the button once per loop, and a busy test machine makes those long
    emu.ask("knob", pressed=False)
    until(lambda: emu.ask("status")["music"] == "pause")
    emu.ask("knob", pressed=True)
    until(lambda: emu.ask("status")["state"] == "halted")
    until(lambda: not emu.ask("status")["latch"])       # the shutdown hook has let go of GPIO24
    time.sleep(0.5)
    assert emu.ask("status")["state"] == "halted"       # the knob is still held, so still powered
    emu.ask("knob", pressed=False)
    until(lambda: emu.ask("status")["state"] == "off")
    # Git's shell on Windows takes the hook's own words away, so only its result is certain there
    assert "LATCH (GPIO24) driven low for poweroff" in log(emu) or "shutdown hook ended with code 0" in log(emu)
    assert "Traceback" not in log(emu)
    assert emu.picture()[1] == DARK


def test_knob_comes_up_when_its_holder_goes(emu):
    other = client.Client()
    other.ask("knob", pressed=True)
    assert emu.ask("status")["knob"]
    other.close()
    until(lambda: not emu.ask("status")["knob"])


def test_taking_the_latch_cuts_the_power(emu, tmp_path):
    emu.ask("load", source=bad(tmp_path, "import lgpio, time\nlgpio.gpio_claim_output(lgpio.gpiochip_open(0), 24, 0)\ntime.sleep(60)"))
    emu.ask("on")
    until(lambda: "GPIO24, which holds" in log(emu))
    until(lambda: emu.ask("status")["state"] == "off")


def test_battery_out_leaves_no_process(emu, tmp_path):
    code = ("import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)\n"
            "print('child', p.pid, flush=True)\ntime.sleep(600)")
    emu.ask("load", source=bad(tmp_path, code))
    emu.ask("on")
    until(lambda: "child " in log(emu))
    child = int(log(emu).split("child ")[1].split()[0])
    assert alive(child)
    emu.ask("battery", there=False)
    until(lambda: not alive(child))
    assert emu.ask("status")["state"] == "off"
    emu.ask("battery", there=True)
    assert emu.ask("status")["state"] == "off"


def test_crash_is_started_again(emu, tmp_path):
    emu.ask("load", source=bad(tmp_path, "raise SystemExit(3)"))
    emu.ask("on")
    until(lambda: emu.ask("status")["starts"] >= 2)
    assert "ended (code 3)" in log(emu)


def test_frozen_firmware_meets_the_watchdog(emu, tmp_path):
    code = "import time\nfrom shuffy.sdnotify import notify\nnotify('READY=1')\ntime.sleep(600)"
    emu.ask("load", source=bad(tmp_path, code, "\n[Service]\nWatchdogSec=1\n"))
    emu.ask("on")
    until(lambda: emu.ask("status")["starts"] >= 2)
    assert "watchdog" in log(emu)


def test_broken_firmware_leaves_the_old_one(emu, tmp_path):
    name = emu.ask("load", source=str(SOFTWARE))["firmware"]
    (tmp_path / "empty").mkdir()
    with pytest.raises(client.EmulatorError, match="no firmware"):
        emu.ask("load", source=str(tmp_path / "empty"))
    assert emu.ask("status")["firmware"] == name


def test_strangers_are_ignored(emu):
    import json
    import socket
    port = json.loads(paths.DEVICE.read_text())["port"]
    for first in (b"GET / HTTP/1.1\r\n\r\n", b'{"op":"stop"}\n', b'{"op":"stop","token":"x"}\n', b"[]\n"):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(first)
            assert s.recv(100) == b""
    assert emu.ask("status")


def test_nonsense_gets_an_answer(emu):
    for op, more in (("nope", {}), ("knob", {}), ("turn", {"steps": "x"}), ("use", {"name": "zzz"}), ("load", {"source": "/none"})):
        with pytest.raises(client.EmulatorError):
            emu.ask(op, **more)
    assert emu.ask("status")


def test_switch_chatters_and_debounce_helps(emu, tmp_path):
    code = """
import lgpio, sys, time
h = lgpio.gpiochip_open(0)
lgpio.gpio_claim_alert(h, 23, lgpio.BOTH_EDGES, lgpio.SET_PULL_NONE)
if DEBOUNCE: lgpio.gpio_set_debounce_micros(h, 23, 20000)
c = lgpio.callback(h, 23, lgpio.BOTH_EDGES, lambda chip, gpio, level, tick: print("edge", level, flush=True))
print("ready", flush=True)
time.sleep(600)
"""
    for debounce, edges in ((False, "101010"), (True, "10")):       # pressed: 1 0 1, released: 0 1 0
        folder = tmp_path / str(debounce)
        emu.ask("load", source=bad(folder, code.replace("DEBOUNCE", str(debounce))))
        emu.ask("on")
        until(lambda: "ready" in log(emu).split("--- power on")[-1])
        time.sleep(0.2)
        emu.ask("knob", pressed=True)
        time.sleep(0.15)
        emu.ask("knob", pressed=False)
        time.sleep(0.3)
        told = log(emu).split("--- power on")[-1]
        assert "".join(line[-1] for line in told.splitlines() if line.startswith("edge")) == edges
