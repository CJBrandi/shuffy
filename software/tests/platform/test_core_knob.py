"""The knob, the splash and the menu together with the core. Time is pretend, apps are real."""

import pytest
from helpers import HELLO, RAW, Clock, write_app

from shuffy.core.controls import Input, KnobControls
from shuffy.core.menu import countdown, message, splash

SPLASH_S = 1.5
SAYS = HELLO + "say('up')\nfor m in messages():\n    say(m.get('name', m['type']))\n    if m['type'] == 'close': sys.exit(0)\n"
FROZEN = HELLO + "signal.signal(signal.SIGTERM, signal.SIG_IGN)\nsay('up')\nwhile True: pass\n"


@pytest.fixture
def knob_rig(rig):
    def make(*apps, **options):
        clock = Clock()
        r = rig(*apps, controls=KnobControls(False, clock.now), clock=clock, **options)
        r.clock = clock
        return r
    return make


def wait(r, seconds):
    """Let pretend time pass the way it does when the core wakes 20 times a second."""
    for _ in range(round(seconds / 0.05)):
        r.clock.now += 0.05
        r.core.step(0)


def hold(r, seconds):
    r.controls.button(True)
    r.core.step(0)
    wait(r, seconds)


def release(r):
    r.controls.button(False)
    r.core.step(0)


def turn(r, steps):
    r.controls.turned(steps)
    r.core.step(0)


def start(r, app_id="test.demo"):
    r.core.launch(app_id)
    r.until(r.said("up"))


# -- splash --------------------------------------------------------------------------

def test_splash_then_the_boot_app(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", RAW + "time.sleep(0.3)\nsend(type='hello', api=1)\nframe(0xAA)\ntime.sleep(60)\n"),
                 splash_s=SPLASH_S, boot="test.demo")
    wait(r, 1.4)
    assert r.shown == [splash()] and r.core.front is None
    wait(r, 0.2)
    assert r.core.front.id == "test.demo"
    r.until(lambda: len(r.shown) > 1)
    assert r.shown == [splash(), b"\xaa" * 1024]        # nothing in between


@pytest.mark.parametrize("boot", [None, "not.installed"])
def test_splash_then_the_menu(knob_rig, tmp_path, boot):
    r = knob_rig(write_app(tmp_path / "a", SAYS), splash_s=SPLASH_S, boot=boot)
    wait(r, 1.6)
    assert r.shown == [splash(), r.core.menu.draw()] and r.core.front is None


def test_boot_app_that_breaks_leads_to_the_menu(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", "raise SystemExit(1)"), splash_s=SPLASH_S, boot="test.demo")
    wait(r, 1.6)
    r.until(lambda: r.core.front is None)
    assert r.core.menu.notice == "Demo stopped" and r.shown[-1] == r.core.menu.draw()


def test_inputs_during_the_splash_do_nothing(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS), splash_s=SPLASH_S)
    turn(r, 1)
    hold(r, 0.1), release(r), hold(r, 0.7), release(r)
    assert r.shown == [splash()] and r.core.menu.chosen == 0 and r.core.front is None


def test_power_off_during_the_splash(knob_rig):
    r = knob_rig(splash_s=20.0)
    hold(r, 10.1)
    assert r.offs == [True] and r.shown == [splash(), message("Powering off")]


def test_launch_ends_the_splash(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS), splash_s=SPLASH_S)
    start(r)
    count = len(r.shown)
    wait(r, 2.0)
    assert r.core.front.id == "test.demo" and len(r.shown) == count


# -- back and home -------------------------------------------------------------------------

def test_back_reaches_the_app(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS))
    start(r)
    hold(r, 0.7), release(r)
    r.until(r.said("back"))
    assert r.core.front is not None


