"""Moonguard, the game in the app list (catalog/apps/moonguard)."""

import importlib.util
import random
from pathlib import Path

import pytest

from shuffy.manifest import load_manifest

APP = Path(__file__).resolve().parents[3] / "catalog" / "apps" / "moonguard"
ID = "io.github.cjbrandi.moonguard"
# loaded by its path: several apps have a module with the same name
spec = importlib.util.spec_from_file_location("moonguard_rules", APP / "rules.py")
rules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)


def game(seed=1):
    return rules.Game(random.Random(seed))


def play(g, seconds, player=lambda g: None, dt=1 / 30):
    for _ in range(int(seconds / dt)):
        player(g)
        g.update(dt)


def guard(g):
    """A player who turns one step at a time, towards the rock that arrives next."""
    coming = [r for r in g.rocks if r.distance > rules.ORBIT]
    if coming:
        difference = rules.apart(min(coming, key=lambda r: r.distance).angle, g.moon)
        if abs(difference) > rules.STEP / 2:
            g.move(1 if difference > 0 else -1)


def test_the_moon_goes_round():
    g = game()
    start = g.moon
    g.move(1)
    assert g.moon == (start + rules.STEP) % 360
    g.move(-2)
    assert g.moon == (start - rules.STEP) % 360
    g.move(360 // rules.STEP)
    assert g.moon == (start - rules.STEP) % 360


def test_the_moon_starts_at_the_side_clear_of_the_words():
    g = game()
    assert g.moon in (0, 180)
    g.click()
    while g.state == "playing":
        g.moon = 90
        g.update(1 / 30)
    g.click()
    assert g.moon in (0, 180)


def test_nothing_happens_before_the_click():
    g = game()
    play(g, 10)
    assert (g.state, g.lives, g.score, g.rocks) == ("ready", 3, 0, [])


def test_the_first_rock_flies_at_the_moon():
    g = game()
    g.move(5)
    g.click()
    play(g, 3)
    assert g.score >= 1 and g.lives == 3


def test_a_missed_rock_costs_a_life_then_it_is_over():
    g = game()
    g.click()
    for lives in (2, 1, 0):
        while g.lives > lives:
            g.moon = (min(g.rocks, key=lambda r: r.distance).angle + 180) % 360 if g.rocks else g.moon
            g.update(1 / 30)
        assert g.lives == lives
    assert g.state == "over" and g.rocks == []
    g.click()
    assert (g.state, g.lives, g.score) == ("ready", 3, 0)


def test_a_click_pauses():
    g = game()
    g.click()
    play(g, 0.5)
    g.click()
    moon, rocks = g.moon, [(r.angle, r.distance) for r in g.rocks]
    g.move(3)
    play(g, 5)
    assert g.state == "paused" and (g.moon, [(r.angle, r.distance) for r in g.rocks]) == (moon, rocks)
    g.click()
    play(g, 0.1)
    assert g.state == "playing" and [(r.angle, r.distance) for r in g.rocks] != rocks


@pytest.mark.parametrize("seed", range(5))
def test_a_good_player_is_never_beaten_and_it_gets_harder(seed):
    g = game(seed)
    g.click()
    speed, gap = g.speed, g.gap
    play(g, 300, guard)
    assert g.lives == 3 and g.score > 100
    assert g.speed > speed and g.gap < gap


def test_a_slow_computer_misses_nothing():
    g = game()
    g.click()
    play(g, 5, guard, dt=0.25)
    assert g.score >= 2


def playing(rig):
    from helpers import on_screen
    r = rig(load_manifest(APP))
    r.core.launch(ID)
    r.until(lambda: on_screen(r.shown[-1], "Click to start"))
    r.controls.push("select")
    r.run_for(2.5)                      # the first rock hits the moon
    return r


def test_nothing_is_written_while_playing_and_the_best_is_kept_on_leaving(rig, tmp_path):
    from helpers import on_screen
    saved = tmp_path / "data" / ID / "best.json"
    r = playing(rig)
    assert not saved.exists()
    r.controls.push("home")
    r.until(lambda: not r.runner.running())
    assert int(saved.read_text()) >= 1
    r.core.launch(ID)
    r.until(lambda: on_screen(r.shown[-1], f"Best {saved.read_text()}"))


def test_the_best_is_kept_when_the_game_is_over(rig, tmp_path):
    from helpers import on_screen
    saved = tmp_path / "data" / ID / "best.json"
    r = playing(rig)
    r.until(lambda: on_screen(r.shown[-1], "Game over"), seconds=40)
    r.until(saved.exists)
    assert int(saved.read_text()) >= 1
