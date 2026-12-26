"""Timer, the kitchen timer in the app list (catalog/apps/timer)."""

import importlib.util
import json
import time
from pathlib import Path

import pytest

from shuffy.manifest import load_manifest

APP = Path(__file__).resolve().parents[3] / "catalog" / "apps" / "timer"
ID = "io.github.cjbrandi.timer"
spec = importlib.util.spec_from_file_location("timer_rules", APP / "rules.py")
rules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)


def test_turning_sets_the_time():
    t = rules.Timer()
    assert rules.clock(t.length) == "5:00"
    t.turn(1)
    assert rules.clock(t.length) == "5:30"
    t.turn(-100)
    assert rules.clock(t.length) == "0:30"
    t.turn(19)
    assert rules.clock(t.length) == "10:00"
    t.turn(1)
    assert rules.clock(t.length) == "11:00"
    t.turn(-1)
    assert rules.clock(t.length) == "10:00"
    t.turn(1000)
    assert rules.clock(t.length) == "180:00"


def test_count_down_pause_and_done():
    t = rules.Timer()
    t.click(now=100)
    assert t.state == "running" and t.left(now=160) == 240
    t.turn(3)                           # no change while it runs
    assert t.length == 300
    t.click(now=160)
    assert t.state == "paused" and t.left(now=999) == 240
    t.click(now=200)
    assert t.state == "running" and t.left(now=250) == 190
    t.update(now=439.9)
    assert t.state == "running"
    t.update(now=440)
    assert t.state == "done" and t.left(now=500) == 0
    t.click(now=500)
    assert t.state == "set" and t.length == 300


def test_holding_never_stops_a_running_timer():
    t = rules.Timer()
    assert t.back() is False            # leaves the app
    t.click(now=0)
    assert t.back() is False and t.state == "running"
    t.click(now=10)
    assert t.back() is True and t.state == "set"        # cancels a paused one


def test_shown_time_is_rounded_up():
    assert [rules.clock(s) for s in (0, 0.1, 59.2, 61, 3600)] == ["0:00", "0:01", "1:00", "1:01", "60:00"]


@pytest.mark.parametrize("away, state, left", [(60, "running", 240), (300, "done", 0), (900, "done", 0),
                                               (90000, "set", 0), (-7200, "running", 300)])
def test_it_goes_on_while_the_app_is_closed(away, state, left):
    t = rules.Timer()
    t.click(now=50)
    saved = json.loads(json.dumps(t.save(now=50, wall=1_000_000)))
    again = rules.Timer.load(saved, now=7, wall=1_000_000 + away)
    assert again.state == state
    if state == "running":
        assert again.left(now=7) == left


def test_a_paused_timer_and_the_time_are_kept():
    t = rules.Timer()
    t.turn(4)
    t.click(now=0)
    t.click(now=20)
    again = rules.Timer.load(t.save(now=20, wall=5), now=0, wall=99999)
    assert (again.state, again.length, again.left(now=1234)) == ("paused", 420, 400)


@pytest.mark.parametrize("damaged", [None, 5, [], {}, {"length": "x"}, {"length": -4},
                                     {"length": 300, "state": "running"}, {"length": 300, "state": "paused", "left": "no"}])
def test_a_damaged_file_does_no_harm(damaged):
    t = rules.Timer.load(damaged, now=0, wall=0)
    assert t.state == "set" and 30 <= t.length <= 180 * 60


def start(rig):
    r = rig(load_manifest(APP))
    r.core.launch(ID)
    r.until(lambda: r.core._greeted)
    return r


def test_it_runs_leaves_and_comes_back(rig, tmp_path):
    from helpers import on_screen
    r = start(rig)
    r.until(lambda: on_screen(r.shown[-1], "turn, then click"))
    r.controls.push("move", -100)
    r.controls.push("select")
    r.until(lambda: on_screen(r.shown[-1], "click: pause"))
    r.controls.push("back")             # leaves, the timer goes on
    r.until(lambda: not r.runner.running())
    saved = json.loads((tmp_path / "data" / ID / "timer.json").read_text())
    assert saved["state"] == "running" and 0 < saved["end"] - time.time() <= 30
    r.core.launch(ID)
    r.until(lambda: on_screen(r.shown[-1], "click: pause"))


def test_time_is_up(rig, tmp_path):
    from helpers import on_screen
    folder = tmp_path / "data" / ID
    folder.mkdir(parents=True)
    (folder / "timer.json").write_text(json.dumps({"length": 30, "state": "running", "end": time.time() + 1.5}))
    r = start(rig)
    r.until(lambda: on_screen(r.shown[-1], "click: pause"))
    seen = set()

    def flashed():
        seen.add(r.shown[-1][0])        # the corner: lit and dark in turn
        return seen >= {0, 255}
    r.until(flashed, seconds=6)
    r.controls.push("select")
    r.until(lambda: on_screen(r.shown[-1], "turn, then click"))
