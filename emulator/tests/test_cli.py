"""The `emu` command as an agent uses it, and the dial in the window."""

import os
import subprocess
import sys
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
    assert "music play" in emu("do", "on,", "wait,", "status")      # the firmware of this repository, without asking
    before = int(emu("status").rsplit(" at ")[1])
    emu("do", "turn 10, wait")
    assert int(emu("status").rsplit(" at ")[1]) > before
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
place = [window.KNOB]; pygame.mouse.get_pos = lambda: tuple(map(int, place[0]))
sent = []; w.commands.send = lambda op, **k: sent.append((op, *k.values()))
def do(kind, **k): w.handle(pygame.event.Event(kind, **k))
def wheel(y, x=0.0): do(pygame.MOUSEWHEEL, precise_x=x, precise_y=y)
wheel(-1.0); wheel(2.0); wheel(0.0, 1.0)
assert sent == [("turn", 1), ("turn", -2), ("turn", 1)], sent
sent.clear(); [wheel(-0.5) for _ in range(6)]
assert sent == [("turn", 1)], sent
sent.clear(); place[0] = window.at(20, 40); wheel(-1.0); assert not sent
do(pygame.MOUSEBUTTONDOWN, button=1, pos=window.at(20, 40)); assert not sent
do(pygame.MOUSEBUTTONDOWN, button=1, pos=window.KNOB); do(pygame.MOUSEBUTTONUP, button=1, pos=(0, 0))
do(pygame.MOUSEBUTTONDOWN, button=3, pos=window.KNOB)
do(pygame.MOUSEBUTTONDOWN, button=1, pos=window.KNOB); do(pygame.WINDOWFOCUSLOST)
assert sent == [("knob", True), ("knob", False)] * 2, sent
w.draw(); print("fine")
"""
    env = {**os.environ, "SHUFFY_EMU_HOME": str(tmp_path / "home"), "PYTHONPATH": str(HERE)}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    subprocess.run([sys.executable, "-m", "shuffy_emulator", "stop"], env=env, timeout=60)
    assert done.stdout.strip().endswith("fine"), done.stderr