def test_back_leaves_an_app_that_has_not_connected(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", RAW + "say('up')\ntime.sleep(60)\n"))
    start(r)
    hold(r, 0.7)
    assert r.core.front is None and r.core.menu.notice == ""


def test_home_leaves_an_app_that_ignores_back(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", FROZEN))
    start(r)
    hold(r, 2.9)
    assert r.core.front is not None
    wait(r, 0.2)
    assert r.core.front is None and r.offs == []


def test_back_in_the_menu_changes_nothing(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS))
    before = r.shown[-1]
    hold(r, 2.0), release(r)
    assert r.shown[-1] == before and r.core.front is None and r.offs == []


# -- power -----------------------------------------------------------------------------------

def test_hold_on_the_power_tile_switches_off(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS))
    turn(r, 5)
    empty = r.shown[-1]
    hold(r, 2.9)
    assert r.offs == [] and r.shown[-1] != empty        # the bar
    wait(r, 0.2)
    assert r.offs == [True] and r.shown[-1] == message("Powering off")
    wait(r, 8)
    assert r.offs == [True]


def test_letting_go_of_the_power_tile_keeps_it_on(knob_rig):
    r = knob_rig()
    before = r.shown[-1]
    hold(r, 2.5), release(r)
    assert r.offs == [] and r.shown[-1] == before
    hold(r, 2.5), release(r)                            # two short holds are not one long one
    assert r.offs == []


def test_hold_from_an_app_does_not_switch_off_at_3_s(knob_rig, tmp_path):
    """Power was the last tile, and the hold that leaves the app goes on."""
    for i, code in enumerate((FROZEN, RAW + "say('up')\ntime.sleep(60)\n", SAYS + "    if m.get('name') == 'back': sys.exit(0)\n")):
        r = knob_rig(write_app(tmp_path / str(i), code))
        turn(r, 5)
        hold(r, 1.0), release(r)                        # armed once, and let go
        start(r)
        assert r.core.menu.on_power
        hold(r, 0.7)
        if i == 2:
            r.until(lambda: r.core.front is None)
        wait(r, 3.0)
        assert r.offs == [] and r.core.front is None
        release(r)


@pytest.mark.parametrize("code", [None, SAYS, FROZEN])
def test_10_s_switches_off_anywhere(knob_rig, tmp_path, code):
    r = knob_rig(write_app(tmp_path / "a", code or SAYS))
    if code:
        start(r)
    hold(r, 9.9)
    assert r.offs == []
    wait(r, 0.2)
    wait(r, 2.1)        # a frozen app has 2 s to end
    r.until(lambda: r.core.off)
    assert r.offs == [True] and not r.runner.running()


def test_countdown_and_release(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS))
    menu = r.shown[-1]
    count = len(r.shown)
    hold(r, 6.2)
    assert r.shown[count:] == [countdown(s) for s in (3.5, 4.5, 5.5, 6.1)]      # once for each second shown
    release(r)
    assert r.shown[-1] == menu
    wait(r, 5)
    assert r.shown[-1] == menu and r.offs == []


# -- double and triple clicks ---------------------------------------------------------------------

MULTI = SAYS.replace("api=1)", "api=1, multi=True)")


def test_multi_only_for_the_app_that_asked(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", MULTI), write_app(tmp_path / "b", SAYS, app_id="test.second"))
    assert not r.controls.multi
    start(r)
    r.until(lambda: r.controls.multi)
    for _ in range(2):
        hold(r, 0.1), release(r), wait(r, 0.1)
    wait(r, 0.3)
    r.until(r.said("double"))
    assert "select" not in r.runner.log()
    hold(r, 3.1), release(r)
    assert not r.controls.multi
    start(r, "test.second")
    r.run_for(0.2)
    assert not r.controls.multi


def test_multi_ends_with_an_app_that_crashes(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", RAW + "send(type='hello', api=1, multi=True)\nfor m in messages():\n    if m['type'] == 'input': sys.exit(1)\n"))
    r.core.launch("test.demo")
    r.until(lambda: r.controls.multi)
    turn(r, 1)
    r.until(lambda: r.core.front is None)
    assert not r.controls.multi


def test_multi_must_be_true_or_false(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS.replace("api=1)", "api=1, multi=5)")))
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert r.core.menu.notice == "Demo stopped" and not r.controls.multi


def test_menu_puts_own_apps_first(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS, name="Abc", app_id="test.abc"),
                 write_app(tmp_path / "b", SAYS, name="Music", app_id="shuffy.music"))
    hold(r, 0.1), release(r)
    assert r.core.front.id == "shuffy.music"


