import math
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "apps" / "breakout"
sys.path.insert(0, str(APP))
from game import BALL, HEIGHT, PADDLE_W, PADDLE_Y, TOP, WIDTH, Game  # noqa: E402

from shuffy.manifest import load_manifest  # noqa: E402


def follow(game, offset=0.0):
    """A player who always gets there. offset: where the ball meets the paddle, -1 to 1."""
    game.paddle_x = max(0, min(WIDTH - PADDLE_W, game.ball[0] - PADDLE_W / 2 - offset * PADDLE_W / 2))


def test_paddle_stays_on_screen():
    g = Game()
    g.move(1000)
    assert g.paddle_x == WIDTH - PADDLE_W
    g.move(-1000)
    assert g.paddle_x == 0


def test_starts_ready_with_the_ball_on_the_paddle():
    g = Game()
    assert (g.state, g.lives, g.score, g.level, len(g.bricks)) == ("ready", 3, 0, 1, 32)
    before = g.ball
    g.move(3)
    g.update(1.0)
    assert g.ball[0] > before[0] and g.ball[1] == before[1] and g.state == "ready"
    g.launch()
    g.update(0.1)
    assert g.state == "playing" and g.ball[1] < before[1]


@pytest.mark.parametrize("dt", [0.25, 1 / 30])
def test_ball_never_leaves_during_ten_minutes(dt):
    g, highest = Game(), 1
    for i in range(int(600 / dt)):
        if g.state != "playing":
            g.launch()
        follow(g, offset=math.sin(i / 50))
        g.update(dt)
        x, y = g.ball
        assert 0 <= x <= WIDTH - BALL and TOP <= y <= HEIGHT
        highest = max(highest, g.level)
    if dt < 0.1:                                # at 0.25 the player reacts too slowly to win
        assert highest > 1


def test_brick_gives_ten_points_and_bounces():
    g = Game()
    g.launch()
    while g.score == 0:
        g.update(1 / 60)
    assert g.score == 10 and len(g.bricks) == 31
    y = g.ball[1]
    g.update(0.1)
    assert g.ball[1] > y                        # on its way down


def test_missing_costs_a_life_then_game_over():
    g = Game()
    for lives in (2, 1, 0):
        g.launch()
        while g.state == "playing":
            g.paddle_x = 0 if g.ball[0] > WIDTH / 2 else WIDTH - PADDLE_W
            g.update(1 / 30)
        assert g.lives == lives
    assert g.state == "over"
    g.launch()
    assert (g.state, g.lives, g.score, g.level, len(g.bricks)) == ("ready", 3, 0, 1, 32)


def test_new_level_is_faster():
    g = Game()
    g.launch()
    slow = g.speed
    g.bricks = {next(iter(g.bricks))}
    for i in range(20000):
        if g.level == 2:
            break
        follow(g, offset=math.sin(i / 7))
        g.update(1 / 60)
    assert g.level == 2 and g.speed > slow and len(g.bricks) == 32 and g.state == "ready" and g.lives == 3


def test_edge_of_the_paddle_sends_the_ball_sideways():
    def after_bounce(offset):
        g = Game()
        g.launch()
        g.bricks = {(0, 0)}
        while g.velocity[1] < 0 or g.ball[1] < PADDLE_Y - 12:
            g.update(1 / 60)
        while g.velocity[1] > 0:
            follow(g, offset)
            g.update(1 / 60)
        return g.velocity[0]
    assert after_bounce(-0.8) < after_bounce(0.0) < after_bounce(0.8)


def test_ball_always_comes_back():
    """Never more than 20 seconds of play without touching the paddle, whatever is still standing."""
    g = Game()
    g.launch()
    alone = 0.0
    for i in range(60 * 600):
        if g.state != "playing":
            g.launch()
            alone = 0.0
        follow(g, offset=((i * 7919) % 200 - 100) / 100)
        up_before = g.velocity[1] < 0
        g.update(1 / 60)
        alone = 0.0 if g.velocity[1] < 0 and not up_before and g.ball[1] > PADDLE_Y - 10 else alone + 1 / 60
        assert alone < 20


@pytest.mark.parametrize("saved_before", [None, 5000])
def test_best_score_is_kept(rig, tmp_path, saved_before):
    saved = tmp_path / "data" / "shuffy.breakout" / "best.json"
    if saved_before:
        saved.parent.mkdir(parents=True)
        saved.write_text(str(saved_before))
    r = rig(load_manifest(APP))
    r.core.launch("shuffy.breakout")
    r.until(lambda: r.core._greeted)
    for i in range(3):                          # lose all three balls
        r.controls.push("select")
        r.run_for(0.1)
        r.until(lambda: r.runner.log().count("ball lost") == i + 1, seconds=25)
    r.until(saved.exists)
    r.controls.push("home")
    r.until(lambda: not r.runner.running())
    best = int(saved.read_text())
    assert best == 5000 if saved_before else 0 < best < 330


def test_best_score_is_kept_when_leaving_in_the_middle(rig, tmp_path):
    r = rig(load_manifest(APP))
    r.core.launch("shuffy.breakout")
    r.until(lambda: r.core._greeted)
    r.controls.push("select")
    r.run_for(1.2)                              # the first brick falls after less than a second
    r.controls.push("home")
    r.until(lambda: not r.runner.running())
    assert int((tmp_path / "data" / "shuffy.breakout" / "best.json").read_text()) > 0
