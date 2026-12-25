"""The `emu` command as an agent uses it, and the dial in the window."""

import os
import subprocess
import sys
import re
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]


@pytest.fixture
def emu(tmp_path):
    env = {**os.environ, "SHUFFY_EMU_HOME": str(tmp_path / "home"), "PYTHONPATH": str(HERE), "PYTHONUTF8": "1"}

    def run(*words, code=0):
        done = subprocess.run([sys.executable, "-m", "shuffy_emulator", *words], env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        assert done.returncode == code, done.stdout + done.stderr
        return (done.stdout + done.stderr).strip()

    yield run
    print("the emulator's log:\n" + run("log", "100"))     # pytest shows it when a test fails
    run("stop")


def test_a_session(emu, tmp_path):
    emu("boot", "player")       # the firmware of this repository, without asking for it
    assert "music play" in emu("do", "on,", "wait,", "status")
    volume = lambda: int(re.search(r" at (\d+)", emu("status"))[1])
    before = volume()
    emu("do", "turn 10, wait")
    assert volume() > before
    # today's player looks at the button once per loop: on a busy test machine it misses short clicks and acts late
    emu("hold", "0.6")
    end = time.monotonic() + 15
    while "music pause" not in emu("status"):
        assert time.monotonic() < end, "the press did nothing"
    shot = tmp_path / "a.png"
    assert emu("shot", str(shot)) == str(shot) and shot.read_bytes().startswith(b"\x89PNG")
    assert "boot: mode=player" in emu("log", "3")
    assert emu("versions").startswith("* shuffy-")
    emu("battery", "out")
    assert emu("see") == "(dark; off)"


def test_mistakes(emu):
    assert "unknown step" in emu("dance", code=2)
    assert "number" in emu("turn", "x", code=2)
    assert "wrong number of words" in emu("turn", code=2)
    assert "did not appear" in emu("do", 'wait "Nothing like this" 0.2, click', code=1)
    assert "does not exist" in emu("load", "/no/such/folder", code=1)


def test_dial(tmp_path):
    code = """
import os, sys, time
os.environ["SDL_VIDEODRIVER"] = "dummy"
import pygame
from shuffy_emulator import cli, window
c, _ = cli.ready(); c.ask("on"); w = window.Window(); w.list_area = pygame.Rect(0, 0, 0, 0)
def seen(p): r = w.shown(); return p * (r.width / window.SIZE[0]) + pygame.Vector2(r.topleft)      # where it is in the window
knob, case = seen(window.KNOB), seen(window.at(20, 40))
place = [knob]; pygame.mouse.get_pos = lambda: tuple(map(int, place[0]))
sent = []; w.commands.send = lambda op, **k: sent.append((op, *k.values()))
def do(kind, **k): w.handle(pygame.event.Event(kind, **k))
def wheel(y, x=0.0): do(pygame.MOUSEWHEEL, precise_x=x, precise_y=y)
wheel(-1.0); wheel(2.0); wheel(0.0, 1.0)
assert sent == [("turn", 1), ("turn", -2), ("turn", 1)], sent
sent.clear(); [wheel(-0.5) for _ in range(6)]
assert sent == [("turn", 1)], sent
sent.clear(); place[0] = case; wheel(-1.0); assert not sent
do(pygame.MOUSEBUTTONDOWN, button=1, pos=case); assert not sent
do(pygame.MOUSEBUTTONDOWN, button=1, pos=knob); do(pygame.MOUSEBUTTONUP, button=1, pos=(0, 0))
do(pygame.MOUSEBUTTONDOWN, button=3, pos=knob)
do(pygame.MOUSEBUTTONDOWN, button=1, pos=knob); do(pygame.WINDOWFOCUSLOST)
assert sent == [("knob", True), ("knob", False)] * 2, sent
for size in ((915, 742), (600, 700), (1500, 800)):      # the dial is where it is drawn, at every size
    pygame.display.set_mode(size, pygame.RESIZABLE); w.draw(); spot = seen(window.KNOB); r = w.shown()
    color = pygame.display.get_surface().get_at((round(spot.x), round(spot.y)))
    assert all(abs(a - b) < 8 for a, b in zip(color[:3], window.KNOB_C)), (size, color)     # scaling changes it a little
    assert pygame.Rect((0, 0), size).contains(r) and (r.width, r.height)[size[0] > size[1] * 915 / 742] in size, (size, r)
    sent.clear(); w.part = w.trackpad_until = 0.0; place[0] = spot; wheel(-1.0); place[0] = pygame.Vector2(r.topleft) + (5, 5); wheel(-1.0)
    assert sent == [("turn", 1)], (size, sent)
print("fine")
"""
    env = {**os.environ, "SHUFFY_EMU_HOME": str(tmp_path / "home"), "PYTHONPATH": str(HERE)}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    subprocess.run([sys.executable, "-m", "shuffy_emulator", "stop"], env=env, timeout=60)
    assert done.stdout.strip().endswith("fine"), done.stderr