def test_changed_app_is_shown_in_the_menu(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS), write_app(tmp_path / "b", SAYS, name="Other", app_id="test.other"))
    turn(r, 1)
    before = r.shown[-1]
    r.core.replace("test.other", write_app(tmp_path / "b", SAYS, name="Renamed", app_id="test.other"))
    assert r.shown[-1] != before and r.core.menu.chosen == 1


# -- found in review ------------------------------------------------------------------------------

def test_hold_on_power_counts_while_the_last_app_is_still_closing(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", FROZEN))
    start(r)
    hold(r, 3.1), release(r)                    # to the menu; the frozen app has 2 s to end
    turn(r, 5)
    hold(r, 1.0)
    wait(r, 2.1)
    r.until(lambda: r.core.off)
    assert r.offs == [True]


def test_letting_go_of_power_also_forgets_it(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS))
    turn(r, 5)
    hold(r, 1.5), release(r)
    turn(r, -5)
    r.core._input(Input("home"))                # the simulator's Menu button sends it without a hold
    r.core.step(0)
    assert r.offs == [] and not r.core.off


def test_app_started_during_a_hold_on_power_is_not_switched_off_at_3_s(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS))
    turn(r, 5)
    hold(r, 1.0)
    start(r)                                    # the simulator does this after an edit
    wait(r, 2.5)
    assert r.offs == [] and r.core.front is None


def test_click_meant_for_a_crashed_app_does_not_start_it_again(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", RAW + "send(type='hello', api=1, multi=True)\nsay('up')\n"
                           "for m in messages():\n    if m.get('name') == 'move': sys.exit(1)\n"))
    start(r)
    r.until(lambda: r.controls.multi)
    turn(r, 1)
    hold(r, 0.1), release(r)
    r.until(lambda: r.core.front is None)
    wait(r, 0.5)
    assert r.core.front is None and r.core.menu.notice == "Demo stopped"


# -- while one app is still ending and the next one waits ----------------------------------------------

def waiting_rig(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", FROZEN), write_app(tmp_path / "b", SAYS, name="Second", app_id="test.second"))
    start(r)
    turn(r, 0)
    r.core.launch("test.second")
    r.core.step(0)
    assert r.core.front is None and r.shown[-1] == message("Second...")
    return r


def test_menu_stays_away_while_the_next_app_waits(knob_rig, tmp_path):
    r = waiting_rig(knob_rig, tmp_path)
    count = len(r.shown)
    turn(r, 1)
    hold(r, 0.2), release(r)
    r.core.replace("test.second", write_app(tmp_path / "b", SAYS, name="Renamed", app_id="test.second"))
    wait(r, 0.5)
    assert len(r.shown) == count and r.core.menu.chosen == 0
    wait(r, 1.5)
    r.until(lambda: r.core.front is not None)
    assert r.core.front.id == "test.second"


def test_back_calls_the_waiting_start_off(knob_rig, tmp_path):
    r = waiting_rig(knob_rig, tmp_path)
    hold(r, 0.7), release(r)
    assert r.shown[-1] == r.core.menu.draw()
    wait(r, 3.0)
    assert r.core.front is None and not r.runner.running() and r.offs == []


def test_long_hold_while_the_next_app_waits_does_not_switch_off_at_3_s(knob_rig, tmp_path):
    r = waiting_rig(knob_rig, tmp_path)
    r.core.menu.chosen = 2                      # Power was the last tile
    hold(r, 4.2)
    assert r.offs == [] and r.core.front is None and r.shown[-1] == countdown(4.2)


def test_power_off_while_the_next_app_waits(knob_rig, tmp_path):
    r = waiting_rig(knob_rig, tmp_path)
    r.core._input(Input("power_off"))
    wait(r, 2.2)
    assert r.offs == [True] and r.core.front is None and not r.runner.running()


def test_close_during_the_splash(knob_rig, tmp_path):
    r = knob_rig(write_app(tmp_path / "a", SAYS), splash_s=SPLASH_S, boot="test.demo")
    r.closed = True
    r.core.close()
    assert r.offs == [] and not r.runner.running()
