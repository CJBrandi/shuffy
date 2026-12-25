from shuffy import config
from shuffy.core.controls import SYSTEM, Input, KnobControls


def knob(start_pressed=False):
    return KnobControls(start_pressed=start_pressed, now=0.0)


def press(c, start, seconds):
    """Press and release, polled the way the core does: at every wake-up the controls ask for."""
    c.button(True)
    out, t = c.poll(start), start
    while (t := c.next_wakeup(t)) < start + seconds:
        out += c.poll(t)
    c.button(False)
    return out + c.poll(start + seconds)


def settle(c, now):
    out = []
    while (now := c.next_wakeup(now)) is not None:
        out += c.poll(now)
    return out


def test_turns_add_up():
    c = knob()
    c.turned(2), c.turned(1), c.turned(-1)
    assert c.poll(0.0) == [Input("move", 2)]
    assert c.poll(0.1) == []


def test_turns_that_cancel_out():
    c = knob()
    c.turned(1), c.turned(-1)
    assert c.poll(0.0) == []


def test_click_is_select():
    c = knob()
    assert press(c, 1.0, 0.1) == []             # could still become a double click
    assert settle(c, 1.1) == [Input("select")]


def test_double_click_is_alt():
    c = knob()
    out = press(c, 1.0, 0.1) + press(c, 1.2, 0.1) + settle(c, 1.3)
    assert out == [Input("alt")]


def test_hold_is_power_off_once_and_while_still_held():
    c = knob()
    c.button(True)
    c.poll(1.0)
    assert c.poll(1.0 + config.LONG_PRESS_S) == [Input("power_off")]
    c.button(False)
    assert c.poll(5.0) + settle(c, 5.0) == []


def test_the_press_that_started_shuffy_is_nothing():
    c = knob(start_pressed=True)
    out = c.poll(1.0) + c.poll(5.0)
    c.button(False)
    assert out + c.poll(5.1) + settle(c, 5.1) == []
    assert press(c, 6.0, 0.1) + settle(c, 6.1) == [Input("select")]      # and the next one counts


def test_sleeps_when_idle():
    assert knob().next_wakeup(3.0) is None


def test_wakes_while_a_press_is_open():
    c = knob()
    c.button(True)
    c.poll(1.0)
    assert c.next_wakeup(1.0) == 1.05
    c.button(False)
    c.poll(1.1)
    assert c.next_wakeup(1.1) > 1.1


def test_system_inputs():
    assert SYSTEM == {"home", "power_off"}
